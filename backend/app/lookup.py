"""Find people from a half-remembered name or address."""

from __future__ import annotations

import re
import sqlite3
from functools import lru_cache
from typing import Any

from . import names, search

LIMIT = 25


def _slips(wanted: str, word: str) -> int:
    """How many letters are wrong, missing, extra or swapped."""
    before, last = [], list(range(len(word) + 1))
    for i, a in enumerate(wanted, start=1):
        row = [i]
        for j, b in enumerate(word, start=1):
            cost = min(last[j] + 1, row[j - 1] + 1, last[j - 1] + (a != b))
            if i > 1 and j > 1 and a == word[j - 2] and wanted[i - 2] == b:
                cost = min(cost, before[j - 2] + 1)
            row.append(cost)
        before, last = last, row
    return last[-1]


@lru_cache(maxsize=20000)
def _close(wanted: str, word: str) -> bool:
    allowed = 0 if len(wanted) < 4 else 1 if len(wanted) < 6 else 2
    # Also against the start of a longer word, since the name may still be half typed.
    return bool(allowed) and any(abs(len(part) - len(wanted)) <= allowed and _slips(wanted, part) <= allowed
                                 for part in {word, word[:len(wanted)]})


def _rank(wanted: list[str], text: str, words: list[str]) -> int:
    """3 when every word is there, 2 allowing for misspellings, 1 when only one of several is there, else 0."""
    exact = [term in text for term in wanted]
    if all(exact):
        return 3
    if all(found or any(_close(term, word) for word in words) for term, found in zip(wanted, exact)):
        return 2
    return int(any(found and len(term) >= 4 for term, found in zip(wanted, exact)))


def people(conn: sqlite3.Connection, text: str) -> list[dict[str, Any]]:
    """People on your files who match, best first. Linked addresses are one entry."""
    wanted = search.fold(text).split()
    if not wanted or max(map(len, wanted)) < 2:
        return []
    found: dict[str, dict[str, Any]] = {}
    for row in conn.execute(
            f"SELECT {search.PERSON} AS main, p.email_address AS email, MAX(p.name) AS name, MAX(p.is_group) AS is_group FROM ("
            " SELECT DISTINCT email_address, display_name AS name, type = 'group' AS is_group FROM permissions WHERE type IN ('user', 'group')"
            " UNION SELECT DISTINCT owner_email, owner_display_name, 0 FROM files WHERE owned_by_me = 0) p"
            " WHERE p.email_address IS NOT NULL"
            " AND p.email_address NOT IN (SELECT value FROM trusted_identities WHERE label = 'self')"
            " GROUP BY p.email_address ORDER BY p.email_address"):
        person = found.setdefault(row["main"], {"value": row["main"], "name": None, "is_group": False, "addresses": []})
        person["addresses"].append(row["email"])
        person["is_group"] = person["is_group"] or bool(row["is_group"])
    called = names.best(conn, {person["value"]: person["addresses"] for person in found.values()})
    matches = []
    for person in found.values():
        person["name"] = called.get(person["value"])
        text = search.fold(" ".join([person["name"] or "", *person["addresses"]]))
        # The part after the @ is only matched exactly, or every example.com would look like a misspelling.
        spelled = search.fold(" ".join([person["name"] or "", *(a.partition("@")[0] for a in person["addresses"])]))
        rank = _rank(wanted, text, re.findall(r"[^\W\d_]+", spelled))
        if rank:
            matches.append((rank, person))
    matches.sort(key=lambda match: (-match[0], search.fold(match[1]["name"] or match[1]["value"]), match[1]["value"]))
    results = []
    for rank, person in matches[:LIMIT]:
        condition, values = search.involves(person["value"])
        count = conn.execute(f"SELECT COUNT(*) FROM files f WHERE {condition}", values).fetchone()[0]
        results.append({**person, "file_count": count, "likely": rank > 1})
    return results


def alongside(conn: sqlite3.Connection, entries: list[str], limit: int = 12) -> list[dict[str, Any]]:
    """Other people on the files of the people given, most closely tied to them first."""
    if not entries:
        return []
    conditions, values = [], []
    for entry in entries:
        condition, found = search.involves(entry)
        conditions.append(f"({condition})")
        values.extend(found)
    ids = f"SELECT f.id FROM files f WHERE {' OR '.join(conditions)}"
    rows = conn.execute(
        f"WITH theirs(id) AS MATERIALIZED ({ids}), involved(email, name, is_group, file_id) AS ("
        " SELECT email_address, display_name, type = 'group', file_id FROM permissions"
        " WHERE type IN ('user', 'group') AND role != 'owner' AND deleted = 0 AND email_address IS NOT NULL"
        " UNION ALL SELECT owner_email, owner_display_name, 0, id FROM files WHERE owned_by_me = 0 AND owner_email IS NOT NULL)"
        " SELECT COALESCE(l.main, i.email) AS value, GROUP_CONCAT(DISTINCT i.email) AS addresses, MAX(i.name) AS name,"
        " MAX(i.is_group) AS is_group, COUNT(DISTINCT i.file_id) AS file_count,"
        " COUNT(DISTINCT CASE WHEN i.file_id IN (SELECT id FROM theirs) THEN i.file_id END) AS shared_count"
        " FROM involved i LEFT JOIN linked_addresses l ON l.email = i.email"
        " WHERE i.email NOT IN (SELECT value FROM trusted_identities WHERE label = 'self')"
        " GROUP BY COALESCE(l.main, i.email) HAVING shared_count > 0", values).fetchall()
    chosen = [search.fold(entry) for entry in entries]
    called = names.best(conn, {row["value"]: row["addresses"].split(",") for row in rows})
    people = []
    for row in rows:
        person = {**dict(row), "addresses": sorted(row["addresses"].split(",")), "name": called.get(row["value"]), "is_group": bool(row["is_group"])}
        text = search.fold(" ".join([person["name"] or "", *person["addresses"]]))
        if any(entry in person["addresses"] if search.ADDRESS.fullmatch(entry) else entry in text for entry in chosen):
            continue
        people.append(person)
    # Someone on nearly everything, such as a partner, says little about these people. Someone whose files are mostly
    # these ones says a lot. The 5 keeps a person with a single file from always coming first.
    people.sort(key=lambda p: (-p["shared_count"] / (p["file_count"] + 5), -p["shared_count"], p["value"]))
    return people[:limit]
