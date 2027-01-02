"""Puts back modified dates that earlier sharing changes altered, before dates.py kept them.

Only an item whose date still falls within seconds of one of this tool's own changes to it counts as altered. Any other date may be a real edit.
The old date comes from a file made from copies of earlier backups, from a past run, or from Google's version history. The day an item was created is
only a guess, and the owner chooses those separately. Finding dates only reads. Only remediation.py runs the repair.
"""

from __future__ import annotations

import json
import sqlite3
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from . import copies, sync
from .drive_client import FOLDER, DriveError

CLEARLY = timedelta(minutes=1)  # Google's history and the modified date can differ by some seconds for the same edit.
NEAR = timedelta(seconds=15)  # The history has this Mac's clock, in whole seconds.
SAVED = "old-dates.json"  # In the account's own folder: {file id: {"modified": date, "source": where it was found}}
GOOGLE = "application/vnd.google-apps."
# Changes to the item itself, a failed repair, and changes to the folder that gave the access.
CHANGES = """SELECT file_id, timestamp FROM audit_log WHERE status = 'succeeded' AND action IN ('delete_permission', 'update_permission', 'check', 'add_me', 'keep_access', 'move_file', 'rename_folder')
 OR status = 'failed' AND action = 'restore_date'
 UNION ALL SELECT i.file_id, o.executed_at FROM job_items i JOIN job_items o ON o.job_id = i.job_id AND o.file_id = i.origin_id AND o.permission_id = i.permission_id
 WHERE i.action = 'check' AND i.status IN ('removed_via_parent', 'changed_via_parent') AND o.status = 'succeeded' AND o.action != 'check' AND o.executed_at IS NOT NULL"""

# Dates saved before a change whose answer was lost. Nothing here can tell whether the change or an edit altered the date after that, so the owner decides.
UNCLEAR = """SELECT k.file_id, k.modified, k.later, COALESCE(i.executed_at, j.completed_at) AS ended FROM kept_dates k JOIN job_items i ON i.id = k.item_id JOIN jobs j ON j.id = i.job_id
 WHERE k.state = 'unsure' OR k.state = 'newer' AND k.span IS NULL OR k.state = 'open' AND i.status = 'started' AND j.status = 'cancelled'
 UNION ALL SELECT m.file_id, json_extract(m.about, '$.modified'), json_extract(m.about, '$.unsure'), COALESCE(i.executed_at, j.completed_at)
 FROM job_moves m JOIN job_items i ON i.job_id = m.job_id AND i.file_id = m.file_id JOIN jobs j ON j.id = m.job_id
 WHERE json_extract(m.about, '$.modified') IS NOT NULL AND (i.status = 'succeeded' AND (json_extract(m.about, '$.unsure') IS NOT NULL OR json_extract(m.about, '$.window') IS NULL)
  OR i.status = 'started' AND j.status = 'cancelled') ORDER BY 4"""


def kind(mime: str | None) -> str:
    return "folder" if mime == FOLDER else "google" if (mime or "").startswith(GOOGLE) else "file"


def _near(done: list[datetime], date: datetime) -> bool:
    at = bisect_left(done, date)
    return any(abs(date - one) <= NEAR for one in done[max(0, at - 1):at + 1])


def _changes(conn: sqlite3.Connection) -> dict[str, list[datetime]]:
    found: dict[str, list[datetime]] = defaultdict(list)
    for file_id, at in conn.execute(CHANGES):
        found[file_id].append(copies._moment(at))
    return {file_id: sorted(times) for file_id, times in found.items()}


