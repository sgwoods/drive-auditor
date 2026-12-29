"""Profiles and Google sign-in. Each profile is one Google account."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from google.auth.exceptions import RefreshError, TransportError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow, WSGITimeoutError
from oauthlib.oauth2 import OAuth2Error

from . import config, db, secret_store
from .drive_client import DriveClient, DriveError, ReauthRequired

# Reading needs metadata only. Google has no narrower access that can change sharing than full Drive access,
# so the owner turns that on separately, after an explanation.
READ_SCOPE = "https://www.googleapis.com/auth/drive.metadata.readonly"
CHANGE_SCOPE = "https://www.googleapis.com/auth/drive"
SIGN_IN_SECONDS = 300


class AuthError(Exception):
    """Sign-in could not be completed."""


class ProfileNotFound(AuthError):
    """There is no such profile."""


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def import_client(path: Path) -> None:
    """Copy a downloaded Desktop OAuth client into the Keychain."""
    try:
        data = json.loads(path.expanduser().read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise AuthError(f"{path} could not be read as JSON.") from exc
    client = data.get("installed") if isinstance(data, dict) else None
    if not isinstance(client, dict) or not client.get("client_id") or not client.get("client_secret"):
        raise AuthError("This is not a Desktop app OAuth client. Create one of type 'Desktop app'.")
    secret_store.set_client({"installed": client})


def list_profiles() -> list[dict[str, Any]]:
    folder = config.home() / "profiles"
    if not folder.exists():
        return []
    return [json.loads(path.read_text(encoding="utf-8")) for path in sorted(folder.glob("*/meta.json"))]


def get_profile(slug: str) -> dict[str, Any]:
    path = config.meta_path(slug)
    if not path.exists():
        raise ProfileNotFound(f"There is no profile named '{slug}'. Add it with: drive-auditor auth add {slug}")
    return json.loads(path.read_text(encoding="utf-8"))


def allows_changes(slug: str) -> bool:
    return CHANGE_SCOPE in ((secret_store.get_token(slug) or {}).get("scopes") or [])


def _run_browser_flow(scope: str) -> Credentials:
    client = secret_store.get_client()
    if client is None:
        raise AuthError("No OAuth client is saved. Run: drive-auditor client import <file>")
    flow = InstalledAppFlow.from_client_config(client, [scope])
    try:
        return flow.run_local_server(host="127.0.0.1", port=0, prompt="consent select_account",
                                     timeout_seconds=SIGN_IN_SECONDS)
    except (WSGITimeoutError, OAuth2Error) as exc:
        raise AuthError("The Google sign-in was not completed. Try again.") from exc


def sign_in(slug: str, label: str | None = None, changes: bool | None = None) -> dict[str, Any]:
    """Sign in a new profile, or renew an existing one for the same account.

    `changes` asks Google for access that can change sharing. Left out, a renewal keeps what was allowed before.
    """
    config.validate_slug(slug)
    config.ensure_home()
    existing = get_profile(slug) if config.meta_path(slug).exists() else None

    if changes is None:
        changes = existing is not None and allows_changes(slug)
    credentials = _run_browser_flow(CHANGE_SCOPE if changes else READ_SCOPE)
    if not credentials.refresh_token:
        raise AuthError("Google did not return a lasting sign-in. Try again.")
    email = DriveClient(credentials).account_email()

    if existing and existing["email"] != email:
        raise AuthError(f"Profile '{slug}' belongs to another account. Nothing was saved.")
    for other in list_profiles():
        if other["slug"] != slug and other["email"] == email:
            raise AuthError(f"This account is already saved as '{other['slug']}'. Nothing was saved.")

    conn = db.connect(config.db_path(slug))
    try:
        db.bind_account(conn, email, now_utc())
    finally:
        conn.close()
    save_credentials(slug, credentials)
    meta = {
        "slug": slug,
        "email": email,
        "label": label or (existing or {}).get("label") or slug,
        "created_at": (existing or {}).get("created_at") or now_utc(),
    }
    config.write_private_json(config.meta_path(slug), meta)
    return meta


def save_credentials(slug: str, credentials: Credentials) -> None:
    secret_store.set_token(slug, json.loads(credentials.to_json()))


def load_credentials(slug: str, changes: bool = False) -> Credentials:
    """Return a working sign-in, saving a renewed token before it is used."""
    get_profile(slug)
    saved = secret_store.get_token(slug)
    if saved is None:
        raise ReauthRequired("No sign-in is saved for this profile.")
    allowed = {CHANGE_SCOPE} if changes else {CHANGE_SCOPE, READ_SCOPE}
    if not allowed & set(saved.get("scopes") or []):
        raise ReauthRequired("Allow changes for this account first." if changes
                             else "The saved sign-in lacks the access this version needs.")
    credentials = Credentials.from_authorized_user_info(saved)
    if not credentials.valid:
        try:
            credentials.refresh(Request())
        except RefreshError as exc:
            raise ReauthRequired("The Google sign-in has expired or was revoked.") from exc
        except TransportError as exc:
            raise DriveError("Google could not be reached to renew the sign-in.") from exc
        save_credentials(slug, credentials)
    return credentials
