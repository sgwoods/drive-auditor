"""Thin wrapper over the Drive v3 API. Tests replace these classes.

DriveClient only reads. DriveChanger adds the calls that lower access, that add the signed-in account itself, that give back access a move ends, and that ask Google to make a copy, and only
remediation.py may use it. Neither can download file contents.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator
from datetime import timedelta
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httplib2
from google.auth.exceptions import RefreshError, TransportError
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from tenacity import Retrying, retry_if_exception, stop_after_attempt, wait_random_exponential

PERMISSION_FIELDS = (
    "id,type,role,emailAddress,domain,displayName,allowFileDiscovery,"
    "deleted,expirationTime,permissionDetails"
)
FILE_FIELDS = (
    "id,name,mimeType,driveId,parents,ownedByMe,owners(emailAddress,displayName),shared,trashed,"
    "capabilities(canShare),copyRequiresWriterPermission,size,createdTime,modifiedTime,webViewLink,"
    "imageMediaMetadata(time,cameraMake,cameraModel,location,width,height),videoMediaMetadata(width,height,durationMillis),"
    "sha256Checksum,"  # Google's fingerprint of the contents, which shows whether two files are the same without opening them.
    f"permissions({PERMISSION_FIELDS})"
)
FOLDER = "application/vnd.google-apps.folder"
RATE_LIMIT_REASONS = {"rateLimitExceeded", "userRateLimitExceeded"}


class DriveError(Exception):
    """Drive refused or failed a request."""

    def __init__(self, message: str, status: int | None = None, reasons: set[str] | None = None):
        super().__init__(message)
        self.status = status
        self.reasons = reasons or set()


class ReauthRequired(Exception):
    """The saved sign-in has expired or was revoked."""


def error_reasons(error: HttpError) -> set[str]:
    try:
        details = json.loads(error.content)["error"]
        return {item.get("reason", "") for item in details.get("errors", [])}
    except (ValueError, KeyError, TypeError, AttributeError):
        return set()


def is_refused_for_now(error: BaseException) -> bool:
    """Drive certainly did nothing, so asking again can't do something twice."""
    return isinstance(error, HttpError) and (int(error.resp.status) == 429 or bool(error_reasons(error) & RATE_LIMIT_REASONS))


def is_transient(error: BaseException) -> bool:
    if isinstance(error, HttpError):
        status = int(error.resp.status)
        if status == 403:
            return bool(error_reasons(error) & RATE_LIMIT_REASONS)
        return status == 429 or status >= 500
    return isinstance(error, (TransportError, httplib2.HttpLib2Error, OSError))


