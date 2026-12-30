"""What each row in a list should warn about, and what the owner has marked as probably finished with. Nothing here changes Drive."""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from . import copies, names, search

SHOWN = 5  # Names listed for each reason. The rest are counted.
EDITS = "p.role IN ('writer', 'fileOrganizer', 'organizer')"


@dataclass
class Worry:
    """What is wrong with one item itself. People who simply haven't been marked don't count."""
    owner: str | None = None  # An untrusted owner.
    people: dict[str, bool] = field(default_factory=dict)  # Untrusted people, groups or domains, and whether they can edit.
    link: bool | None = None  # Whether anyone with the link can edit. None without a link.
    private: bool = False  # Open by link, and looks private.

    @property
    def high(self) -> bool:
        return bool(self.owner or self.people or self.link or self.private)


def worries(conn: sqlite3.Connection) -> dict[str, Worry]:
    """Every item with something wrong. A link that is public on purpose isn't wrong."""
    found: dict[str, Worry] = defaultdict(Worry)
    for row in conn.execute(f"SELECT p.file_id, MAX({EDITS}) AS edits, instr(f.risk_reasons, '\"sensitive_name\"') > 0 AS private"
                            " FROM permissions p JOIN files f ON f.id = p.file_id WHERE p.type = 'anyone' AND p.deleted = 0"
                            f" AND p.file_id NOT IN ({search.KEPT}) GROUP BY p.file_id"):
        found[row["file_id"]].link, found[row["file_id"]].private = bool(row["edits"]), bool(row["private"])
    if conn.execute("SELECT 1 FROM trusted_identities WHERE level = 'untrusted'").fetchone():
        for row in conn.execute(f"SELECT p.file_id, COALESCE(p.email_address, p.domain) AS who, {EDITS} AS edits FROM permissions p"
                                " WHERE (p.email_address IN (SELECT value FROM trusted_identities WHERE level = 'untrusted' AND match_type = 'email')"
                                " OR p.domain IN (SELECT value FROM trusted_identities WHERE level = 'untrusted' AND match_type = 'domain'))"
                                f" AND {search.UNTRUSTED_PERMISSION}"):
            people = found[row["file_id"]].people
            people[row["who"]] = people.get(row["who"], False) or bool(row["edits"])
        for row in conn.execute(f"SELECT f.id, f.owner_email FROM files f WHERE {search.UNTRUSTED_OWNER}"):
            found[row["id"]].owner = row["owner_email"]
    return dict(found)


def _parents(conn: sqlite3.Connection) -> dict[str, list[str]]:
    parents: dict[str, list[str]] = defaultdict(list)
    for file_id, parent_id in conn.execute("SELECT file_id, parent_id FROM file_parents"):
        parents[file_id].append(parent_id)
    return parents


def _above(item: str, parents: dict[str, list[str]], known: dict[str, frozenset[str]]) -> frozenset[str]:
    """Every folder above an item, however deep."""
    if item in known:
        return known[item]
    seen, queue = set(), list(parents.get(item, ()))
    while queue:
        folder = queue.pop()
        if folder not in seen:
            seen.add(folder)
            queue.extend(parents.get(folder, ()))
    known[item] = frozenset(seen)
    return known[item]


