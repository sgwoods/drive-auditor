"""One number for how much sharing risk is left, from 0 (nothing on Priority To Do) to 100. Lower is better.

It is worked out from the same list as Priority To Do, so the two can't disagree. Each problem has a most it can add. One item adds a third of that,
and every ten times more items adds another sixth, up to all of it at 10,000. So a few serious things show, and thousands of harmless ones don't drown them.
Only problems the owner can fix here count.
"""

from __future__ import annotations

import json
import logging
import math
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from . import search, sync, todo

log = logging.getLogger(__name__)

FORMULA = 2  # Raise this when the weights or the counting change, so old scores aren't compared with new ones.
WEEK = timedelta(days=7)


@dataclass(frozen=True)
class Part:
    title: str
    most: int


# The most each problem can add. Together they make 100.
PARTS = {
    "edit": Part("Anyone with the link can edit", 22),
    "private": Part("Private papers open by link", 20),
    "untrusted": Part("People you don't trust can open your things", 18),
    "old": Part("Addresses no longer in use still have access", 12),
    "findable": Part("Anyone can find these by searching", 8),
    "open": Part("Other open links", 8),
    "lookalike": Part("Addresses one letter off someone you trust", 6),
    "editors": Part("People you haven't marked can edit private papers", 6),
}


def points(most: int, items: int) -> float:
    return round(most * min(1.0, 1 / 3 + math.log10(items) / 6), 1) if items else 0.0


def _part(entry: dict[str, Any]) -> str:
    if entry["rule"]:  # Something the owner said should stay private.
        return "private" if entry["fix"]["id"] == "close" else "editors"
    return "untrusted" if entry["key"].startswith("domain-") else entry["key"]


def _total(parts: list[dict[str, Any]]) -> int:
    exact = sum(part["points"] for part in parts)
    # Never shown as nothing while something is left.
    return min(100, max(1, round(exact))) if exact else 0


def measure(conn: sqlite3.Connection, now: str | None = None) -> tuple[int, list[dict[str, Any]], list[dict[str, Any]]]:
    """The score, what it is made of with the worst first, and the list it came from."""
    entries = todo.every(conn, now)
    items: dict[str, set[tuple[str, str]]] = {key: set() for key in PARTS}
    first: dict[str, str] = {}
    for entry in entries:
        if entry["total"]:
            # The same item under two of the owner's rules counts once.
            items[_part(entry)] |= entry["items"]
            first.setdefault(_part(entry), entry["key"])
    parts = [{"key": key, "title": part.title, "most": part.most, "items": len(items[key]), "points": points(part.most, len(items[key])), "entry": first.get(key)}
             for key, part in PARTS.items()]
    parts.sort(key=lambda part: -part["points"])
    return _total(parts), parts, entries


def record(conn: sqlite3.Connection, now: str | None = None, only_first: bool = False) -> None:
    """Note the score, so a later one can be compared with it. If that fails, the sync or change it belongs to goes on without it."""
    conn.execute("SAVEPOINT score")
    try:
        if not only_first or not conn.execute("SELECT 1 FROM score_history WHERE formula = ?", (FORMULA,)).fetchone():
            now = now or sync._now()
            conn.execute("INSERT OR REPLACE INTO score_history (at, score, formula) VALUES (?, ?, ?)", (now, measure(conn, now)[0], FORMULA))
    except Exception as exc:
        conn.execute("ROLLBACK TO score")
        log.warning("The risk score wasn't saved (%s).", type(exc).__name__)  # Only the kind of error, because its text could name a file.
    finally:
        conn.execute("RELEASE score")


def _time(at: str) -> datetime:
    return datetime.fromisoformat(at.replace("Z", "+00:00"))


_last: dict[str, tuple[tuple[int, ...], dict[str, Any]]] = {}


def current(conn: sqlite3.Connection) -> dict[str, Any]:
    """The report, worked out again only when the database has changed, because every page asks for it."""
    path = Path(conn.execute("PRAGMA database_list").fetchone()[2])
    files = [file.stat() for file in (path, path.with_name(path.name + "-wal")) if file.exists()]
    stamp = tuple(number for file in files for number in (file.st_mtime_ns, file.st_size))
    if _last.get(str(path), ((), {}))[0] != stamp:
        _last[str(path)] = (stamp, report(conn))
    return _last[str(path)][1]


def report(conn: sqlite3.Connection, now: str | None = None) -> dict[str, Any]:
    state = conn.execute("SELECT * FROM sync_state").fetchone()
    now = now or sync._now()
    synced = max(filter(None, (state["last_full_sync_at"], state["last_incremental_sync_at"])), default=None)
    if synced is None:
        return {"score": None}
    score, parts, entries = measure(conn, now)
    history = [dict(row) for row in conn.execute("SELECT at, score FROM score_history WHERE formula = ? ORDER BY at DESC LIMIT 60", (FORMULA,))][::-1]
    week = [row for row in history if _time(now) - _time(row["at"]) <= WEEK]
    start = week[0] if week else history[-1] if history else None
    return {
        "score": score, "synced_at": synced, "parts": [part for part in parts if part["items"]],
        "weights": [{"title": part.title, "most": part.most} for part in PARTS.values()],
        "since": start, "history": history,
        # Said beside the score, because it leaves these out.
        "left_out": {
            "stuck": sum(entry["stuck"] for entry in entries), "aside": sum(len(entry["aside"]) for entry in entries),
            "others": sum(entry["total"] for entry in todo.shared(conn, now)),
            "on_purpose": conn.execute(f"SELECT COUNT(DISTINCT file_id) FROM permissions WHERE type = 'anyone' AND deleted = 0 AND file_id IN ({search.KEPT})").fetchone()[0],
            "unknown": conn.execute("SELECT COUNT(*) FROM files WHERE permissions_known = 0 AND trashed = 0").fetchone()[0]},
    }
