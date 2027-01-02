"""What is kept about a file that was filed with a suggested group."""

from __future__ import annotations

import sqlite3
from typing import Any

from . import search
from .photos import Photo, moment



def details(photo: Photo, group: str, towns: list[str]) -> dict[str, Any]:
    """What to keep about a file. `towns` is the towns, regions and countries where the group's photos were taken, so a description in Drive can leave that out."""
    return {"name": photo.name, "created": photo.created, "taken": photo.day, "camera": photo.camera, "group": group, "towns": towns}


def known_people(conn: sqlite3.Connection) -> set[str]:
    """Full names of everyone the last sync or the owner named."""
    found = conn.execute("SELECT display_name FROM permissions WHERE display_name IS NOT NULL UNION SELECT name FROM person_names UNION SELECT owner_display_name FROM files WHERE owner_display_name IS NOT NULL")
    return {search.fold(row[0].strip()) for row in found if " " in row[0].strip()}


def description(kept: dict[str, Any], people: set[str] = frozenset()) -> str:  # type: ignore[assignment]
    """The text for Drive's own description. A file or folder name that holds an address a known person's full name or the place a photo was taken is left out."""
    def personal(name: str) -> bool:
        plain = search.fold(name)
        return "@" in name or any(person in plain for person in people) or any(search.fold(town) in plain for town in kept.get("towns", []))
    parts = [not personal(kept["name"]) and f"Original name: {kept['name']}", kept["created"] and f"Added to Drive: {moment(kept['created']):%Y-%m-%d}", kept["taken"] and f"Photo taken: {kept['taken']}",
             kept["camera"] and f"Camera: {kept['camera']}", not personal(kept["group"]) and f"Filed in: {kept['group']}"]
    return "\n".join(part for part in parts if part)


def record(conn: sqlite3.Connection, file_id: str, kept: dict[str, Any], now: str) -> None:
    conn.execute("INSERT OR IGNORE INTO filed (file_id, name, created_time, taken, camera, folder_name, filed_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                 (file_id, kept["name"], kept["created"], kept["taken"], kept["camera"], kept["group"], now))


def filed(conn: sqlite3.Connection, file_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT name, created_time AS created, taken, camera, folder_name AS folder, filed_at, in_drive FROM filed WHERE file_id = ?", (file_id,)).fetchone()
    if row is None:
        return None
    ended = conn.execute("SELECT target_type AS type, target_email AS who, old_role AS role, timestamp AS at FROM audit_log WHERE file_id = ?"
                         " AND action = 'delete_permission' AND status = 'succeeded' ORDER BY timestamp", (file_id,))
    return {**dict(row), "in_drive": bool(row["in_drive"]), "removed": [dict(one) for one in ended]}