class DriveClient:
    def __init__(self, credentials: Any, requests_per_second: float = 10.0, service: Any = None):
        self._service = service or build("drive", "v3", credentials=credentials, cache_discovery=False)
        self._interval = 1.0 / requests_per_second
        self._next_at = 0.0

    def _pace(self) -> None:
        now = time.monotonic()
        if now < self._next_at:
            time.sleep(self._next_at - now)
        self._next_at = max(now, self._next_at) + self._interval

    def _execute(self, request: Any, again_if: Callable[[BaseException], bool] = is_transient) -> dict[str, Any]:
        check_quiet(request.method, request.uri)
        def call() -> dict[str, Any]:
            self._pace()
            return request.execute()

        retrying = Retrying(
            retry=retry_if_exception(again_if),
            wait=wait_random_exponential(multiplier=1, max=60),
            stop=stop_after_attempt(8),
            reraise=True,
        )
        try:
            return retrying(call)
        except RefreshError as exc:
            raise ReauthRequired("The Google sign-in has expired.") from exc
        except HttpError as exc:
            reasons = error_reasons(exc)
            status = int(exc.resp.status)
            listed = ", ".join(sorted(reasons)) or "no reason given"
            raise DriveError(f"Drive returned HTTP {status} ({listed}).", status, reasons) from exc
        except (TransportError, httplib2.HttpLib2Error, OSError) as exc:
            raise DriveError(f"Drive could not be reached ({type(exc).__name__}).") from exc

    def account_email(self) -> str:
        about = self._execute(self._service.about().get(fields="user(emailAddress)"))
        return about["user"]["emailAddress"].lower()

    def my_permission_id(self) -> str:
        """The id this account has on everything shared with it by name."""
        return str(self._execute(self._service.about().get(fields="user(permissionId)"))["user"]["permissionId"])

    def root_folder_id(self) -> str:
        return self._execute(self._service.files().get(fileId="root", fields="id"))["id"]

    def name_details(self, file_id: str) -> dict[str, Any]:
        return self._execute(self._service.files().get(fileId=file_id, supportsAllDrives=True, fields="name,ownedByMe,trashed,capabilities(canRename)"))

    def start_page_token(self) -> str:
        request = self._service.changes().getStartPageToken(supportsAllDrives=True)
        return self._execute(request)["startPageToken"]

    def iter_files(self) -> Iterator[dict[str, Any]]:
        token = None
        while True:
            page = self._execute(self._service.files().list(
                pageSize=1000, q="trashed = false", supportsAllDrives=True,
                includeItemsFromAllDrives=True, pageToken=token,
                fields=f"nextPageToken,incompleteSearch,files({FILE_FIELDS})"))
            if page.get("incompleteSearch"):
                raise DriveError("Drive returned an incomplete file list.")
            yield from page.get("files", [])
            token = page.get("nextPageToken")
            if not token:
                return

    def file_details(self, file_id: str) -> dict[str, Any]:
        """One item with everything a sync saves about it."""
        return self._execute(self._service.files().get(fileId=file_id, supportsAllDrives=True, fields=FILE_FIELDS))

    def move_details(self, file_id: str) -> dict[str, Any]:
        """Where an item is and whether it can move. `trashed` is also true for anything inside a folder in the trash."""
        return self._execute(self._service.files().get(
            fileId=file_id, supportsAllDrives=True, fields="mimeType,ownedByMe,trashed,driveId,parents,modifiedTime,capabilities(canMoveItemWithinDrive)"))

    def list_permissions(self, file_id: str, patient: bool = True) -> list[dict[str, Any]]:
        """Who can open an item right now. Without patience it asks once, for when somebody is waiting for a page."""
        found: list[dict[str, Any]] = []
        token = None
        while True:
            page = self._execute(self._service.permissions().list(
                fileId=file_id, pageSize=100, supportsAllDrives=True, pageToken=token,
                fields=f"nextPageToken,permissions({PERMISSION_FIELDS})"), is_transient if patient else lambda error: False)
            found.extend(page.get("permissions", []))
            token = page.get("nextPageToken")
            if not token:
                return found

    def last_revision(self, file_id: str) -> str | None:
        """When the newest version in Google's history was made. Only asks for that, never for what is in it."""
        newest, token = None, None
        while True:
            page = self._execute(self._service.revisions().list(fileId=file_id, pageSize=1000, pageToken=token, fields="nextPageToken,revisions(modifiedTime)"))
            newest = max(filter(None, [newest, *(entry.get("modifiedTime") for entry in page.get("revisions", []))]), default=None)
            token = page.get("nextPageToken")
            if not token:
                return newest

    def list_changes(self, start_token: str) -> tuple[list[dict[str, Any]], str]:
        """Return every change since the token, and the token for the next sync."""
        changes: list[dict[str, Any]] = []
        token = start_token
        while True:
            page = self._execute(self._service.changes().list(
                pageToken=token, pageSize=1000, includeRemoved=True, supportsAllDrives=True,
                includeItemsFromAllDrives=True,
                fields="nextPageToken,newStartPageToken,"
                       f"changes(changeType,removed,fileId,file({FILE_FIELDS}))"))
            changes.extend(page.get("changes", []))
            if page.get("nextPageToken"):
                token = page["nextPageToken"]
            else:
                return changes, page["newStartPageToken"]


LEVELS = ("reader", "commenter", "writer")


