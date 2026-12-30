"""Dropbox sign-in and reading. Nothing here can change Dropbox or fetch what is in a file."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import threading
import time
from collections.abc import Iterator
from typing import Any
from urllib.parse import urlencode

import requests

from . import secret_store
from .drive_client import ReauthRequired

AUTHORIZE = "https://www.dropbox.com/oauth2/authorize"
TOKEN = "https://api.dropboxapi.com/oauth2/token"
API = "https://api.dropboxapi.com/2/"
# Registered in the owner's Dropbox app, so it has to match exactly.
RETURN_TO = "http://localhost:8765/dropbox/done"
SCOPES = ("account_info.read", "files.metadata.read", "sharing.read")
# The only requests this app may make to Dropbox. The sharing permission would also allow downloads through shared links,
# so that request, and everything else, is refused here before it is sent.
READS = frozenset({
    "users/get_current_account", "files/list_folder", "files/list_folder/continue",
    "sharing/list_shared_links", "sharing/list_folders", "sharing/list_folders/continue",
    "sharing/list_folder_members", "sharing/list_folder_members/continue",
    "sharing/list_file_members", "sharing/list_file_members/continue",
    "sharing/list_received_files", "sharing/list_received_files/continue",
})
WAIT = 60
TRIES = 6
SIGN_IN_SECONDS = 600


class DropboxError(Exception):
    """Dropbox refused or couldn't be reached."""


class DropboxSignIn(ReauthRequired):
    """The Dropbox sign-in has ended, or lacks a permission."""


class Refused(DropboxError):
    """Dropbox answered, and said no to this one request."""


def _send(url: str, headers: dict[str, str], body: bytes | dict[str, str]) -> requests.Response:
    return requests.post(url, headers=headers, data=body, timeout=WAIT, allow_redirects=False)


class SignIns:
    """Sign-ins under way. Each is tied to a random value that only Dropbox hands back, works once and soon ends."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._waiting: dict[str, tuple[str, str, float]] = {}

    def begin(self, app_key: str) -> str:
        state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        with self._lock:
            now = time.monotonic()
            self._waiting = {key: value for key, value in self._waiting.items() if value[2] > now}
            self._waiting[state] = (app_key, verifier, now + SIGN_IN_SECONDS)
        return f"{AUTHORIZE}?" + urlencode({
            "client_id": app_key, "response_type": "code", "redirect_uri": RETURN_TO, "state": state, "scope": " ".join(SCOPES),
            "code_challenge": challenge, "code_challenge_method": "S256", "token_access_type": "offline"})

    def take(self, state: str) -> tuple[str, str] | None:
        with self._lock:
            found = self._waiting.pop(state, None)
        return found[:2] if found and found[2] > time.monotonic() else None


def _token(fields: dict[str, str]) -> dict[str, Any]:
    try:
        answer = _send(TOKEN, {}, fields)
    except requests.RequestException as exc:
        raise DropboxError("Dropbox could not be reached. Check your connection and try again.") from exc
    if answer.status_code in (400, 401):
        raise DropboxSignIn("Dropbox didn't accept the sign-in. Sign in to Dropbox again.")
    if answer.status_code != 200:
        raise DropboxError("Dropbox had a problem with the sign-in. Try again in a few minutes.")
    return answer.json()


def finish(app_key: str, verifier: str, code: str) -> dict[str, str]:
    """Trade Dropbox's one-time code for a lasting sign-in that can only read."""
    found = _token({"grant_type": "authorization_code", "code": code, "client_id": app_key, "code_verifier": verifier, "redirect_uri": RETURN_TO})
    given = set((found.get("scope") or "").split())
    if missing := [scope for scope in SCOPES if scope not in given]:
        raise DropboxSignIn(f"Your Dropbox app doesn't allow {', '.join(missing)} yet. Tick it on the app's Permissions tab, choose Submit, then sign in again.")
    if given - set(SCOPES):
        raise DropboxSignIn("Dropbox gave more access than reading. Nothing was saved. Sign in again.")
    if not found.get("refresh_token"):
        raise DropboxSignIn("Dropbox did not return a lasting sign-in. Try again.")
    return {"app_key": app_key, "refresh_token": found["refresh_token"]}


