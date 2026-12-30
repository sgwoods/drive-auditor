"""Find people from a half-remembered name or address."""

from __future__ import annotations

import json
import re
import sqlite3
from functools import lru_cache
from typing import Any

from . import names, search

LIMIT = 25
DOTS_IGNORED = {"gmail.com", "googlemail.com"}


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


def _one_letter_off(address: str, known: str) -> bool:
    """Whether `address` could be `known` with one letter wrong, missing, extra or swapped."""
    (local, _, domain), (known_local, _, known_domain) = address.partition("@"), known.partition("@")
    if domain == known_domain:
        if domain in DOTS_IGNORED and local.replace(".", "") == known_local.replace(".", ""):
            return False  # Gmail ignores dots, so this is the same mailbox.
        return min(len(local), len(known_local)) >= 5 and _slips(local, known_local) == 1
    return local == known_local and _slips(domain, known_domain) == 1


def near_misses(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    """Addresses that may be a slip for one of the owner's or of someone they trust, so a stranger may have access.

    An address the owner has judged is left out: one with its own trust level, one linked to a person, or one they said is someone else.
    """
    known = {row["email"]: bool(row["mine"]) for row in conn.execute(
        "SELECT value AS email, label = 'self' AS mine FROM trusted_identities WHERE match_type = 'email' AND level IN ('trusted', 'mostly')"
        " UNION SELECT l.email, 0 FROM linked_addresses l JOIN trusted_identities t ON t.match_type = 'email' AND t.value = l.main"
        " AND t.level IN ('trusted', 'mostly') WHERE l.email NOT IN (SELECT value FROM trusted_identities) ORDER BY 2")}
    if not known:
        return {}
    apart = {frozenset(row) for row in conn.execute("SELECT email, other FROM not_same")}
    found = {}
    for (email,) in conn.execute(
            "SELECT DISTINCT email_address FROM permissions WHERE type = 'user' AND deleted = 0 AND email_address IS NOT NULL"
            " AND email_address NOT IN (SELECT value FROM trusted_identities) AND email_address NOT IN (SELECT email FROM linked_addresses)"
            " ORDER BY 1"):
        meant = [other for other in known if other != email and _one_letter_off(email, other) and frozenset((email, other)) not in apart]
        if meant:
            other = max(meant, key=lambda each: known[each])  # The owner's own address matters most.
            found[email] = {"email": other, "mine": known[other]}
    return found


def other_ways(conn: sqlite3.Connection, emails: list[str]) -> dict[str, int]:
    """Things this account owns that these addresses could still open after losing their own access, by how they would get in.

    Links and groups are counted only where they are named now. Google doesn't show who is in a group, so that one is a maybe.
    """
    named = ("SELECT n.file_id FROM permissions n WHERE n.deleted = 0 AND n.role != 'owner' AND n.type IN ('user', 'group')"
             " AND n.email_address IN (SELECT value FROM json_each(:emails))")
    domains = sorted({email.rpartition("@")[2] for email in emails})
    values = {"emails": json.dumps(emails), "domains": json.dumps(domains)}

    def count(where: str) -> int:
        return conn.execute("SELECT COUNT(DISTINCT p.file_id) FROM permissions p JOIN files f ON f.id = p.file_id"
                            f" WHERE f.owned_by_me = 1 AND p.deleted = 0 AND p.role != 'owner' AND {where}", values).fetchone()[0]

    return {"link": count(f"p.type = 'anyone' AND p.file_id IN ({named})"),
            "group": count(f"p.type = 'group' AND p.email_address NOT IN (SELECT value FROM json_each(:emails)) AND p.file_id IN ({named})"),
            "domain": count("p.type = 'domain' AND p.domain IN (SELECT value FROM json_each(:domains))")}


def check_these(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    found = near_misses(conn)
    called = names.best(conn, {near["email"]: [near["email"]] for near in found.values()})
    return [{**_with_count(conn, {"value": email}), "near": {**near, "name": called.get(near["email"])}} for email, near in found.items()]


def _everyone(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    """Everyone on your files except you. Linked addresses are one entry."""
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
    near = near_misses(conn)
    for person in found.values():
        person["name"] = called.get(person["value"])
        person["near_miss"] = near.get(person["value"])
    return found


def _with_count(conn: sqlite3.Connection, person: dict[str, Any]) -> dict[str, Any]:
    condition, values = search.involves(person["value"])
    return {**person, "file_count": conn.execute(f"SELECT COUNT(*) FROM files f WHERE {condition}", values).fetchone()[0]}


def people(conn: sqlite3.Connection, text: str) -> list[dict[str, Any]]:
    """People on your files who match, best first. Linked addresses are one entry."""
    wanted = search.fold(text).split()
    if not wanted or max(map(len, wanted)) < 2:
        return []
    found = _everyone(conn)
    matches = []
    for person in found.values():
        text = search.fold(" ".join([person["name"] or "", *person["addresses"]]))
        # The part after the @ is only matched exactly, or every example.com would look like a misspelling.
        spelled = search.fold(" ".join([person["name"] or "", *(a.partition("@")[0] for a in person["addresses"])]))
        rank = _rank(wanted, text, re.findall(r"[^\W\d_]+", spelled))
        if rank:
            matches.append((rank, person))
    matches.sort(key=lambda match: (-match[0], search.fold(match[1]["name"] or match[1]["value"]), match[1]["value"]))
    return [{**_with_count(conn, person), "likely": rank > 1} for rank, person in matches[:LIMIT]]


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


def _letters(address: str) -> str:
    return "".join(re.findall(r"[^\W\d_]", search.fold(address.partition("@")[0])))


def _same_person(name: list[str], other: list[str], letters: str) -> tuple[int, str]:
    """How likely it is that someone called `name` is also the person called `other` whose address has these letters."""
    first, last = name[0], name[-1]
    if len(name) > 1 and len(other) > 1:
        if name == other:
            return 5, "Same name"
        firsts = first == other[0] or _close(first, other[0]) or _close(other[0], first) or (
            min(len(first), len(other[0])) >= 3 and (first.startswith(other[0]) or other[0].startswith(first)))
        lasts = last == other[-1] or _close(last, other[-1]) or _close(other[-1], last)
        if firsts and lasts:
            return 4, "Nearly the same name"
        return (1, "Same first name") if first == other[0] and len(first) >= 3 else (0, "")
    if other and other[0] != first and not _close(first, other[0]):
        return 0, ""
    if len(name) > 1:
        if len(first) >= 3 and len(last) >= 3 and first in letters and last in letters:
            return 4, "Their name is in the address"
        if len(last) >= 3 and letters in (first[0] + last, last + first[0]) or len(first) >= 3 and letters == first + last[0]:
            return 3, "The address looks like their name"
    if len(first) >= 4 and letters[1:] == first:
        return 1, f"\u201c{first}\u201d is in the address, but may be a surname there"
    if len(first) >= 4 and first in letters:
        return 2, f"\u201c{first}\u201d is in the address"
    return (1, "Same first name") if other and first == other[0] and len(first) >= 3 else (0, "")


def alike(conn: sqlite3.Connection, email: str, limit: int = 8) -> list[dict[str, Any]]:
    """Other people here who may be the same person as this one, most likely first, each with the reason."""
    from .queries import SHARED_NAMES
    everyone = _everyone(conn)
    me = next((person for person in everyone.values() if email.strip().lower() in person["addresses"]), None)
    if me is None:
        return []

    apart = [{row["email"], row["other"]} for row in conn.execute("SELECT email, other FROM not_same")]

    def words(person: dict[str, Any]) -> list[str]:
        return re.findall(r"[^\W\d_]+", search.fold(person["name"] or ""))

    mine, my_letters = words(me), [_letters(address) for address in me["addresses"]]
    found = []
    for person in everyone.values():
        if person is me or person["is_group"] or any({address, mine_too} in apart for address in person["addresses"] for mine_too in me["addresses"]):
            continue
        theirs, best = words(person), (0, "")
        for address in person["addresses"]:
            letters = _letters(address)
            if len(letters) >= 6 and letters in my_letters and letters not in SHARED_NAMES:
                best = max(best, (4, "Same name before the @"))
            if mine:
                best = max(best, _same_person(mine, theirs, letters))
        if theirs:
            best = max([best, *(_same_person(theirs, mine, letters) for letters in my_letters)])
        slip = next(((a, b) for a in person["addresses"] for b in me["addresses"] if _one_letter_off(a, b)), None)
        if slip:
            best = (max(best[0], 2), f"One letter away from {slip[1]}, so it may be a typing mistake that reached a stranger")
        if best[0]:
            found.append((best, person))
    found.sort(key=lambda entry: (-entry[0][0], entry[1]["value"]))
    return [{**_with_count(conn, person), "likely": rank >= 3 and not reason.startswith("One letter"), "typo": reason.startswith("One letter"), "reason": reason} for (rank, reason), person in found[:limit]]