def describe(conn: sqlite3.Connection, ids: list[str]) -> dict[str, dict[str, Any]]:
    """The warning and the mark for each of these items. Items with neither are left out."""
    wanted, bad, parents = set(ids), worries(conn), _parents(conn)
    known: dict[str, frozenset[str]] = {}
    inside: dict[str, dict[str, Any]] = {}
    for item, worry in bad.items():
        # Files in one folder have the same folders above them, so ask once for each folder.
        above = {folder for parent in parents.get(item, ()) for folder in (parent, *_above(parent, parents, known))}
        for folder in above & wanted:
            total = inside.setdefault(folder, {"owners": defaultdict(int), "owned": 0, "people": defaultdict(int), "reached": 0, "edited": 0,
                                               "links": 0, "link_edits": 0, "private": 0, "high": False})
            if worry.owner:
                total["owned"] += 1
                total["owners"][worry.owner] += 1
            if worry.people:
                total["reached"] += 1
                total["edited"] += any(worry.people.values())
                for who in worry.people:
                    total["people"][who] += 1
            if worry.link is not None:
                total["links"] += 1
                total["link_edits"] += worry.link
                total["private"] += worry.private
            total["high"] |= worry.high
    flagged = [item for item in wanted if item in bad]
    # Only said beside a real warning. On its own it would mark nearly everything.
    unmarked = dict(conn.execute(f"SELECT p.file_id, COUNT(DISTINCT COALESCE({search.PERSON}, p.domain)) FROM permissions p WHERE p.file_id IN (SELECT value FROM json_each(?))"
                                 f" AND {search.EXTERNAL_PERMISSION} AND {EDITS} AND {search.TRUST_LEVEL} != 'untrusted' GROUP BY p.file_id", (json.dumps(flagged),)).fetchall())
    everyone = {who for item in flagged for who in (*bad[item].people, bad[item].owner) if who}
    everyone |= {who for total in inside.values() for who in (*total["people"], *total["owners"])}
    called = names.best(conn, {who: [who] for who in everyone})

    def most(counts: dict[str, int]) -> list[dict[str, Any]]:
        return [{"who": who, "name": called.get(who), "count": count} for who, count in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))[:SHOWN]]

    marked = {row[0] for row in conn.execute("SELECT file_id FROM finished")}
    result = {}
    for item in ids:
        own, below = bad.get(item), inside.get(item)
        finished = "self" if item in marked else "above" if marked and not marked.isdisjoint(_above(item, parents, known)) else None
        if not (own or below or finished):
            continue
        result[item] = {
            "finished": finished,
            "level": None if not (own or below) else "high" if own and own.high or below and below["high"] else "mid",
            "here": own and {
                "owner": own.owner and {"who": own.owner, "name": called.get(own.owner)},
                "people": [{"who": who, "name": called.get(who), "edits": edits} for who, edits in sorted(own.people.items(), key=lambda pair: (not pair[1], pair[0]))[:SHOWN]],
                "people_total": len(own.people), "link": None if own.link is None else "edit" if own.link else "view", "private": own.private,
                "unmarked": unmarked.get(item, 0)},
            "inside": below and {
                "owned": below["owned"], "owners": most(below["owners"]), "owners_total": len(below["owners"]),
                "reached": below["reached"], "edited": below["edited"], "people": most(below["people"]), "people_total": len(below["people"]),
                "links": below["links"], "link_edits": below["link_edits"], "private": below["private"]},
        }
    return result


def finished(conn: sqlite3.Connection, matched: set[str] | None, family: str) -> dict[str, Any]:
    """Everything marked as probably finished with. What this account owns inside is counted apart, because it could be lost."""
    marked = {row["file_id"]: row["created_at"] for row in conn.execute("SELECT * FROM finished")}
    parents, known = _parents(conn), {}
    about = {row["id"]: row for row in conn.execute(
        "SELECT f.id, f.name, f.full_path AS path, f.mime_type, f.is_folder, f.owned_by_me, f.owner_email, f.size_bytes, f.trashed,"
        f" {copies.HAS_COPY} AS has_copy FROM files f")} if marked else {}
    inside: dict[str, dict[str, int]] = {item: {"mine": 0, "mine_size": 0, "others": 0, "to_copy": 0} for item in marked}
    holds = set(matched or ())
    for item, row in about.items():
        above = _above(item, parents, known) & marked.keys()
        if not above or row["trashed"]:
            continue
        if matched is not None and item in matched:
            holds |= above
        for folder in above:
            total = inside[folder]
            if row["owned_by_me"]:
                total["mine"] += 1
                total["mine_size"] += row["size_bytes"] or 0
            else:
                total["others"] += 1
                total["to_copy"] += not row["is_folder"] and not row["has_copy"] and row["mime_type"] != copies.SHORTCUT
    household = {row[0] for row in conn.execute(
        f"SELECT f.id FROM files f WHERE f.id IN (SELECT file_id FROM finished) AND {family}"
        " AND (SELECT t.level FROM trusted_identities t WHERE t.match_type = 'email' AND t.value = f.owner_email) = 'trusted'")}
    rows = []
    for item, at in marked.items():
        row = about.get(item)
        if row is None or matched is not None and item not in holds:
            continue
        outer = max((folder for folder in _above(item, parents, known) & marked.keys() if folder in about), key=lambda folder: about[folder]["path"] or "", default=None)
        rows.append({"id": item, "name": row["name"], "path": row["path"], "mime_type": row["mime_type"], "is_folder": bool(row["is_folder"]),
                     "owned_by_me": bool(row["owned_by_me"]), "owner_email": row["owner_email"], "marked_at": at, **inside[item],
                     "in_marked": outer and about[outer]["name"], "household": item in household, "has_copy": bool(row["has_copy"]),
                     "inside_match": matched is not None and item not in matched})
    rows.sort(key=lambda row: (row["owned_by_me"] or row["mine"] > 0, search.fold(row["path"] or row["name"]), row["id"]))
    return {"items": rows, "gone": [item for item in marked if item not in about]}
