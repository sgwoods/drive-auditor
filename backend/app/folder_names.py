"""Better names for folders with general ones, such as "Video", and renaming them.

A suggestion comes from the files in the folder: their dates, a word most of their names share, where most of the photos were taken, or a collection that holds most of them.
Without any of those there is no suggestion. Suggesting reads only the local database. Only remediation.py runs the renaming.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from collections.abc import Callable
from typing import Any

from . import collections, copies, moves, photo_details, search
from .drive_client import DriveError
from .photos import Photo, main_place, moment

KINDS = {"photo": "photos", "picture": "photos", "pic": "photos", "image": "photos", "video": "videos", "movie": "videos", "clip": "videos", "scan": "scans",
         "screenshot": "screenshots", "document": "documents", "doc": "documents", "recording": "recordings"}
# Where something came from, or that nobody named it. None of these say what it is about.
GENERAL = {*KINDS, "iphone", "ipad", "android", "phone", "mobile", "camera", "cam", "roll", "dcim", "upload", "uploaded", "download", "downloaded", "scanned", "file", "folder", "stuff",
           "misc", "miscellaneous", "untitled", "new", "temp", "tmp", "other", "attachment", "media", "export", "import", "unsorted", "random", "assorted", "various"}
FILLER = {"my", "the", "and", "of", "from", "to", "for", "a", "copy", "old", "sort"}
# What cameras and apps put in the names of files.
CAMERA = {"img", "image", "dsc", "dscn", "dscf", "mvi", "vid", "mov", "pxl", "gopr", "screen", "shot", "final", "draft", "version", "edited"}
FEWEST = 3
MOST = 0.6
WORDS = re.compile(r"[^\W\d_]+")
YEAR = re.compile(r"(?<!\d)(19|20)\d\d(?!\d)")
ARCHIVE = f"/{copies.ARCHIVE}/"


def _plain(word: str) -> str:
    return word[:-1] if word.endswith("s") and len(word) > 3 else word


def is_general(name: str) -> bool:
    """Whether a folder's name says only what kind of thing is in it, or nothing at all."""
    words = [_plain(word) for word in WORDS.findall(search.fold(name))]
    return not YEAR.search(name) and any(word in GENERAL for word in words) and all(word in GENERAL or word in FILLER for word in words)


def _span(files: list[Photo]) -> tuple[str, str, bool]:
    """The dates in short, how they were found, and whether a few files fall outside. Nothing when they spread over years."""
    taken = [photo.day for photo in files if photo.day]
    by_photo = len(taken) >= max(FEWEST, len(files) * MOST)
    days = sorted(taken if by_photo else [f"{moment(photo.created):%Y-%m-%d}" for photo in files if photo.created])
    if len(days) < FEWEST:
        return "", "", False
    edge = len(days) // 20  # One stray file shouldn't decide.
    first, last = days[edge], days[-1 - edge]
    span = (first if first == last else first[:7] if first[:7] == last[:7] else first[:4] if first[:4] == last[:4]
            else f"{first[:4]} to {last[:4]}" if int(last[:4]) - int(first[:4]) <= 2 else "")
    return span, "taken" if by_photo else "added", (first, last) != (days[0], days[-1])


def _shared_words(files: list[sqlite3.Row]) -> str:
    """Words that most of the files have in their names, in the order they come."""
    found: Counter[str] = Counter()
    spelled: dict[str, str] = {}
    order: list[str] = []
    for row in files:
        here = WORDS.findall(row["name"].rpartition(".")[0] or row["name"])
        for word in here:
            key = search.fold(word)
            if key not in spelled:
                spelled[key] = word
                order.append(key)
        found.update({search.fold(word) for word in here})
    enough = max(FEWEST, len(files) * MOST)
    return " ".join([spelled[key] for key in order if found[key] >= enough and len(key) > 3 and _plain(key) not in GENERAL | CAMERA and key not in CAMERA | FILLER][:4])