def altered(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Everything of this account's own that still shows the time of a change, with the best old date there is."""
    changes = _changes(conn)
    known: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for file_id, modified in conn.execute("SELECT file_id, modified FROM kept_dates WHERE state != 'unsure'"):
        known[file_id].append((modified, "run"))
    history: dict[str, str] = {}
    for file_id, modified, source in conn.execute("SELECT file_id, modified, source FROM old_dates"):
        if source == "history":
            history[file_id] = modified
        else:
            known[file_id].append((modified, source))
    unclear = {row["file_id"]: row for row in conn.execute(UNCLEAR)}
    unsure = {file_id for file_id, row in unclear.items() if row["later"]}
    found = []
    for row in conn.execute("SELECT id, name, full_path, depth, mime_type, modified_time, created_time FROM files WHERE owned_by_me = 1 AND trashed = 0 AND modified_time IS NOT NULL"
                            " AND id IN (SELECT value FROM json_each(?)) ORDER BY depth, fold(full_path)", (json.dumps([*changes, *unclear]),)):
        done, now = changes.get(row["id"], []), copies._moment(row["modified_time"])

        def real(date: str | None) -> bool:
            return row["id"] not in unsure and bool(date) and copies._moment(date) < now and not _near(done, copies._moment(date))  # type: ignore[arg-type]
        near, later = _near(done, now), None
        old, source = max((one for one in known[row["id"]] if real(one[0])), key=lambda one: copies._moment(one[0]), default=(None, None))
        edited = history.get(row["id"])
        if edited and real(edited) and (not old or copies._moment(edited) > copies._moment(old) + CLEARLY):  # An edit between the last backup and the change.
            old, source = edited, "history"
        first = unclear.get(row["id"])
        # This wins over a change that matches, because a change is only logged once the run went on, perhaps just after an edit.
        if first and copies._moment(first["modified"]) < now and first["ended"] and now <= copies._moment(first["ended"]) + NEAR:
            old, source, later = first["modified"], "unclear", first["later"]
        elif not near:
            continue
        if not old and real(row["created_time"]):
            old, source = row["created_time"], "created"
        kept = kind(row["mime_type"])
        found.append({"id": row["id"], "name": row["name"], "path": row["full_path"], "depth": row["depth"], "kind": kept,
                      "altered": row["modified_time"], "old": old, "source": source, "later": later, "no_history": source == "backup" and kept == "google" and row["id"] not in history})
    return found


def without_history(conn: sqlite3.Connection, file_ids: list[str]) -> set[str]:
    """Which of these have nothing from Google's version history, so that a later edit couldn't be noticed."""
    return set(file_ids) - {row[0] for row in conn.execute("SELECT file_id FROM old_dates WHERE source = 'history'")}


def overview(conn: sqlite3.Connection) -> dict[str, Any]:
    changes = _changes(conn)
    mine = conn.execute("SELECT id, synced_at, modified_time, owned_by_me FROM files WHERE trashed = 0 AND modified_time IS NOT NULL AND id IN (SELECT value FROM json_each(?))",
                        (json.dumps(list(changes)),)).fetchall()
    return {"items": altered(conn), "looked": conn.execute("SELECT 1 FROM old_dates").fetchone() is not None,
            # Changed since the last sync, so nobody knows here yet what Drive shows now.
            "unsynced": sum(bool(row["owned_by_me"]) and copies._moment(row["synced_at"]) < changes[row["id"]][-1] for row in mine),
            "others": sum(not row["owned_by_me"] and _near(changes[row["id"]], copies._moment(row["modified_time"])) for row in mine)}


def _from_file(path: Path) -> list[tuple[str, str, str]]:
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        rows = [(str(file_id), str(entry["modified"]), "backup") for file_id, entry in saved.items()]
        for _, modified, _ in rows:
            if copies._moment(modified).tzinfo is None:
                raise ValueError
        return rows
    except FileNotFoundError:
        return []
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise sync.SyncError(f"The file with old dates, {path.name}, can't be read. Make it again from the copies of your backups.") from exc


def look(conn: sqlite3.Connection, client: Any, folder: Path, progress: Callable[[int, int], None] = lambda done, total: None) -> None:
    """Collect old dates, and ask Google's version history about Docs, Sheets and the like, which may know of a later edit. Changes nothing in Drive."""
    def save(rows: list[tuple[str, str, str]]) -> None:
        with sync.exclusive(conn):
            conn.executemany("INSERT INTO old_dates (file_id, modified, source) VALUES (?, ?, ?)"
                             " ON CONFLICT (file_id, source) DO UPDATE SET modified = excluded.modified", rows)
    save(_from_file(folder / SAVED))
    # Google's history of an uploaded file often shows a date of Google's own, and folders have none.
    asking = [item for item in altered(conn) if item["kind"] == "google"]
    found = []
    try:
        for done, item in enumerate(asking):
            progress(done, len(asking))
            try:
                newest = client.last_revision(item["id"])
            except DriveError as exc:
                if exc.status in (403, 404) and "imit" not in "".join(exc.reasons):
                    continue
                raise
            if newest:
                found.append((item["id"], newest, "history"))
    finally:
        save(found)


class Repairer:
    """Puts back the dates of one run, after looking at each item in Drive itself. In job_items, old_role is the altered date and new_role the old one."""

    def __init__(self, conn: sqlite3.Connection, client: Any):
        self._conn, self._client = conn, client

    def apply(self, item: sqlite3.Row, before_change: Callable[[], None]) -> tuple[str, str | None, dict[str, Any]]:
        file_id, was, old = item["file_id"], item["old_role"], item["new_role"]
        try:
            found = self._client.move_details(file_id)
        except DriveError as exc:
            if exc.status == 404:
                return "skipped", "This is gone, or you can no longer open it.", {}
            raise
        now = copies._moment(found["modifiedTime"])
        if now == copies._moment(old):
            return self._done(item, "Confirmed after an interruption." if item["status"] == "started" else "It already had this date.")
        if not found.get("ownedByMe") or found.get("trashed"):
            return "skipped", "You don't own this any more, or it's in Drive's trash, so its date was left alone.", {}
        if now != copies._moment(was):
            return "skipped", "Its date is newer than in the preview, and that may be a real edit, so it was left alone.", {}
        if self._refused(item["job_id"], kind(found.get("mimeType"))):
            return "skipped", "Google didn't accept an old date for the first item of this kind, so this one wasn't tried.", {}
        before_change()
        self._client.keep_date(file_id, old)
        if copies._moment(self._client.move_details(file_id)["modifiedTime"]) != copies._moment(old):  # Not its answer, but what Drive shows.
            return "failed", f"Google didn't keep the old date. It should be {old[:10]}.", {}
        return self._done(item, None)

    def _done(self, item: sqlite3.Row, note: str | None) -> tuple[str, str | None, dict[str, Any]]:
        self._conn.execute("UPDATE files SET modified_time = ? WHERE id = ?", (item["new_role"], item["file_id"]))
        return "succeeded", note, {}

    def _refused(self, job_id: str, what: str) -> bool:
        """Whether none of this kind has worked yet and one has failed. Going on could make every date worse."""
        ended = {(kind(row[0]), row[1]) for row in self._conn.execute(
            "SELECT DISTINCT f.mime_type, i.status FROM job_items i JOIN files f ON f.id = i.file_id WHERE i.job_id = ? AND i.status IN ('failed', 'succeeded')", (job_id,))}
        return (what, "failed") in ended and (what, "succeeded") not in ended
