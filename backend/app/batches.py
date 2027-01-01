"""Suggested groups for files that are in no folder. Reads only the local database, and never what is inside a file.

Files that reached Drive together are a batch. A batch is split by the day its photos were taken, where Google knows it.
"""

from __future__ import annotations

import re
import sqlite3
from collections import Counter, defaultdict
from datetime import timedelta
from typing import Any

from . import collections, moves, names, search
from .filing import moment, taken_day

TOGETHER = timedelta(seconds=60)  # A long upload arrives a few files at a time, seconds apart.
FEWEST = 3
MOST = 5000  # As many as one change can hold.


def _in_order(name: str) -> list[tuple[int, int, str]]:
    return [(0, int(part), "") if part.isdecimal() else (1, 0, part) for part in re.split(r"(\d+)", search.fold(name)) if part]


def _grouped(files: list[moves.Move]) -> tuple[list[dict[str, Any]], list[moves.Move]]:
    """Batches of files with the day for each, and what is left over."""
    dated = sorted((move for move in files if move.row["created_time"]), key=lambda move: (move.row["created_time"], move.row["id"]))
    batches: list[list[moves.Move]] = []
    for move in dated:
        if batches and moment(move.row["created_time"]) - moment(batches[-1][-1].row["created_time"]) <= TOGETHER:
            batches[-1].append(move)
        else:
            batches.append([move])
    found: list[dict[str, Any]] = []
    alone: dict[str | None, list[moves.Move]] = defaultdict(list)
    for batch in batches:
        days: dict[str | None, list[moves.Move]] = defaultdict(list)
        for move in batch:
            days[taken_day(move.row["taken_time"], move.row["created_time"])].append(move)
        if len(days) == 2 and None in days:  # Videos carry no date, so they go with the only day there is.
            days[next(day for day in days if day)] += days.pop(None)
        for day, members in days.items():
            if len(members) < FEWEST:
                alone[day] += members
            else:
                found.append({"day": day or moment(members[0].row["created_time"]).strftime("%Y-%m-%d"), "dated_by": "taken" if day else "arrived",
                              "why": "together", "members": members})
    rest = [move for move in files if not move.row["created_time"]] + alone.pop(None, [])
    for day, members in alone.items():
        if len(members) < FEWEST:
            rest += members
        else:
            found.append({"day": day, "dated_by": "taken", "why": "day", "members": members})
    return found, rest


def _words(conn: sqlite3.Connection, groups: list[dict[str, Any]]) -> None:
    """Name a group after the collection that holds most of it."""
    best: dict[int, tuple[int, str]] = {}
    for row in conn.execute("SELECT * FROM collections ORDER BY fold(name)").fetchall() if groups else ():
        try:
            query, values = collections.members(conn, row)
        except search.SearchError:
            continue
        with collections.LOCK:
            ids = {found[0] for found in conn.execute(query, values)}
        for number, group in enumerate(groups):
            share = sum(move.row["id"] in ids for move in group["members"])
            if share * 2 > len(group["members"]) and share > best.get(number, (0, ""))[0]:
                best[number] = share, row["name"]
    for number, group in enumerate(groups):
        group["words"] = best.get(number, (0, ""))[1]


def _people(conn: sqlite3.Connection, file_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
    on: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for file_id in file_ids:
        for row in conn.execute("SELECT type, role, email_address AS email, domain FROM permissions WHERE file_id = ? AND role != 'owner' AND deleted = 0"
                                " ORDER BY type, email_address", (file_id,)):
            on[file_id].append(dict(row))
    emails = {one["email"] for people in on.values() for one in people if one["email"]}
    called = names.best(conn, {email: [email] for email in emails})
    for people in on.values():
        for one in people:
            one["name"] = called.get(one["email"])
    return on


def suggest(conn: sqlite3.Connection, skipped: bool = False) -> dict[str, Any]:
    """Groups to accept or skip, or the ones that were skipped. Files that can't be grouped are only counted."""
    passed = {row[0] for row in conn.execute("SELECT file_id FROM loose_skipped")}
    loose = [move for move in moves.loose(conn) if not move.row["is_folder"] and move.reason in (None, "maybe_hidden")]
    groups, rest = _grouped([move for move in loose if (move.row["id"] in passed) == skipped])
    groups = [{**group, "members": group["members"][start:start + MOST]} for group in groups for start in range(0, len(group["members"]), MOST)]
    groups.sort(key=lambda group: (-len(group["members"]), group["day"]))
    _words(conn, groups)
    on = _people(conn, [move.row["id"] for group in groups for move in group["members"] if move.reason])
    for group in groups:
        members = sorted(group.pop("members"), key=lambda move: (_in_order(move.row["name"]), move.row["id"]))
        group["id"] = min(move.row["id"] for move in members)
        group["size"] = sum(move.row["size_bytes"] or 0 for move in members)
        kinds = Counter((move.row["mime_type"] or "").split("/")[0] for move in members)
        group["pictures"] = kinds["image"] + kinds["video"]
        group["files"] = [{
            "id": move.row["id"], "name": move.row["name"], "mime_type": move.row["mime_type"], "size": move.row["size_bytes"],
            "owned_by_me": True, "owner_email": move.row["owner_email"], "created": move.row["created_time"],
            "taken": taken_day(move.row["taken_time"], move.row["created_time"]), "twin": move.about["twin"],
            # Someone else can open it, so it may be in a folder that this account can't see.
            "stays": bool(move.reason), "people": on.get(move.row["id"], [])} for move in members]
    return {"groups": groups, "alone": len(rest), "skipped": sum(move.row["id"] in passed for move in loose),
            # Saved as nothing when Google has no date, so an empty column means it was never asked.
            "dates_missing": any(move.row["taken_time"] is None and (move.row["mime_type"] or "").startswith("image/") for move in loose)}


def skip(conn: sqlite3.Connection, file_ids: list[str], skipped: bool, now: str) -> None:
    if skipped:
        conn.executemany("INSERT OR IGNORE INTO loose_skipped (file_id, skipped_at) VALUES (?, ?)", [(file_id, now) for file_id in file_ids])
    else:
        conn.executemany("DELETE FROM loose_skipped WHERE file_id = ?", [(file_id,) for file_id in file_ids])
