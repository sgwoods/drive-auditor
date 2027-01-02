"""Own copies of files other people own, kept together in one archive folder, and leaving the originals.

Google makes each copy on its side, so contents never pass through this Mac. Each copy carries a hidden note of its original's
id, so a copy made just before a crash is found again instead of being made twice. Only remediation.py runs this.

Leaving can't be undone by this account, because only the owner can share the file again. So an original is left only when Drive
confirms, at that moment, that this account owns a copy of it and that the original hasn't changed since. For a folder, that goes for
every file Drive shows inside it. The one exception is `abandon_file`, which the owner of this account asks for by name.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Callable
from datetime import datetime
from typing import Any

from . import sync
from .drive_client import DriveError
from .sync import FOLDER

ARCHIVE = "Drive Auditor archive"
SHORTCUT = "application/vnd.google-apps.shortcut"
COPY_OF, FOLDER_FOR = "driveAuditorCopyOf", "driveAuditorFolder"
LAST_SYNC = "SELECT MAX(COALESCE(last_full_sync_at, ''), COALESCE(last_incremental_sync_at, '')) FROM sync_state"
# A copy counts until a later sync no longer finds it, for example because it was put in the trash.
HAS_COPY = (f"EXISTS (SELECT 1 FROM copies c WHERE c.original_id = f.id AND (c.copied_at >= ({LAST_SYNC})"
            " OR EXISTS (SELECT 1 FROM files mine WHERE mine.id = c.copy_id)))")
COPYABLE = f"f.owned_by_me = 0 AND f.is_folder = 0 AND f.trashed = 0 AND f.mime_type != '{SHORTCUT}'"
# You left it, and it hasn't been shared with you again since.
GONE_FROM_YOU = f"(c.left_at IS NOT NULL AND (c.left_at >= ({LAST_SYNC}) OR NOT EXISTS (SELECT 1 FROM files o WHERE o.id = c.original_id)))"
# The last sync saw a change to the original that is newer than your copy.
CHANGED_SINCE = ("julianday(f.modified_time) > julianday(COALESCE((SELECT mine.created_time FROM files mine WHERE mine.id = c.copy_id),"
                 " c.copied_at))")
REFUSED = {"cannotCopyFile", "insufficientFilePermissions", "copyRequiresWriterPermission", "forbidden"}
CANT_LEAVE = {"cannotModifyInheritedPermission", "cannotDeleteInheritedPermission", "insufficientFilePermissions", "forbidden"}


def _lower(emails: list[str]) -> str:
    return json.dumps([email.strip().lower() for email in emails])


def choose(conn: sqlite3.Connection, emails: list[str], group: str | None, file_ids: list[str] | None,
           skip_owners: list[str] | None = None) -> tuple[list[sqlite3.Row], int]:
    """Files to copy, and how many more already have a copy."""
    if group:
        where = ("f.owner_email IN (SELECT m.value FROM group_members m JOIN people_groups g ON g.id = m.group_id"
                 " WHERE m.match_type = 'email' AND g.name = ?)")
        values = [group]
    elif file_ids:
        where = ("f.id IN (WITH RECURSIVE below(id) AS (SELECT value FROM json_each(?)"
                 " UNION SELECT p.file_id FROM file_parents p JOIN below b ON p.parent_id = b.id) SELECT id FROM below)")
        values = [json.dumps(file_ids)]
        if skip_owners:  # A file that was ticked itself is still copied.
            where += (" AND (COALESCE(f.owner_email, '') NOT IN (SELECT value FROM json_each(?)) OR f.id IN (SELECT value FROM json_each(?)))")
            values += [_lower(skip_owners), json.dumps(file_ids)]
    else:
        where, values = "f.owner_email IN (SELECT value FROM json_each(?))", [_lower(emails)]
    return _uncopied(conn, where, values)


def choose_reached(conn: sqlite3.Connection, emails: list[str], domain: str | None,
                   skip_owners: list[str] | None = None) -> tuple[list[sqlite3.Row], int]:
    """Files someone else owns that these addresses, or anyone at this domain, own or were given access to.

    Files that belong to another address of the same person are left out, because they still have those.
    """
    if domain:
        domain = domain.strip().lower()
        given, owner, covered = "+p.domain = ?", "f.owner_email LIKE '%@' || ?", "{} LIKE '%@' || ?"
        values: list[Any] = [domain] * 4
    else:
        given, owner = (f"{column} IN (SELECT value FROM json_each(?))" for column in ("+p.email_address", "f.owner_email"))
        covered, values = "{} IN (SELECT value FROM json_each(?))", [_lower(emails)] * 4
    others = (f"SELECT b.email FROM linked_addresses a JOIN linked_addresses b ON b.main = a.main WHERE {covered.format('a.email')}"
              f" AND NOT ({covered.format('b.email')}) UNION SELECT value FROM json_each(?)")
    return _uncopied(conn, f"(EXISTS (SELECT 1 FROM permissions p WHERE p.file_id = f.id AND p.role != 'owner' AND {given}) OR {owner})"
                           f" AND COALESCE(f.owner_email, '') NOT IN ({others})", [*values, _lower(skip_owners or [])])


def _uncopied(conn: sqlite3.Connection, where: str, values: list[Any]) -> tuple[list[sqlite3.Row], int]:
    rows = conn.execute(f"SELECT f.*, {HAS_COPY} AS has_copy FROM files f WHERE {COPYABLE} AND {where}"
                        " ORDER BY f.owner_email, f.full_path", values).fetchall()
    fresh = [row for row in rows if not row["has_copy"]]
    return fresh, len(rows) - len(fresh)


def whereabouts(conn: sqlite3.Connection, copy_ids: list[str]) -> dict[str, dict[str, Any]]:
    """Where copies are saved, for those the local list already knows."""
    marks = ",".join("?" * len(copy_ids))
    return {row["id"]: {"copy_path": row["full_path"], "copy_folder_id": row["folder"]} for row in conn.execute(
        "SELECT f.id, f.full_path, (SELECT MIN(parent_id) FROM file_parents WHERE file_id = f.id) AS folder"
        f" FROM files f WHERE f.id IN ({marks})", copy_ids)}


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

    def _show(self, copy_id: str, again: bool = False) -> None:
        """Add a copy and its folders to the local list now, instead of at the next sync. With `again`, something already listed is read again."""
        state = self._conn.execute("SELECT account_email, root_folder_id FROM sync_state").fetchone()
        current, seen, found_here = copy_id, set[str](), list[str]()
        try:
            while current and current != state["root_folder_id"] and current not in seen:
                if not (again and current == copy_id) and self._conn.execute("SELECT 1 FROM files WHERE id = ?", (current,)).fetchone():
                    break
                seen.add(current)
                found_here.append(current)
                found = self._client.file_details(current)
                with sync.exclusive(self._conn):
                    sync._store(self._conn, self._client, found, state["account_email"], sync._now())
                current = (found.get("parents") or [None])[0]
        except DriveError:
            pass  # The copy is made and recorded. The next sync adds whatever is missing here.
        # Where it is, so the lists can show it before the run ends and every path is worked out again.
        with sync.exclusive(self._conn):
            for file_id in reversed(found_here):
                self._conn.execute("UPDATE files SET full_path = '/' || name, depth = 1 WHERE id = ? AND full_path IS NULL AND EXISTS (SELECT 1 FROM file_parents WHERE file_id = files.id AND parent_id = ?)",
                                   (file_id, state["root_folder_id"]))
                self._conn.execute("UPDATE files SET (full_path, depth) = (SELECT p.full_path || '/' || files.name, p.depth + 1 FROM file_parents c JOIN files p ON p.id = c.parent_id"
                                   " WHERE c.file_id = files.id AND p.full_path IS NOT NULL ORDER BY p.depth LIMIT 1) WHERE id = ? AND full_path IS NULL", (file_id,))

    def _record(self, item: sqlite3.Row, owner: str, copy_id: str) -> str:
        self._conn.execute("INSERT INTO copies (original_id, copy_id, name, owner_email, copied_at, path) VALUES (?, ?, ?, ?, ?, ?)"
                           " ON CONFLICT (original_id) DO UPDATE SET copy_id = excluded.copy_id, copied_at = excluded.copied_at,"
                           " path = excluded.path, left_at = NULL",
                           (item["file_id"], copy_id, item["file_name"], owner, sync._now(), item["file_path"]))
        self._show(copy_id)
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


# Leaving the originals

def why_stay(conn: sqlite3.Connection, row: sqlite3.Row) -> str | None:
    """Why this account can't leave a file yet, as far as the last sync shows."""
    if row["owned_by_me"]:
        return "yours"
    if row["is_folder"] or row["drive_id"]:
        return "not_a_file"
    if not conn.execute(f"SELECT {HAS_COPY} FROM files f WHERE f.id = ?", (row["id"],)).fetchone()[0]:
        return "no_copy"
    if row["permission_id"] and row["source_file_id"] not in (None, row["id"]):
        return "through_folder"
    return None


