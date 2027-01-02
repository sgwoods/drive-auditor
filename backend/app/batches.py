"""Suggested groups for files that are in no folder. Reads only the local database, and never what is inside a file.

Files that reached Drive together are a batch. A batch is split by the day its photos were taken, and by where when that is far apart, if Google knows it.
"""

from __future__ import annotations

import re
import sqlite3
from collections import Counter, defaultdict
from datetime import timedelta
from typing import Any

from . import collections, moves, names, photo_details, search
from .photos import FEWEST, Photo, by_place, main_place, moment

TOGETHER = timedelta(seconds=60)  # A long upload arrives a few files at a time, seconds apart.
MOST = 5000  # As many as one change can hold.


def _in_order(name: str) -> list[tuple[int, int, str]]:
    return [(0, int(part), "") if part.isdecimal() else (1, 0, part) for part in re.split(r"(\d+)", search.fold(name)) if part]


def _grouped(files: list[Photo]) -> tuple[list[dict[str, Any]], list[Photo]]:
    """Batches of files with the day for each, and what is left over."""
    dated = sorted((photo for photo in files if photo.created), key=lambda photo: (photo.created, photo.id))
    batches: list[list[Photo]] = []
    for photo in dated:
        if batches and moment(photo.created) - moment(batches[-1][-1].created) <= TOGETHER:  # type: ignore[arg-type]
            batches[-1].append(photo)
        else:
            batches.append([photo])
    found: list[dict[str, Any]] = []
    alone: dict[str | None, list[Photo]] = defaultdict(list)
    for batch in batches:
        days: dict[str | None, list[Photo]] = defaultdict(list)
        for photo in batch:
            days[photo.day].append(photo)
        if len(days) == 2 and None in days:  # Videos carry no date, so they go with the only day there is.
            days[next(day for day in days if day)] += days.pop(None)
        for day, members in days.items():
            if len(members) < FEWEST:
                alone[day] += members
            else:
                found.append({"day": day or moment(members[0].created).strftime("%Y-%m-%d"), "dated_by": "taken" if day else "arrived",  # type: ignore[arg-type]
                              "why": "together", "members": members})
    rest = [photo for photo in files if not photo.created] + alone.pop(None, [])
    for day, members in alone.items():
        if len(members) < FEWEST:
            rest += members
        else:
            found.append({"day": day, "dated_by": "taken", "why": "day", "members": members})
    # One day in two towns far apart is two groups.
    return [{**group, "members": members} for group in found for members in by_place(group["members"])], rest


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
            share = sum(photo.id in ids for photo in group["members"])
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
    by_id = {move.row["id"]: move for move in loose}
    known = photo_details.photos(conn, by_id)
    groups, rest = _grouped([known[file_id] for file_id in by_id if (file_id in passed) == skipped])
    groups = [{**group, "members": group["members"][start:start + MOST]} for group in groups for start in range(0, len(group["members"]), MOST)]
    groups.sort(key=lambda group: (-len(group["members"]), group["day"]))
    _words(conn, groups)
    on = _people(conn, [photo.id for group in groups for photo in group["members"] if by_id[photo.id].reason])
    for group in groups:
        where = main_place(group["members"])
        group["place"], group["placed"] = ({"name": where[0].name, "full": where[0].full}, where[1]) if where else (None, 0)
        members = sorted((by_id[photo.id] for photo in group.pop("members")), key=lambda move: (_in_order(move.row["name"]), move.row["id"]))
        group["id"] = min(move.row["id"] for move in members)
        group["size"] = sum(move.row["size_bytes"] or 0 for move in members)
        kinds = Counter((move.row["mime_type"] or "").split("/")[0] for move in members)
        group["pictures"] = kinds["image"] + kinds["video"]
        group["files"] = [{
            "id": move.row["id"], "name": move.row["name"], "mime_type": move.row["mime_type"], "size": move.row["size_bytes"],
            "owned_by_me": True, "owner_email": move.row["owner_email"], "created": move.row["created_time"],
            "taken": known[move.row["id"]].day, "twin": move.about["twin"],
            # Someone else can open it, so it may be in a folder that this account can't see.
            "stays": bool(move.reason), "people": on.get(move.row["id"], [])} for move in members]
    return {"groups": groups, "alone": len(rest), "skipped": sum(move.row["id"] in passed for move in loose),
            "dates_missing": photo_details.unread(conn, by_id)}


def skip(conn: sqlite3.Connection, file_ids: list[str], skipped: bool, now: str) -> None:
    if skipped:
        conn.executemany("INSERT OR IGNORE INTO loose_skipped (file_id, skipped_at) VALUES (?, ?)", [(file_id, now) for file_id in file_ids])
    else:
        conn.executemany("DELETE FROM loose_skipped WHERE file_id = ?", [(file_id,) for file_id in file_ids])