def _kind(name: str, files: list[sqlite3.Row]) -> str:
    for word in WORDS.findall(search.fold(name)):
        if _plain(word) in KINDS:
            return KINDS[_plain(word)]
    kind, number = Counter((row["mime_type"] or "").split("/")[0] for row in files).most_common(1)[0]
    return {"image": "photos", "video": "videos", "audio": "recordings"}.get(kind, "files") if number >= len(files) * MOST else "files"


def suggest(conn: sqlite3.Connection, skipped: bool = False) -> dict[str, Any]:
    passed = {row[0] for row in conn.execute("SELECT folder_id FROM name_skipped")}
    general = [row for row in conn.execute("SELECT * FROM files WHERE is_folder = 1 AND owned_by_me = 1 AND trashed = 0 AND drive_id IS NULL AND full_path LIKE '/%' ORDER BY fold(full_path)")
               if is_general(row["name"]) and not row["full_path"].startswith(ARCHIVE)]
    sets: list[tuple[str, set[str]]] = []
    for row in conn.execute("SELECT * FROM collections ORDER BY fold(name)").fetchall() if general else ():
        try:
            query, values = collections.members(conn, row)
        except search.SearchError:
            continue
        with collections.LOCK:
            sets.append((row["name"], {found[0] for found in conn.execute(query, values)}))
    items, unclear = [], 0
    for folder in general:
        above = folder["full_path"].split("/")[1:-1]
        if above and YEAR.search(above[-1]):
            continue  # "Photos" inside "Lake trip 2018" is clear enough.
        if (folder["id"] in passed) != skipped:
            continue
        inside = copies.contents(conn, [folder["id"]])
        files = [row for row in inside if not row["is_folder"]]
        loose = conn.execute("SELECT COUNT(*) FROM file_parents p JOIN files f ON f.id = p.file_id WHERE p.parent_id = ? AND f.is_folder = 0 AND f.trashed = 0", (folder["id"],)).fetchone()[0]
        if loose < FEWEST:  # Empty, or only there to hold other folders.
            unclear += bool(inside)
            continue
        known = list(photo_details.photos(conn, [row["id"] for row in files]).values())
        span, dated_by, strays = _span(known)
        ids = {row["id"] for row in files}
        share, collection = max(((len(ids & members), name) for name, members in sets), default=(0, ""), key=lambda one: one[0])
        collection = collection if share * 2 > len(ids) else ""
        shared = "" if collection else _shared_words(files)
        where = main_place(known)
        words = collection or shared or (where[0].name if where else "")
        if not span and not words:
            unclear += 1
            continue
        kind = _kind(folder["name"], files)
        # "iPhone Photos" still says something, so it stays when there is nothing better.
        rest = kind if collection or shared or not any(_plain(word) in KINDS for word in WORDS.findall(search.fold(folder["name"]))) else folder["name"]
        people = conn.execute("SELECT COUNT(*) FROM permissions WHERE file_id = ? AND role != 'owner' AND deleted = 0", (folder["id"],)).fetchone()[0]
        items.append({"id": folder["id"], "name": folder["name"], "path": folder["full_path"], "suggestion": " ".join(part for part in (span, words, rest) if part)[:100],
                      "span": span, "dated_by": dated_by, "strays": strays, "collection": collection, "shared_words": shared, "place": where[0].full if where else "", "placed": where[1] if where else 0, "files": len(files), "shared_with": people,
                      "samples": [row["name"] for row in files[:3]]})
    return {"items": items, "unclear": unclear, "skipped": sum(folder["id"] in passed for folder in general), "places": photo_details.coverage(conn)}


def skip(conn: sqlite3.Connection, folder_ids: list[str], skipped: bool, now: str) -> None:
    if skipped:
        conn.executemany("INSERT OR IGNORE INTO name_skipped (folder_id, skipped_at) VALUES (?, ?)", [(folder_id, now) for folder_id in folder_ids])
    else:
        conn.executemany("DELETE FROM name_skipped WHERE folder_id = ?", [(folder_id,) for folder_id in folder_ids])


# Renaming