def check_quiet(method: str, uri: str) -> None:
    """Stop a request that would have Google email somebody about a sharing change. The owner wants every change to be quiet.

    Google emails people who are added unless it is told not to, and always emails about a change of ownership, so that is never asked for.
    """
    path, options = urlsplit(uri).path, parse_qs(urlsplit(uri).query)
    adds = method == "POST" and path.endswith("/permissions")
    if adds and options.get("sendNotificationEmail") != ["false"] or options.keys() & {"emailMessage", "transferOwnership", "sendNotificationEmails"}:
        raise RuntimeError("This request could email someone about a sharing change, so it wasn't sent.")


class DriveChanger(DriveClient):
    """Changes who can open an item, makes own copies, leaves files, and adds this account by name. Needs the wider sign-in, and one item at a time."""

    def __init__(self, credentials: Any, requests_per_second: float = 10.0, changes_per_second: float = 5.0,
                 service: Any = None):
        super().__init__(credentials, requests_per_second, service)
        self._change_interval = 1.0 / changes_per_second

    def current_access(self, file_id: str) -> tuple[bool, bool, list[dict[str, Any]]]:
        """Whether this account owns the item right now, whether it may change its sharing, and who can open it."""
        item = self._execute(self._service.files().get(
            fileId=file_id, supportsAllDrives=True, fields=f"ownedByMe,capabilities(canShare),permissions({PERMISSION_FIELDS})"))
        permissions = item.get("permissions")
        if permissions is None or len(permissions) >= 100:  # Drive shortens long lists here.
            permissions = self.list_permissions(file_id)
        return bool(item.get("ownedByMe")), bool((item.get("capabilities") or {}).get("canShare")), permissions

    def _timed(self, request: Any) -> tuple[Any, tuple[str, str] | None]:
        """Make a change, and say between which times it happened by Google's clock, if that is clear."""
        answered: list[str | None] = []
        request.add_response_callback(lambda response: answered.append(response.get("date")))
        began = time.monotonic()
        result = self._change(request)
        took = time.monotonic() - began
        if took > 15 or not answered or not answered[-1]:  # After a long wait, somebody may have edited it meanwhile.
            return result, None
        try:
            ended = parsedate_to_datetime(answered[-1])
        except ValueError:
            return result, None
        return result, ((ended - timedelta(seconds=took + 2)).isoformat(), (ended + timedelta(seconds=3)).isoformat())

    def delete_permission(self, file_id: str, permission_id: str) -> tuple[str, str] | None:
        """Take someone off. Returns between which times it happened, like a move."""
        return self._timed(self._service.permissions().delete(
            fileId=file_id, permissionId=permission_id, supportsAllDrives=True))[1]

    def update_role(self, file_id: str, permission_id: str, role: str) -> tuple[str, str] | None:
        return self._timed(self._service.permissions().update(
            fileId=file_id, permissionId=permission_id, supportsAllDrives=True, body={"role": role}, fields="id,role"))[1]

    def add_me(self, file_id: str) -> tuple[dict[str, Any], tuple[str, str] | None]:
        """Add the signed-in account by name, so it no longer depends on a link."""
        # Asking twice is harmless: Google keeps one entry for each account.
        return self._timed(self._service.permissions().create(
            fileId=file_id, supportsAllDrives=True, sendNotificationEmail=False, fields=PERMISSION_FIELDS,
            body={"type": "user", "role": "writer", "emailAddress": self.account_email()}))

    def add_back(self, file_id: str, entry: dict[str, Any], role: str) -> tuple[dict[str, Any], tuple[str, str] | None]:
        """Give someone access by name that they had just before a move, or less. Takes what Drive said about them then, never a typed address."""
        if entry["type"] not in ("user", "group") or LEVELS.index(role) > LEVELS.index(entry["role"]):
            raise ValueError("Only people who had this access can get it back.")
        # Asking twice is harmless, like in add_me.
        return self._timed(self._service.permissions().create(
            fileId=file_id, supportsAllDrives=True, sendNotificationEmail=False, fields=PERMISSION_FIELDS,
            body={"type": entry["type"], "role": role, "emailAddress": entry["emailAddress"]}))

    def move_item(self, file_id: str, to: str, old: str | None) -> tuple[str, str] | None:
        """Put an item in another folder. Asking twice is harmless. Returns between which times it happened, by Google's clock, if that is clear."""
        request = self._service.files().update(
            fileId=file_id, supportsAllDrives=True, body={}, addParents=to, fields="id,parents", **({"removeParents": old} if old else {}))
        return self._timed(request)[1]

    def keep_date(self, file_id: str, modified: str) -> str:
        """Put back the changed date an item had, and return the one Google shows afterwards."""
        return str(self._change(self._service.files().update(
            fileId=file_id, supportsAllDrives=True, body={"modifiedTime": modified}, fields="id,modifiedTime"))["modifiedTime"])

    def rename(self, file_id: str, name: str) -> None:
        """Asking twice is harmless. Links keep working, because they use the id."""
        self._change(self._service.files().update(fileId=file_id, supportsAllDrives=True, body={"name": name}, fields="id,name"))

    def described(self, file_id: str) -> dict[str, Any]:
        return self._execute(self._service.files().get(
            fileId=file_id, supportsAllDrives=True, fields="description,modifiedTime,ownedByMe,capabilities(canEdit)"))

    def describe(self, file_id: str, text: str, modified: str) -> str:
        """Fill in an empty description, and return the changed date Google shows afterwards. The old date goes along, so it should stay."""
        return str(self._change(self._service.files().update(
            fileId=file_id, supportsAllDrives=True, body={"description": text, "modifiedTime": modified}, fields="id,modifiedTime"))["modifiedTime"])

    def copy_details(self, file_id: str) -> dict[str, Any]:
        return self._execute(self._service.files().get(
            fileId=file_id, supportsAllDrives=True, fields="name,ownedByMe,owners(emailAddress,displayName),capabilities(canCopy)"))

    def find_noted(self, key: str, value: str) -> str | None:
        """Something this tool made earlier, found by the note only this tool can see."""
        value = value.replace("\\", "\\\\").replace("'", "\\'")
        page = self._execute(self._service.files().list(
            q=f"appProperties has {{ key='{key}' and value='{value}' }} and trashed = false and 'me' in owners",
            orderBy="createdTime", pageSize=1, fields="files(id)"))
        return page["files"][0]["id"] if page.get("files") else None

    def create_folder(self, name: str, parent: str | None, notes: dict[str, str]) -> str:
        body = {"name": name, "mimeType": FOLDER, "appProperties": notes, **({"parents": [parent]} if parent else {})}
        return self._change(self._service.files().create(body=body, ignoreDefaultVisibility=True, fields="id"),
                            is_refused_for_now)["id"]

    def copy_file(self, file_id: str, name: str, parent: str, notes: dict[str, str]) -> str:
        """Have Google copy a file. Without an answer it may still have worked, so this never asks twice by itself."""
        return self._change(self._service.files().copy(
            fileId=file_id, supportsAllDrives=True, ignoreDefaultVisibility=True, copyComments=True, fields="id",
            body={"name": name, "parents": [parent], "appProperties": notes}), is_refused_for_now)["id"]

    def leave_details(self, file_id: str) -> dict[str, Any]:
        """Enough to tell whether a copy is really there and up to date. Google leaves out sharing it won't show."""
        return self._execute(self._service.files().get(fileId=file_id, supportsAllDrives=True, fields=(
            "mimeType,ownedByMe,owners(emailAddress),trashed,createdTime,modifiedTime,md5Checksum,appProperties,"
            "permissions(id,role,permissionDetails(inherited))")))

    def inside(self, folder_id: str) -> list[dict[str, Any]]:
        """What is directly inside a folder right now, as far as this account can see."""
        found: list[dict[str, Any]] = []
        token = None
        while True:
            page = self._execute(self._service.files().list(
                q=f"'{folder_id}' in parents and trashed = false", pageSize=1000, pageToken=token, supportsAllDrives=True,
                includeItemsFromAllDrives=True, fields="nextPageToken,files(id,name,mimeType,ownedByMe,modifiedTime,md5Checksum)"))
            found.extend(page.get("files", []))
            token = page.get("nextPageToken")
            if not token:
                return found

    def _change(self, request: Any, again_if: Callable[[BaseException], bool] = is_transient) -> dict[str, Any]:
        done = self._execute(request, again_if)
        self._next_at = max(self._next_at, time.monotonic() + self._change_interval)
        return done
