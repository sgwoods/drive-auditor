"""Named sets of related items. They are notes about Drive and never change it."""

from __future__ import annotations

import json
import sqlite3
import threading
from typing import Any

from . import queries, search

# Each search calls back into Python for every file. Two such queries at once take far longer than one after the other.
LOCK = threading.Lock()
Row = sqlite3.Row | dict[str, Any]


def _searches(conn: sqlite3.Connection, terms: list[str]) -> list[tuple[str, list[object]]]:
    """One condition for each search. A search has to match in full, and any one of them is enough."""
    found = []
    for term in terms:
        queries.check_groups(conn, term)
        conditions, values = search.parse(term)
        if not conditions:
            raise search.SearchError(f"'{term}' has nothing to search for.")
        found.append((" AND ".join(conditions), values))
    return found


def _people(entries: list[str]) -> list[tuple[str, list[object]]]:
    return [search.involves(entry) for entry in entries]


def members(conn: sqlite3.Connection, row: Row) -> tuple[str, list[object]]:
    """A query for the ids in a collection."""
    sides = [side for side in (_searches(conn, json.loads(row["terms"])), _people(json.loads(row["people"]))) if side]
    joined = " AND " if row["match"] == "both" else " OR "
    matches = joined.join("(" + " OR ".join(f"({condition})" for condition, _ in side) + ")" for side in sides) or "0"
    values: list[object] = [value for side in sides for _, found in side for value in found]
    by_hand = "SELECT file_id FROM collection_files WHERE collection_id = ? AND included = {}"
    start = (f"SELECT f.id FROM files f WHERE (({matches}) OR f.id IN ({by_hand.format(1)}))"
             f" AND f.id NOT IN ({by_hand.format(0)})")
    values += [row["id"], row["id"]]
    if not row["include_inside"]:
        return start, values
    # Taking a folder out also takes out what was only here because of it.
    return (f"WITH RECURSIVE inside(id) AS ({start} UNION SELECT c.file_id FROM inside"
            " JOIN file_parents c ON c.parent_id = inside.id"
            f" WHERE c.file_id NOT IN ({by_hand.format(0)})) SELECT id FROM inside"), [*values, row["id"]]


def get(conn: sqlite3.Connection, collection_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM collections WHERE id = ?", (collection_id,)).fetchone()


def check(conn: sqlite3.Connection, terms: list[str]) -> None:
    _searches(conn, terms)


def summary(conn: sqlite3.Connection, row: Row) -> dict[str, Any]:
    result = {"id": row["id"], "name": row["name"], "terms": json.loads(row["terms"]),
              "people": json.loads(row["people"]), "match": row["match"],
              "include_inside": bool(row["include_inside"]), "error": None,
              "item_count": 0, "size": 0, "not_mine_count": 0, "anyone_count": 0, "oldest": None, "newest": None}
    try:
        ids, values = members(conn, row)
    except search.SearchError as exc:  # Such as a group that has since been deleted.
        return {**result, "error": str(exc)}
    counts = conn.execute(
        "SELECT COUNT(*) AS item_count, COALESCE(SUM(f.size_bytes), 0) AS size,"
        " COALESCE(SUM(f.owned_by_me = 0), 0) AS not_mine_count,"
        f" COALESCE(SUM({search.STATES['public']}), 0) AS anyone_count,"
        " MIN(CASE WHEN f.is_folder = 0 THEN f.modified_time END) AS oldest,"
        " MAX(CASE WHEN f.is_folder = 0 THEN f.modified_time END) AS newest"
        f" FROM files f WHERE f.id IN ({ids})", values).fetchone()
    return {**result, **dict(counts)}


def every(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return [summary(conn, row) for row in conn.execute("SELECT * FROM collections ORDER BY fold(name)").fetchall()]


def detail(conn: sqlite3.Connection, row: Row) -> dict[str, Any]:
    """The collection, how much each search finds on its own, and what was put in or taken out by hand."""
    result = summary(conn, row)
    result["matches"] = [] if result["error"] else [
        {"term": term, "kind": kind, "count": queries.scalar(conn, f"SELECT COUNT(*) FROM files f WHERE {condition}", tuple(values))}
        for kind, terms, found in (("search", result["terms"], _searches(conn, result["terms"])),
                                   ("person", result["people"], _people(result["people"])))
        for term, (condition, values) in zip(terms, found)]
    by_hand = conn.execute(
        "SELECT c.file_id AS id, c.included, f.name, f.full_path AS path FROM collection_files c"
        " JOIN files f ON f.id = c.file_id WHERE c.collection_id = ? ORDER BY fold(f.full_path)", (row["id"],)).fetchall()
    for key, included in (("added", 1), ("removed", 0)):
        result[key] = [{"id": item["id"], "name": item["name"], "path": item["path"]}
                       for item in by_hand if item["included"] == included]
    return result
