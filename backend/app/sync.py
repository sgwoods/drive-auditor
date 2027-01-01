"""Full and incremental sync, folder paths and risk scores.

A sync is one transaction: if it fails, the previous data stays as it was.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections import defaultdict, deque
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from . import own, private_words
from .config import Settings
from .drive_client import DriveError

FOLDER = "application/vnd.google-apps.folder"
WRITER_ROLES = {"writer", "fileOrganizer", "organizer"}
MAX_EMBEDDED_PERMISSIONS = 100

Progress = Callable[[str, int], None]


class SyncError(Exception):
    """The sync could not run."""


@dataclass(frozen=True)
class SyncResult:
    total_files: int
    changed: int
    removed: int
    unknown_permissions: int
    needs_full_sync: bool
    notices: int = 0  # Changes worth a look, listed on the Overview page.


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Locked(SyncError):
    """Something else is saving to this database: a sync, a change to Drive, or another command."""


@contextmanager
def exclusive(conn: sqlite3.Connection):
    try:
        conn.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError as exc:
        raise Locked("Something else is using this account's data. Try again when it ends.") from exc
    try:
        yield
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def _state(conn: sqlite3.Connection, client: Any) -> sqlite3.Row:
    state = conn.execute("SELECT * FROM sync_state WHERE id = 1").fetchone()
    if state is None:
        raise SyncError("This database is not linked to an account. Sign in first.")
    if client.account_email() != state["account_email"]:
        raise SyncError("The sign-in belongs to a different account than this database.")
    return state


def full_sync(conn: sqlite3.Connection, client: Any, settings: Settings,
              progress: Progress = lambda stage, count: None) -> SyncResult:
    from . import notices, score, todo  # They read the copy rules, which build on this module.

    with exclusive(conn):
        state = _state(conn, client)
        now = _now()
        # Taken before listing, so changes made meanwhile reach the next incremental sync.
        token = client.start_page_token()
        root_id = client.root_folder_id()
        before = notices.snapshot(conn)
        conn.execute("DELETE FROM files")
        for count, item in enumerate(client.iter_files(), start=1):
            _store(conn, client, item, state["account_email"], now)
            if count % 500 == 0:
                progress("files read", count)
        rebuild_paths(conn, root_id)
        rebuild_sources(conn)
        own.learn(conn, client.my_permission_id())
        rescore(conn, settings)
        total = _count(conn)
        conn.execute(
            "UPDATE sync_state SET root_folder_id = ?, start_page_token = ?, last_full_sync_at = ?,"
            " total_files = ?, needs_full_sync = 0 WHERE id = 1", (root_id, token, now, total))
        todo.record(conn, now)
        score.record(conn, now)
        return SyncResult(total, total, 0, _unknown(conn), False, notices.record(conn, before, now))


def incremental_sync(conn: sqlite3.Connection, client: Any, settings: Settings,
                     progress: Progress = lambda stage, count: None) -> SyncResult:
    from . import notices, score, todo  # They read the copy rules, which build on this module.

    with exclusive(conn):
        state = _state(conn, client)
        if not state["start_page_token"] or not state["last_full_sync_at"]:
            raise SyncError("Run a full sync first.")
        try:
            changes, next_token = client.list_changes(state["start_page_token"])
        except DriveError as exc:
            if exc.status in (400, 404, 410):
                raise SyncError("Drive no longer accepts the saved position. Run a full sync.") from exc
            raise
        now = _now()
        before_sync = notices.snapshot(conn)
        needs_full = bool(state["needs_full_sync"])
        changed = removed = 0
        # Only the last change to a file matters.
        latest = {change["fileId"]: change for change in changes
                  if change.get("changeType", "file") == "file" and change.get("fileId")}
        for count, (file_id, change) in enumerate(latest.items(), start=1):
            if count % 50 == 0:
                progress("changes read", count)
            item = change.get("file") or {}
            before = conn.execute("SELECT is_folder FROM files WHERE id = ?", (file_id,)).fetchone()
            if change.get("removed") or item.get("trashed"):
                if before is None:
                    continue
                if before["is_folder"]:
                    needs_full = True
                    if item.get("trashed"):
                        removed += _delete_descendants(conn, file_id)
                removed += conn.execute("DELETE FROM files WHERE id = ?", (file_id,)).rowcount
                continue
            if not item:
                raise SyncError("Drive sent a change without file details. Run a full sync.")
            old_access = _access(conn, file_id) if before else None
            _store(conn, client, item, state["account_email"], now)
            changed += 1
            if item.get("mimeType") == FOLDER:
                if before is None:
                    # An older folder that appears now was restored or newly shared.
                    needs_full |= _parse(item.get("createdTime")) < _parse(state["last_full_sync_at"])
                else:
                    needs_full |= _access(conn, file_id) != old_access
        rebuild_paths(conn, state["root_folder_id"])
        rebuild_sources(conn)
        own.learn(conn, client.my_permission_id())
        rescore(conn, settings)
        total = _count(conn)
        conn.execute(
            "UPDATE sync_state SET start_page_token = ?, last_incremental_sync_at = ?, total_files = ?,"
            " needs_full_sync = ? WHERE id = 1", (next_token, now, total, int(needs_full)))
        todo.record(conn, now)
        score.record(conn, now)
        return SyncResult(total, changed, removed, _unknown(conn), needs_full, notices.record(conn, before_sync, now))


class FileGone(SyncError):
    """Drive no longer shows this item to the account."""


def refresh_one(conn: sqlite3.Connection, client: Any, settings: Settings, file_id: str) -> None:
    """Bring one item up to date without a sync. An item that is gone is left for the next sync to report."""
    with exclusive(conn):
        state = _state(conn, client)
        before = conn.execute("SELECT is_folder FROM files WHERE id = ?", (file_id,)).fetchone()
        if before is None:
            raise FileGone("This file is not in the last sync.")
        try:
            item = client.file_details(file_id)
        except DriveError as exc:
            if exc.status == 404:
                raise FileGone("You can't open this in Drive any more. It was deleted, or your access was removed. Press Update to refresh your lists.") from exc
            raise
        if item.get("trashed"):
            raise FileGone("This is in the trash in Drive now. Press Update to refresh your lists.")
        old_access = _access(conn, file_id)
        _store(conn, client, item, state["account_email"], _now())
        if before["is_folder"] and _access(conn, file_id) != old_access:
            # Later changes won't mention this folder again, so what is inside it needs a full sync.
            conn.execute("UPDATE sync_state SET needs_full_sync = 1")
        rebuild_paths(conn, state["root_folder_id"])
        rebuild_sources(conn)
        if state["my_permission_id"]:
            own.learn(conn, state["my_permission_id"])
        rescore(conn, settings)


def _parse(value: str | None) -> datetime:
    if not value:
        return datetime.min.replace(tzinfo=timezone.utc)
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _count(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]


def _unknown(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM files WHERE permissions_known = 0").fetchone()[0]


def _access(conn: sqlite3.Connection, file_id: str) -> tuple[Any, set[tuple]]:
    known = conn.execute("SELECT permissions_known FROM files WHERE id = ?", (file_id,)).fetchone()[0]
    rows = conn.execute(
        "SELECT permission_id, role, allow_file_discovery FROM permissions WHERE file_id = ?", (file_id,))
    return known, {tuple(row) for row in rows}


def _delete_descendants(conn: sqlite3.Connection, folder_id: str) -> int:
    return conn.execute(
        "DELETE FROM files WHERE id != ? AND id IN ("
        " WITH RECURSIVE below(id) AS ("
        " SELECT file_id FROM file_parents WHERE parent_id = ?"
        " UNION SELECT p.file_id FROM file_parents p JOIN below ON p.parent_id = below.id)"
        " SELECT id FROM below)", (folder_id, folder_id)).rowcount


def _read_permissions(client: Any, item: dict[str, Any]) -> tuple[list[dict[str, Any]], bool]:
    """Return the permissions and whether the list is known to be complete."""
    embedded = item.get("permissions")
    # Drive leaves `shared` and `permissions` empty for items in shared drives.
    needs_call = bool(item.get("driveId")) or (
        item.get("shared") and (embedded is None or len(embedded) >= MAX_EMBEDDED_PERMISSIONS))
    if not needs_call:
        return embedded or [], embedded is not None
    try:
        return client.list_permissions(item["id"]), True
    except DriveError as exc:
        if exc.status in (403, 404):
            return embedded or [], False
        raise


PERMISSION_COLUMNS = ("file_id, permission_id, type, role, email_address, domain, display_name, allow_file_discovery, deleted,"
                      " expiration_time, inherited, inherited_from")


def _store(conn: sqlite3.Connection, client: Any, item: dict[str, Any], account: str, now: str) -> None:
    permissions, known = _read_permissions(client, item)
    owner = (item.get("owners") or [{}])[0]
    shared = bool(item.get("shared"))
    photo = item.get("imageMediaMetadata") or {}
    if item.get("driveId"):
        shared = any((p.get("emailAddress") or "").lower() != account for p in permissions)
    conn.execute("DELETE FROM files WHERE id = ?", (item["id"],))
    conn.execute(
        "INSERT INTO files (id, name, mime_type, is_folder, drive_id, owned_by_me, owner_email,"
        " owner_display_name, shared, trashed, can_share, copy_requires_writer_permission, size_bytes,"
        " created_time, modified_time, web_view_link, synced_at, permissions_known, taken_time, camera)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (item["id"], item["name"], item["mimeType"], int(item["mimeType"] == FOLDER), item.get("driveId"),
         int(bool(item.get("ownedByMe"))), _lower(owner.get("emailAddress")), owner.get("displayName"),
         int(shared), int(bool(item.get("trashed"))),
         int(bool((item.get("capabilities") or {}).get("canShare"))),
         int(bool(item.get("copyRequiresWriterPermission"))),
         int(item["size"]) if item.get("size") is not None else None,
         item.get("createdTime"), item.get("modifiedTime"), item.get("webViewLink"), now, int(known),
         photo.get("time") or "", " ".join(filter(None, (photo.get("cameraMake"), photo.get("cameraModel"))))))
    conn.executemany("INSERT OR IGNORE INTO file_parents (file_id, parent_id) VALUES (?, ?)",
                     [(item["id"], parent) for parent in item.get("parents") or []])
    conn.executemany(
        f"INSERT OR REPLACE INTO permissions ({PERMISSION_COLUMNS})"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [_permission_row(item["id"], permission) for permission in permissions])


def store_permission(conn: sqlite3.Connection, file_id: str, permission: dict[str, Any]) -> None:
    """Save access that was just added. What is inside a folder also gets it, which only a full sync shows."""
    known = conn.execute("SELECT 1 FROM permissions WHERE file_id = ? AND permission_id = ?", (file_id, permission["id"])).fetchone()
    conn.execute(f"INSERT OR REPLACE INTO permissions ({PERMISSION_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", _permission_row(file_id, permission))
    if not known and conn.execute("SELECT is_folder FROM files WHERE id = ?", (file_id,)).fetchone()[0]:
        conn.execute("UPDATE sync_state SET needs_full_sync = 1")


def _lower(value: str | None) -> str | None:
    return value.lower() if value else None


def _permission_row(file_id: str, permission: dict[str, Any]) -> tuple:
    email = _lower(permission.get("emailAddress"))
    domain = _lower(permission.get("domain")) or (email.rpartition("@")[2] if email else None)
    details = permission.get("permissionDetails") or []
    inherited = bool(details) and all(detail.get("inherited") for detail in details)
    source = next((d.get("inheritedFrom") for d in details if d.get("inheritedFrom")), None)
    return (file_id, permission["id"], permission["type"], permission["role"], email, domain,
            permission.get("displayName"), int(bool(permission.get("allowFileDiscovery"))),
            int(bool(permission.get("deleted"))), permission.get("expirationTime"),
            int(inherited), source if inherited else None)


def rebuild_paths(conn: sqlite3.Connection, root_id: str) -> None:
    """Set full_path and depth breadth-first, so depth is the shortest way down."""
    files = {row["id"]: row for row in conn.execute("SELECT id, name, drive_id, owned_by_me FROM files")}
    children: dict[str, list[str]] = defaultdict(list)
    parents: dict[str, list[str]] = defaultdict(list)
    for file_id, parent_id in conn.execute(
            "SELECT p.file_id, p.parent_id FROM file_parents p JOIN files f ON f.id = p.file_id"
            " ORDER BY f.name, f.id"):
        children[parent_id].append(file_id)
        parents[file_id].append(parent_id)

    placed: dict[str, tuple[str, int]] = {}
    queue: deque[str] = deque()

    def place(file_id: str, path: str, depth: int) -> None:
        if file_id in files and file_id not in placed:
            placed[file_id] = (path, depth)
            queue.append(file_id)

    def descend() -> None:
        while queue:
            current = queue.popleft()
            path, depth = placed[current]
            for child in children[current]:
                place(child, f"{path}/{files[child]['name']}", depth + 1)

    def place_loose(file_id: str) -> None:
        row = files[file_id]
        label = ("[Shared Drive]" if row["drive_id"]
                 else "[Orphaned]" if row["owned_by_me"] else "[Shared with Me]")
        place(file_id, f"{label}/{row['name']}", 1)

    place(root_id, "", 0)
    for child in children[root_id]:
        place(child, f"/{files[child]['name']}", 1)
    descend()
    for file_id in files:
        if not any(parent in files for parent in parents[file_id]):
            place_loose(file_id)
    descend()
    for file_id in files:  # Folders that contain each other can't be reached from outside.
        if file_id not in placed:
            place_loose(file_id)
            descend()
    conn.executemany("UPDATE files SET full_path = ?, depth = ? WHERE id = ?",
                     [(path, depth, file_id) for file_id, (path, depth) in placed.items()])


def rebuild_sources(conn: sqlite3.Connection) -> None:
    """Set source_file_id to the topmost folder that carries the same permission and role.

    Drive does not say where a My Drive share comes from, so this is worked out from the folders.
    """
    parents: dict[str, list[str]] = defaultdict(list)
    for file_id, parent_id in conn.execute("SELECT file_id, parent_id FROM file_parents ORDER BY parent_id"):
        parents[file_id].append(parent_id)
    rows = conn.execute("SELECT file_id, permission_id, role, source_file_id FROM permissions").fetchall()
    roles = {(row[0], row[1]): row[2] for row in rows}
    known: dict[tuple[str, str], str] = {}
    updates = []
    for file_id, permission_id, role, current in rows:
        trail = [file_id]
        seen = {file_id}
        while (trail[-1], permission_id) not in known:
            above = next((parent for parent in parents[trail[-1]]
                          if parent not in seen and roles.get((parent, permission_id)) == role), None)
            if above is None:
                known[(trail[-1], permission_id)] = trail[-1]
                break
            trail.append(above)
            seen.add(above)
        source = known[(trail[-1], permission_id)]
        for item in trail:
            known[(item, permission_id)] = source
        if source != current:
            updates.append((source, file_id, permission_id))
    conn.executemany("UPDATE permissions SET source_file_id = ? WHERE file_id = ? AND permission_id = ?", updates)


def score(file: Any, permissions: list[Any], trust: dict[tuple[str, str], str],
          pattern: re.Pattern[str] | None) -> tuple[int, list[str]]:
    """Score one file from 0 to 100. Each rule counts once."""
    active = [p for p in permissions if not p["deleted"]]
    anyone = [p for p in active if p["type"] == "anyone"]
    points: list[tuple[int, str]] = []
    if any(p["role"] in WRITER_ROLES for p in anyone):
        points.append((50, "anyone_writer"))
    if any(p["allow_file_discovery"] for p in anyone):
        points.append((35, "anyone_discoverable"))
    if any(p["role"] in ("reader", "commenter") for p in anyone):
        points.append((20, "anyone_reader"))
    levels = {_trust_level(p, trust) for p in active if p["type"] != "anyone" and p["role"] in WRITER_ROLES}
    if levels - {"trusted", "mostly"}:
        points.append((20, "untrusted_external_writer"))
    elif "mostly" in levels:
        points.append((10, "mostly_trusted_writer"))
    if any(p["type"] != "anyone" and p["role"] != "owner" and _trust_level(p, trust) == "untrusted" for p in active):
        points.append((30, "untrusted_person"))  # Even just viewing, because the owner doesn't want them here at all.
    if file["shared"] and pattern:
        if pattern.search(private_words.text(file["full_path"], file["name"])):
            points.append((25, "sensitive_name"))
    if not file["permissions_known"]:
        points.append((0, "permissions_unknown"))
    return min(100, sum(value for value, _ in points)), [name for _, name in points]


def _trust_level(permission: Any, trust: dict[tuple[str, str], str]) -> str:
    """A person's own level counts before their domain's. This matches search.TRUST_LEVEL."""
    return (trust.get(("email", permission["email_address"]))
            or trust.get(("domain", permission["domain"])) or "unknown")


def rescore(conn: sqlite3.Connection, settings: Settings) -> None:
    trust = {(row[0], row[1]): row[2] for row in conn.execute("SELECT match_type, value, level FROM trusted_identities")}
    pattern = private_words.pattern(settings)
    permissions: dict[str, list[sqlite3.Row]] = defaultdict(list)
    for row in conn.execute("SELECT * FROM permissions"):
        permissions[row["file_id"]].append(row)
    updates = []
    for file in conn.execute("SELECT id, name, full_path, shared, permissions_known FROM files"):
        value, reasons = score(file, permissions[file["id"]], trust, pattern)
        updates.append((value, json.dumps(reasons), file["id"]))
    conn.executemany("UPDATE files SET risk_score = ?, risk_reasons = ? WHERE id = ?", updates)
    conn.execute("UPDATE sync_state SET words_used = ?", (private_words.signature(settings),))