def why_named_on(row: sqlite3.Row) -> str | None:
    """Why this account can't take itself off an item, copied or not, as far as the last sync shows."""
    if row["owned_by_me"]:
        return "yours"
    if row["drive_id"]:
        return "in_shared_drive"
    if row["permission_id"] and row["source_file_id"] not in (None, row["id"]):
        return "through_folder"
    # When Google hides the sharing, only trying can tell.
    return "not_named" if not row["permission_id"] and row["permissions_known"] else None


BELOW = ("WITH RECURSIVE below(id) AS (SELECT value FROM json_each(?)"
         " UNION SELECT p.file_id FROM file_parents p JOIN below b ON p.parent_id = b.id)")


def contents(conn: sqlite3.Connection, folder_ids: list[str]) -> list[sqlite3.Row]:
    """Everything in these folders at any depth, without the folders themselves."""
    chosen = json.dumps(folder_ids)
    return conn.execute(f"{BELOW} SELECT f.*, {HAS_COPY} AS has_copy FROM files f WHERE f.id IN (SELECT id FROM below)"
                        " AND f.id NOT IN (SELECT value FROM json_each(?)) AND f.trashed = 0 ORDER BY f.full_path", (chosen, chosen)).fetchall()


def my_roles(conn: sqlite3.Connection, file_ids: list[str]) -> dict[str, str]:
    """What this account may do, where it's named."""
    return dict(conn.execute("SELECT p.file_id, p.role FROM permissions p, sync_state s WHERE p.file_id IN (SELECT value FROM json_each(?))"
                             " AND (p.email_address = s.account_email OR p.permission_id = s.my_permission_id)", (json.dumps(file_ids),)).fetchall())


