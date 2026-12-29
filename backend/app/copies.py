"""Own copies of files other people own, kept together in one archive folder.

Google makes each copy on its side, so contents never pass through this Mac. Each copy carries a hidden note of its original's
id, so a copy made just before a crash is found again instead of being made twice. Only remediation.py runs this.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Callable
from typing import Any

from . import sync
from .drive_client import DriveError

ARCHIVE = "Drive Auditor archive"
SHORTCUT = "application/vnd.google-apps.shortcut"
COPY_OF, FOLDER_FOR = "driveAuditorCopyOf", "driveAuditorFolder"
LAST_SYNC = "SELECT MAX(COALESCE(last_full_sync_at, ''), COALESCE(last_incremental_sync_at, '')) FROM sync_state"
# A copy counts until a later sync no longer finds it, for example because it was put in the trash.
HAS_COPY = (f"EXISTS (SELECT 1 FROM copies c WHERE c.original_id = f.id AND (c.copied_at >= ({LAST_SYNC})"
            " OR EXISTS (SELECT 1 FROM files mine WHERE mine.id = c.copy_id)))")
COPYABLE = f"f.owned_by_me = 0 AND f.is_folder = 0 AND f.trashed = 0 AND f.mime_type != '{SHORTCUT}'"
REFUSED = {"cannotCopyFile", "insufficientFilePermissions", "copyRequiresWriterPermission", "forbidden"}


def choose(conn: sqlite3.Connection, emails: list[str], group: str | None, file_ids: list[str] | None) -> tuple[list[sqlite3.Row], int]:
    """Files to copy, and how many more already have a copy."""
    if group:
        where = ("f.owner_email IN (SELECT m.value FROM group_members m JOIN people_groups g ON g.id = m.group_id"
                 " WHERE m.match_type = 'email' AND g.name = ?)")
        values = [group]
    elif file_ids:
        where = ("f.id IN (WITH RECURSIVE below(id) AS (SELECT value FROM json_each(?)"
                 " UNION SELECT p.file_id FROM file_parents p JOIN below b ON p.parent_id = b.id) SELECT id FROM below)")
        values = [json.dumps(file_ids)]
    else:
        where, values = "f.owner_email IN (SELECT value FROM json_each(?))", [json.dumps([e.strip().lower() for e in emails])]
    rows = conn.execute(f"SELECT f.*, {HAS_COPY} AS has_copy FROM files f WHERE {COPYABLE} AND {where}"
                        " ORDER BY f.owner_email, f.full_path", values).fetchall()
    fresh = [row for row in rows if not row["has_copy"]]
    return fresh, len(rows) - len(fresh)


def _short(*parts: str) -> str:
    # Drive limits these notes to 124 bytes.
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()[:40]


class Copier:
    """Makes the copies of one run. The folders it finds or makes are remembered until the run ends."""

    def __init__(self, conn: sqlite3.Connection, client: Any):
        self._conn, self._client = conn, client
        self._folders: dict[str, str] = {}

    def _folder(self, name: str, tag: str, parent: str | None) -> str:
        if tag not in self._folders:
            self._folders[tag] = (self._client.find_noted(FOLDER_FOR, tag)
                                  or self._client.create_folder(name, parent, {FOLDER_FOR: tag}))
        return self._folders[tag]

    def _place(self, file_id: str, owner: str, owner_name: str | None) -> str:
        """The archive folder for a file: one for each owner, then the folders it was in."""
        above, seen, current = [], {file_id}, file_id
        while row := self._conn.execute("SELECT f.id, f.name FROM file_parents p JOIN files f ON f.id = p.parent_id"
                                        " WHERE p.file_id = ? ORDER BY f.id LIMIT 1", (current,)).fetchone():
            if row["id"] in seen:
                break
            above.append(row)
            seen.add(row["id"])
            current = row["id"]
        place = self._folder(ARCHIVE, "archive", None)
        label = f"{owner_name} ({owner})" if owner_name and owner_name.lower() != owner else owner
        place = self._folder(label, _short("owner", owner), place)
        for row in reversed(above):
            place = self._folder(row["name"], _short("folder", owner, row["id"]), place)
        return place

    def _record(self, item: sqlite3.Row, owner: str, copy_id: str) -> str:
        self._conn.execute("INSERT INTO copies (original_id, copy_id, name, owner_email, copied_at) VALUES (?, ?, ?, ?, ?)"
                           " ON CONFLICT (original_id) DO UPDATE SET copy_id = excluded.copy_id, copied_at = excluded.copied_at",
                           (item["file_id"], copy_id, item["file_name"], owner, sync._now()))
        return f"Copy: https://drive.google.com/open?id={copy_id}"

    def apply(self, item: sqlite3.Row, before_change: Callable[[], None]) -> tuple[str, str | None, dict[str, Any]]:
        file_id = item["file_id"]
        try:
            found = self._client.copy_details(file_id)
        except DriveError as exc:
            if exc.status == 404:
                return "skipped", "This file is gone, or you can no longer open it.", {}
            raise
        if found.get("ownedByMe"):
            return "skipped", "You own this file now.", {}
        first = (found.get("owners") or [{}])[0]
        owner = (first.get("emailAddress") or item["target_email"] or "unknown owner").lower()
        existing = self._client.find_noted(COPY_OF, file_id)
        if existing:
            return "succeeded", self._record(item, owner, existing), {}
        if not (found.get("capabilities") or {}).get("canCopy"):
            return "skipped", "Google doesn't let you copy this file.", {}
        before_change()
        place = self._place(file_id, owner, first.get("displayName"))
        try:
            copy_id = self._client.copy_file(file_id, found["name"], place, {COPY_OF: file_id})
        except DriveError as exc:
            if exc.status == 403 and exc.reasons & REFUSED:
                return "skipped", "Google doesn't let you copy this file.", {}
            raise
        return "succeeded", self._record(item, owner, copy_id), {}