class DropboxClient:
    def __init__(self, saved: dict[str, str]) -> None:
        self._saved = saved
        self._access: str | None = None
        self._until = 0.0

    @classmethod
    def for_account(cls, slug: str) -> DropboxClient:
        saved = secret_store.get_dropbox(slug)
        if saved is None:
            raise DropboxSignIn("No Dropbox sign-in is saved. Sign in to Dropbox first.")
        return cls(saved)

    def _renew(self) -> str:
        found = _token({"grant_type": "refresh_token", "refresh_token": self._saved["refresh_token"], "client_id": self._saved["app_key"]})
        self._until = time.monotonic() + float(found.get("expires_in", 3600)) - 300
        self._access = found["access_token"]
        return self._access

    def _read(self, route: str, body: dict[str, Any] | None) -> dict[str, Any]:
        if route not in READS:
            raise ValueError(f"Drive Auditor doesn't use {route}.")
        renewed = False
        for attempt in range(TRIES):
            access = self._access if self._access and time.monotonic() < self._until else self._renew()
            try:
                answer = _send(API + route, {"Authorization": f"Bearer {access}", "Content-Type": "application/json"}, json.dumps(body).encode())
            except requests.RequestException:
                time.sleep(min(2 ** attempt, 30))
                continue
            if answer.status_code == 200:
                return answer.json()
            if answer.status_code == 401:
                if renewed or _summary(answer).startswith("missing_scope"):
                    raise DropboxSignIn("The Dropbox sign-in has ended or lacks a permission. Sign in to Dropbox again.")
                self._access, renewed = None, True
            elif answer.status_code == 429 or answer.status_code >= 500:
                time.sleep(_pause(answer, attempt))
            elif answer.status_code in (403, 409):
                raise Refused(f"Dropbox said no to a request ({_summary(answer)}).")
            else:
                raise DropboxError(f"Dropbox didn't accept a request (error {answer.status_code}).")
        raise DropboxError("Dropbox could not be reached, or asked to slow down for too long. Try again later.")

    def _pages(self, route: str, body: dict[str, Any], more: str | None = None) -> Iterator[dict[str, Any]]:
        """Every page of a list. Links carry on through the same request, the others through their own."""
        page = self._read(route, body)
        yield page
        while page.get("cursor") and page.get("has_more", True):
            page = self._read(more or f"{route}/continue", {"cursor": page["cursor"]})
            yield page

    def account(self) -> dict[str, Any]:
        return self._read("users/get_current_account", None)

    def links(self) -> Iterator[list[dict[str, Any]]]:
        return (page["links"] for page in self._pages("sharing/list_shared_links", {}, "sharing/list_shared_links"))

    def links_to(self, item: str) -> list[dict[str, Any]]:
        """Links to exactly this item. Dropbox gives no cursor here."""
        return self._read("sharing/list_shared_links", {"path": item, "direct_only": True})["links"]

    def folders(self) -> Iterator[list[dict[str, Any]]]:
        return (page["entries"] for page in self._pages("sharing/list_folders", {"limit": 1000}))

    def received(self) -> Iterator[list[dict[str, Any]]]:
        return (page["entries"] for page in self._pages("sharing/list_received_files", {"limit": 100}))

    def files(self) -> Iterator[list[dict[str, Any]]]:
        return (page["entries"] for page in self._pages("files/list_folder", {"path": "", "recursive": True, "include_has_explicit_shared_members": True, "limit": 2000}))

    def folder_members(self, folder: str) -> Iterator[dict[str, Any]]:
        return self._pages("sharing/list_folder_members", {"shared_folder_id": folder, "limit": 1000})

    def file_members(self, file: str) -> Iterator[dict[str, Any]]:
        return self._pages("sharing/list_file_members", {"file": file, "include_inherited": False, "limit": 300})


def _summary(answer: requests.Response) -> str:
    """Dropbox's short name for the problem, such as "path/not_found". It holds no names from the account."""
    try:
        return str(answer.json().get("error_summary", ""))
    except (ValueError, AttributeError):
        return ""


def _pause(answer: requests.Response, attempt: int) -> float:
    try:
        return min(max(float(answer.headers.get("Retry-After", 0)), 2 ** attempt), 300)
    except ValueError:
        return min(2 ** attempt, 60)