def why_no_copy(row: sqlite3.Row, role: str | None) -> str | None:
    """Why a file someone else owns can't be copied, as far as the last sync shows. Google has the last word."""
    if row["mime_type"] == SHORTCUT:
        return "shortcut"
    return "no_copying" if row["copy_requires_writer_permission"] and role in ("reader", "commenter") else None


def named_on(conn: sqlite3.Connection, file_ids: list[str]) -> list[sqlite3.Row]:
    """These items, each with this account's own permission on it, if it has one."""
    account = conn.execute("SELECT account_email FROM sync_state").fetchone()[0]
    return conn.execute("SELECT f.*, p.permission_id, p.role, p.source_file_id FROM files f LEFT JOIN permissions p ON p.file_id = f.id"
                        " AND (p.email_address = ? OR p.permission_id = (SELECT my_permission_id FROM sync_state)) AND p.role != 'owner' WHERE f.id IN (SELECT value FROM json_each(?))"
                        " GROUP BY f.id ORDER BY f.owner_email, f.full_path", (account, json.dumps(file_ids))).fetchall()


def choose_to_leave(conn: sqlite3.Connection, file_ids: list[str]) -> list[tuple[sqlite3.Row, str | None]]:
    return [(row, why_stay(conn, row)) for row in named_on(conn, file_ids)]


