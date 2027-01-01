"""Dates of photos, and what is kept about a file that was filed with a suggested group."""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timedelta
from typing import Any

FIRST_YEAR = 1990  # A camera whose clock was never set gives an early date.
TAKEN = re.compile(r"(\d{4})[:-](\d\d)[:-](\d\d)")


def taken_day(taken: str | None, created: str | None) -> str | None:
    """The day a photo says it was taken, unless that can't be true."""
    found = TAKEN.match(taken or "")
    if not found:
        return None
    try:
        day = datetime(*map(int, found.groups()))  # type: ignore[arg-type]
    except ValueError:
        return None
    latest = moment(created).replace(tzinfo=None) + timedelta(days=2) if created else None
    return None if day.year < FIRST_YEAR or latest and day > latest else day.strftime("%Y-%m-%d")


def moment(created: str) -> datetime:
    return datetime.fromisoformat(created.replace("Z", "+00:00")).astimezone()  # The day it was here, not in London.


def details(row: sqlite3.Row, group: str) -> dict[str, Any]:
    return {"name": row["name"], "created": row["created_time"], "taken": taken_day(row["taken_time"], row["created_time"]), "camera": row["camera"] or None, "group": group}


def description(kept: dict[str, Any]) -> str:
    """The text for Drive's own description. Never people, addresses or places."""
    parts = [f"Original name: {kept['name']}", kept["created"] and f"Added to Drive: {moment(kept['created']):%Y-%m-%d}", kept["taken"] and f"Photo taken: {kept['taken']}",
             kept["camera"] and f"Camera: {kept['camera']}", f"Filed in: {kept['group']}"]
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
