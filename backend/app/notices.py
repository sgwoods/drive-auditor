"""What changed in Drive between two syncs that the owner would want to know.

This compares the local list before and after a sync. Google can also push changes as they happen, but only to a web server
with a trusted certificate, which a tool that listens only on this Mac doesn't have.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from . import copies

LEVEL = """COALESCE((SELECT MAX(CASE WHEN p.role IN ('writer', 'fileOrganizer', 'organizer') THEN 2 ELSE 1 END)
 FROM permissions p WHERE p.file_id = f.id AND p.type = 'anyone' AND p.deleted = 0), 0)"""


@dataclass
class Before:
    files: dict[str, sqlite3.Row]
    parents: dict[str, str]


def snapshot(conn: sqlite3.Connection) -> Before | None:
    """The state before a sync, or nothing if this is the first one."""
    if not conn.execute("SELECT last_full_sync_at FROM sync_state WHERE id = 1").fetchone()[0]:
        return None
    return Before(
        {row["id"]: row for row in conn.execute(
            "SELECT f.id, f.name, f.owner_email, f.owned_by_me, f.modified_time, f.permissions_known, f.full_path,"
            f" {LEVEL} AS level FROM files f")},
        dict(conn.execute("SELECT file_id, MIN(parent_id) FROM file_parents GROUP BY file_id").fetchall()))


def record(conn: sqlite3.Connection, before: Before | None, now: str) -> int:
    """Save what changed and return how many notices were added."""
    if before is None:
        return 0
    after = {row["id"]: row for row in conn.execute(
        "SELECT f.id, f.name, f.owner_email, f.modified_time, f.permissions_known, f.full_path,"
        f" {LEVEL} AS level, (SELECT p.source_file_id FROM permissions p WHERE p.file_id = f.id AND p.type = 'anyone'"
        " AND p.deleted = 0 ORDER BY p.role = 'writer' DESC LIMIT 1) AS source FROM files f")}
    found = [*_lost(conn, before, after), *_public(before, after), *_originals(conn, before, after)]
    conn.executemany(
        "INSERT OR REPLACE INTO notices (kind, file_id, name, path, owner_email, inside, found_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(kind, row["id"], row["name"], row["full_path"], row["owner_email"], inside, now) for kind, row, inside in found])
    return len(found)


def _lost(conn: sqlite3.Connection, before: Before, after: dict):
    """Other people's items that are no longer in the list. A lost folder is one notice, with a count of what was inside."""
    left = {row[0] for row in conn.execute("SELECT original_id FROM copies WHERE left_at IS NOT NULL")}
    lost = {file_id for file_id, row in before.files.items()
            if file_id not in after and not row["owned_by_me"] and file_id not in left}
    inside: dict[str, int] = dict.fromkeys(lost, 0)
    tops = set()
    for file_id in lost:
        top, seen = file_id, {file_id}
        while (parent := before.parents.get(top)) in lost and parent not in seen:
            top = parent
            seen.add(top)
        tops.add(top)
        if top != file_id:
            inside[top] += 1
    for top in sorted(tops):
        yield "lost", before.files[top], inside[top]


def _public(before: Before, after: dict):
    """Items that a link now opens, or now lets people edit. What follows from a folder is left to that folder's notice."""
    for file_id, row in after.items():
        old = before.files.get(file_id)
        level = old["level"] if old else 0
        if row["level"] <= level or (old and not old["permissions_known"]):
            continue
        source = row["source"]
        if source != file_id:
            above = before.files.get(source)
            moved_in = old and above and above["level"] >= row["level"]
            if not moved_in:
                continue
        yield "public_edit" if row["level"] == 2 else "public", row, 0


def _originals(conn: sqlite3.Connection, before: Before, after: dict):
    """Originals that changed after they were copied."""
    for (file_id,) in conn.execute("SELECT c.original_id FROM copies c JOIN files f ON f.id = c.original_id"
                                   f" WHERE {copies.CHANGED_SINCE}").fetchall():
        old = before.files.get(file_id)
        if old and old["modified_time"] != after[file_id]["modified_time"]:
            yield "original", after[file_id], 0