Choice = tuple[sqlite3.Row, str, str | None]  # A folder, its new name, and why it stays as it is, if it does.


def choose(conn: sqlite3.Connection, wanted: dict[str, str]) -> list[Choice]:
    rows = conn.execute("SELECT * FROM files WHERE id IN (SELECT value FROM json_each(?)) AND is_folder = 1 AND trashed = 0 ORDER BY depth, full_path", (json.dumps(list(wanted)),)).fetchall()
    return [(row, wanted[row["id"]].strip(), "in_shared_drive" if row["drive_id"] else "not_yours_name" if not row["owned_by_me"]
             else "outside_my_drive" if moves.outside(row) else "same_name" if row["name"] == wanted[row["id"]].strip() else None) for row in rows]


def undo(conn: sqlite3.Connection, job_id: str) -> list[Choice]:
    """Every folder an earlier run renamed, with the name it had."""
    return [(row, row["old_name"], "outside_my_drive" if moves.outside(row) else "renamed_since" if row["name"] != row["new_name"] else "not_yours_name" if not row["owned_by_me"] else None) for row in conn.execute(
        "SELECT f.*, r.old_name, r.new_name FROM job_renames r JOIN job_items i ON i.job_id = r.job_id AND i.file_id = r.file_id AND i.status IN ('succeeded', 'started')"
        " JOIN files f ON f.id = r.file_id AND f.trashed = 0 WHERE r.job_id = ? ORDER BY f.depth, f.full_path", (job_id,)).fetchall()]


class Renamer:
    """Renames the folders of one run, after looking at each in Drive itself."""

    def __init__(self, conn: sqlite3.Connection, client: Any):
        self._conn, self._client = conn, client
        self._copier = copies.Copier(conn, client)
        self._outside = moves.Outside(conn, client)

    def apply(self, item: sqlite3.Row, before_change: Callable[[], None]) -> tuple[str, str | None, dict[str, Any]]:
        folder_id = item["file_id"]
        planned = self._conn.execute("SELECT * FROM job_renames WHERE job_id = ? AND file_id = ?", (item["job_id"], folder_id)).fetchone()
        try:
            found = self._client.name_details(folder_id)
        except DriveError as exc:
            if exc.status == 404:
                return "skipped", "This is gone, or you can no longer open it.", {}
            raise
        if item["status"] == "started" and found["name"] == planned["new_name"]:
            return self._renamed(folder_id, "Confirmed after an interruption.")
        if not found.get("ownedByMe") or found.get("trashed"):
            return "skipped", "You don't own this any more, or it's in Drive's trash, so its name was left alone.", {}
        if found["name"] != planned["old_name"]:
            return "skipped", "This has been renamed since your last sync, so it was left alone.", {}
        if not (found.get("capabilities") or {}).get("canRename"):
            return "skipped", "Google doesn't let you rename this.", {}
        if self._outside.holds(folder_id):  # Also when the preview was made before it was moved there.
            return "skipped", f"{moves.OUTSIDE}as it is.", {}
        before_change()
        self._client.rename(folder_id, planned["new_name"])
        return self._renamed(folder_id, None)

    def settle(self, item: sqlite3.Row) -> tuple[str, str | None, dict[str, Any]] | None:
        """How a rename that was interrupted and then stopped really ended. Only reads. Nothing while Drive can't say."""
        planned = self._conn.execute("SELECT new_name FROM job_renames WHERE job_id = ? AND file_id = ?", (item["job_id"], item["file_id"])).fetchone()
        try:
            if self._client.name_details(item["file_id"])["name"] == planned["new_name"]:
                return self._renamed(item["file_id"], "This had already been renamed when you stopped.")
        except DriveError as exc:
            return ("skipped", "This is gone, or you can no longer open it.", {}) if exc.status == 404 else None
        return "skipped", "This hadn't been renamed when you stopped, so it kept its name.", {}

    def _renamed(self, folder_id: str, note: str | None) -> tuple[str, str | None, dict[str, Any]]:
        self._copier._show(folder_id, again=True)
        return "succeeded", note, {}