def _moment(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _same(original: dict[str, Any], copy: dict[str, Any]) -> bool:
    """Whether the copy still has everything. Files Google can fingerprint are compared, and others go by when they changed."""
    if original.get("md5Checksum") and copy.get("md5Checksum"):
        return bool(original["md5Checksum"] == copy["md5Checksum"])
    return bool(original.get("modifiedTime") and copy.get("createdTime")
                and _moment(original["modifiedTime"]) <= _moment(copy["createdTime"]))


class Leaver:
    """Takes this account off files other people own, one at a time, after checking the copy in Drive itself."""

    def __init__(self, conn: sqlite3.Connection, client: Any):
        self._conn, self._client = conn, client
        self._me: str | None = None

    def _left(self, file_id: str) -> None:
        self._conn.execute("UPDATE copies SET left_at = ? WHERE original_id = ?", (sync._now(), file_id))

    def _look(self, file_id: str) -> dict[str, Any] | None:
        try:
            return self._client.leave_details(file_id)
        except DriveError as exc:
            if exc.status == 404:
                return None
            raise

    def _why_unsafe(self, file_id: str, found: dict[str, Any]) -> str | None:
        """Why this account's copy of a file can't replace the original."""
        row = self._conn.execute("SELECT copy_id FROM copies WHERE original_id = ?", (file_id,)).fetchone()
        copy = self._look(row["copy_id"]) if row else None
        if not copy or copy.get("trashed") or not copy.get("ownedByMe") or (copy.get("appProperties") or {}).get(COPY_OF) != file_id:
            return "missing"
        return None if _same(found, copy) else "changed"

    def _not_saved(self, folder_id: str) -> list[str]:
        """Names of files in a folder, at any depth, that have no up-to-date copy. Asks Drive, so files added since the last sync count."""
        missing, seen, queue = [], {folder_id}, [folder_id]
        while queue:
            for child in self._client.inside(queue.pop()):
                if child["id"] in seen:
                    continue
                seen.add(child["id"])
                if child["mimeType"] == FOLDER:
                    queue.append(child["id"])
                elif not child.get("ownedByMe") and child["mimeType"] != SHORTCUT and self._why_unsafe(child["id"], child):
                    missing.append(child["name"])
        return missing

    def apply(self, item: sqlite3.Row, before_change: Callable[[], None]) -> tuple[str, str | None, dict[str, Any] | None]:
        file_id, unchanged = item["file_id"], dict[str, Any]()
        abandon = item["action"] == "abandon_file"
        self._me = self._me or self._client.my_permission_id()
        found = self._look(file_id)
        shown = (found or {}).get("permissions") or []
        mine = next((entry for entry in shown if entry["id"] == self._me), None)
        if item["status"] == "started" and (found is None or shown and mine is None):
            self._left(file_id)
            return "succeeded", "Confirmed after an interruption.", None
        if found is None:
            return "skipped", "This file is gone, or you can no longer open it.", unchanged
        if found.get("ownedByMe"):
            return "skipped", "You own this now.", unchanged
        folder = found.get("mimeType") == FOLDER
        if folder and not abandon:
            missing = self._not_saved(file_id)
            if missing:
                more = f" and {len(missing) - 3} more" if len(missing) > 3 else ""
                return "skipped", (f"You still have this folder, because some files in it have no up-to-date copy: {', '.join(missing[:3])}{more}."
                                   " Files can be new, changed since you copied them, or blocked from copying."), unchanged
        unsafe = None if folder or abandon else self._why_unsafe(file_id, found)
        if unsafe == "missing":
            return "skipped", "Your copy couldn't be found in Drive, so you still have the original. Press Update, then copy it again.", unchanged
        if unsafe == "changed":
            return "skipped", ("The original has changed since you copied it, so you still have it. For a fresh copy, put the old one in"
                               " Drive's trash, press Update, then copy it again."), unchanged
        if mine is None and 0 < len(shown) < 100:
            return "skipped", "You aren't named on this. It reaches you through a link, a group or a folder.", unchanged
        details = (mine or {}).get("permissionDetails") or []
        if details and all(entry.get("inherited") for entry in details):
            return "skipped", "This reaches you through a folder, so you can't leave it by itself.", unchanged
        before_change()
        try:
            self._client.delete_permission(file_id, self._me)
        except DriveError as exc:
            if exc.status == 404 and item["status"] != "started" and self._look(file_id) is not None:
                return "skipped", "You aren't named on this. It reaches you through a link, a group or a folder.", unchanged
            if exc.status == 403 and exc.reasons & CANT_LEAVE:
                return "skipped", "Google doesn't let you leave this by itself. It may reach you through a folder or a group.", unchanged
            if exc.status != 404:
                raise
        self._left(file_id)
        if folder:
            # What was inside is gone for this account too, unless it was shared separately. Only a full sync shows which.
            self._conn.execute("UPDATE sync_state SET needs_full_sync = 1")
        owner = ((found.get("owners") or [{}])[0].get("emailAddress") or "someone else").lower()
        # Kept in History, so it can still be found and asked for later.
        return "succeeded", f"Owned by {owner}: https://drive.google.com/open?id={file_id}" if abandon else None, None
