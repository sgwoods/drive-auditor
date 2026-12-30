"""The Priority To Do list: sharing problems worth fixing, worst first, each with a recommended fix for many items at once.

This only looks at the local copy of Drive and suggests. Every fix opens the usual preview, so nothing here can change Drive.

To add a problem, add a Kind to KINDS and the code that finds it to `find`. A new fix also needs an entry in FIXES and its button in
frontend/src/pages/Todo.tsx.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from . import collections, copies, held, lookup, queries, search, sync

FRESH_DAYS = 7
EDITS = "p.role IN ('writer', 'fileOrganizer', 'organizer')"


@dataclass(frozen=True)
class Fix:
    title: str
    text: str
    approved: bool = False  # Ready to use from the start. The owner approves the others once, and can take that back.


@dataclass(frozen=True)
class Kind:
    title: str
    why: str
    fix: str
    level: str  # `urgent`, `soon` or `later`.
    patterns: tuple[str, ...]
    choose: bool = False  # No button for everything at once, because some of these are probably fine as they are.


@dataclass(frozen=True)
class Case:
    """One kind of thing that other people own. What to do with each is the owner of this account's choice, so nothing covers a whole group."""
    title: str
    why: str
    level: str


FIXES = {
    "close": Fix("Close the links", "Turns off link sharing where it starts, which covers everything inside a folder. People added by name keep their"
                 " access. Anyone who only has the link loses theirs, so add those people by name in Drive first. Anything marked as public on"
                 " purpose is left alone.", approved=True),
    "view": Fix("Lower editing to viewing", "They can still open these, but no longer change or delete them. You can let them edit again in Drive."),
    "remove": Fix("Remove the address", "Takes away this address's access to everything you own. If you meant someone else,"
                  " add the right address in Drive."),
    "untrusted": Fix("Remove them from what you own", "Takes away their access to everything you own that's listed here. An open link, a group or a whole"
                     " domain could still let them in, and the preview says where. Files they own stay theirs."),
    "retire": Fix("Remove old addresses from what you own", "Takes away their access to everything you own. Files they own stay theirs, so copy any you need first."),
}
KINDS = {
    "untrusted": Kind("People you don't trust can open these", "You marked them as untrusted, and they still have access to things you own.", "untrusted", "urgent", ("P22",)),
    "edit": Kind("Anyone with the link can edit these", "Someone you've never met could change or delete what's inside.", "close", "urgent", ("P4", "P6")),
    "private": Kind("Private papers are open to anyone with the link", "Their names or folders suggest money, health, legal or identity papers. A link that was"
                    " forwarded, or left in an old email, still opens them.", "close", "urgent", ("P4", "P6", "P8")),
    "findable": Kind("Anyone can find these by searching", "They can turn up in a search, even for people who never had the link.", "close", "urgent", ("P4",)),
    "lookalike": Kind("These addresses are one letter off someone you trust", "They may be typing mistakes that let a stranger in.", "remove", "urgent", ("P18",)),
    "editors": Kind("People you haven't marked as trusted can edit private papers", "They can change or delete them, and may be able to share them with others."
                    " If you do trust someone here, set that on People and they leave this list.", "view", "soon", ("P2",)),
    "old": Kind("Addresses no longer in use can still open your files", "Nobody is watching these accounts, so nobody would notice if someone got into one.",
                "retire", "soon", ("P9", "P14")),
    "open": Kind("Other open links to go through", "Some of these are probably meant to be public. Mark those as public on purpose, and close the rest.",
                 "close", "later", ("P3", "P6"), choose=True),
}
ALONE = "alone"  # In todo_aside: something of someone else's to leave alone for good, whatever changes.
CASES = {
    "untrusted": Case("Owned by someone you don't trust", "They can change or remove these whenever they like, so be careful opening anything you didn't expect."
                      " Copy what you need, or take yourself off.", "urgent"),
    "personal": Case("Other people's things that may hold something personal of yours", "Their names or folders suggest money, health, legal or identity papers,"
                     " or you put them in a collection with a rule. They open by link, or people you haven't marked as trusted can edit them.", "urgent"),
    "family": Case("Family may have shared these by accident", "Someone in your family owns these, and anyone with the link can open them. Only they"
                   " know whether that was meant, so asking them is usually best.", "soon"),
    "direct": Case("Shared by someone outside your family with only you", "You're the only person Google shows on these, besides the owner. Copy what you want"
                   " to keep, and take yourself off what you no longer need.", "later"),
    "other": Case("Other people's things that strangers can edit or find", "None of your three reasons fits, so Drive Auditor won't change their sharing."
                  " Leaving them alone is usually fine.", "later"),
}
RULES = {
    "links": ('Nothing in "{}" should open by link', "You asked to be told when anything in this collection is open to anyone with the link.", "close"),
    "editors": ('Only people you trust should edit "{}"', "You asked to be told when someone you haven't marked as trusted can edit anything in this collection.", "view"),
}


def record(conn: sqlite3.Connection, now: str) -> None:
    """After a sync, note when each share was first seen. What is there the first time counts as old."""
    first = conn.execute("SELECT 1 FROM access_seen LIMIT 1").fetchone() is None
    # A file whose sharing couldn't be read this time keeps its notes, or it would look new next time.
    conn.execute("DELETE FROM access_seen WHERE NOT EXISTS (SELECT 1 FROM permissions p WHERE p.file_id = access_seen.file_id"
                 " AND p.permission_id = access_seen.permission_id AND p.deleted = 0)"
                 " AND file_id NOT IN (SELECT id FROM files WHERE permissions_known = 0)")
    now_edits = f"(SELECT {EDITS} FROM permissions p WHERE p.file_id = access_seen.file_id AND p.permission_id = access_seen.permission_id)"
    conn.execute(f"UPDATE access_seen SET edits = 1, found_at = ? WHERE edits = 0 AND {now_edits} = 1", (now,))
    conn.execute(f"UPDATE access_seen SET edits = 0 WHERE edits = 1 AND {now_edits} = 0")
    conn.execute(f"INSERT OR IGNORE INTO access_seen (file_id, permission_id, edits, found_at) SELECT p.file_id, p.permission_id, {EDITS}, ?"
                 " FROM permissions p WHERE p.role != 'owner' AND p.deleted = 0", (None if first else now,))


def _places(conn: sqlite3.Connection, where: str, values: tuple[Any, ...] = ()) -> dict[str, dict[str, Any]]:
    """Where the matching access starts, with every item it covers."""
    kept = {row[0] for row in conn.execute(search.KEPT)}
    found: dict[str, dict[str, Any]] = {}
    stuck = held.places(conn)
    for row in conn.execute(
            f"SELECT p.file_id, p.permission_id, p.type, p.email_address AS email, COALESCE(p.source_file_id, p.file_id) AS place, {EDITS} AS edits,"
            " p.allow_file_discovery AS findable, p.inherited AND s.drive_id IS NOT NULL AS fixed, instr(f.risk_reasons, '\"sensitive_name\"') > 0 AS private,"
            " f.is_folder AS folder, a.found_at, s.name, s.full_path AS path, s.mime_type, s.is_folder, s.owned_by_me, s.owner_email, s.can_share"
            " FROM permissions p JOIN files f ON f.id = p.file_id JOIN files s ON s.id = COALESCE(p.source_file_id, p.file_id)"
            " LEFT JOIN access_seen a ON a.file_id = p.file_id AND a.permission_id = p.permission_id"
            f" WHERE p.deleted = 0 AND p.role != 'owner' AND {where} ORDER BY p.file_id", values):
        link = row["type"] == "anyone"
        # Kept apart, because the rest of what is shared at the same place can still be changed.
        above = bool(row["owned_by_me"]) and (row["place"], row["permission_id"]) in stuck
        place = found.setdefault(row["place"] + " held" * above, {
            "id": row["place"], "name": row["name"], "path": row["path"], "mime_type": row["mime_type"], "is_folder": bool(row["is_folder"]),
            "mine": bool(row["owned_by_me"]), "owner": row["owner_email"], "can": bool(row["can_share"]) and not above, "covers": {}, "private": set(),
            "emails": set(), "edits": False, "findable": False})
        if link and row["file_id"] in kept:
            # A link that something public on purpose depends on can't be closed here.
            place["can"] = place["can"] and row["place"] in kept
            continue
        place["can"] = place["can"] and not row["fixed"]
        place["covers"][row["file_id"]] = max(place["covers"].get(row["file_id"], ""), row["found_at"] or "")
        place["edits"] |= bool(row["edits"])
        place["findable"] |= bool(row["findable"])
        if row["private"]:
            place["private"].add(row["file_id"])
        if row["email"]:
            place["emails"].add(row["email"])
    return {key: place for key, place in found.items() if place["covers"]}


def _addresses(conn: sqlite3.Connection, emails: list[str]) -> list[dict[str, Any]]:
    """Addresses as entries, with what they can open that this account owns."""
    found = []
    stuck = held.places(conn) if emails else set()
    for email in emails:
        rows = conn.execute(
            "SELECT p.file_id, p.permission_id, COALESCE(p.source_file_id, p.file_id) AS place, a.found_at FROM permissions p JOIN files s ON s.id = COALESCE(p.source_file_id, p.file_id)"
            " LEFT JOIN access_seen a ON a.file_id = p.file_id AND a.permission_id = p.permission_id"
            " WHERE p.email_address = ? AND p.deleted = 0 AND p.role != 'owner' AND s.can_share = 1"
            " AND s.owned_by_me = 1", (email,)).fetchall()
        covers: dict[str, str] = {}
        for row in rows:
            if (row["place"], row["permission_id"]) not in stuck:
                covers[row["file_id"]] = max(covers.get(row["file_id"], ""), row["found_at"] or "")
        if covers:
            found.append({"id": email, "name": email, "path": None, "mime_type": None, "is_folder": False, "mine": True, "owner": None, "can": True,
                          "covers": covers, "private": set(), "emails": {email}, "edits": False, "findable": False})
    return found


def _collection(conn: sqlite3.Connection, collection_id: int) -> tuple[str, set[str]] | None:
    row = collections.get(conn, collection_id)
    if row is None:
        return None
    try:
        with collections.LOCK:
            ids, values = collections.members(conn, row)
            return row["name"], {found[0] for found in conn.execute(ids, values)}
    except search.SearchError:  # Such as a group that has since been deleted. Collections shows what's wrong.
        return None


def _recent(now: str | None) -> str:
    return (datetime.fromisoformat((now or sync._now()).replace("Z", "+00:00")) - timedelta(days=FRESH_DAYS)).strftime("%Y-%m-%dT%H:%M:%S")


def find(conn: sqlite3.Connection, now: str | None = None, text: str = "") -> list[dict[str, Any]]:
    """Every problem with something to show, worst first."""
    return [{key: value for key, value in entry.items() if key != "items"} for entry in every(conn, now, text) if entry["places"] or entry["aside"]]


def every(conn: sqlite3.Connection, now: str | None = None, text: str = "") -> list[dict[str, Any]]:
    """Every kind of problem with what this account owns, empty ones included. An open link is listed once, under the worst thing about it.

    `text` hides nothing here. It marks each place where the place itself, or anything it covers, is found by it. `items` is what the
    score counts: each item, once for every address the entry is about.
    """
    matched, typed = queries.matching(conn, text), search.fold(text).strip()
    recent = _recent(now)
    aside = {(row["kind"], row["item"]): row["at"] for row in conn.execute("SELECT * FROM todo_aside")}
    approved = {row["fix"]: bool(row["approved"]) for row in conn.execute("SELECT * FROM todo_fixes")}
    links = _places(conn, "p.type = 'anyone'")
    editors = _places(conn, f"p.type IN ('user', 'group') AND p.email_address IS NOT NULL AND {EDITS} AND {search.EXTERNAL_PERMISSION}"
                      f" AND {search.TRUST_LEVEL} != 'untrusted'")
    result = []

    def entry(key: str, kind: Kind, places: list[dict[str, Any]], rule: int | None = None, **extra: Any) -> None:
        shown, set_aside, stuck, items = [], [], 0, set()
        for place in places:
            if not place["mine"]:
                continue  # Listed by `shared` instead.
            if not place["can"]:
                stuck += 1
                continue
            at = aside.get((key, place["id"]))
            newest = max(place["covers"].values())
            row = {**place, "files": len(place["covers"]), "private": len(place["private"]), "emails": sorted(place["emails"]),
                   "fresh": sum(found[:19] >= recent for found in place["covers"].values() if found),
                   "match": matched is None or place["id"] in matched or not matched.isdisjoint(place["covers"]) or any(typed in email for email in place["emails"]),
                   "inside": matched is not None and place["mime_type"] is not None and place["id"] not in matched and not matched.isdisjoint(place["covers"])}
            del row["covers"], row["can"]
            # Something new since it was set aside brings it back.
            if at is not None and newest <= at:
                set_aside.append(row)
            else:
                shown.append(row)
                items |= {(file_id, place["id"] if place["mime_type"] is None else kind.title if key.startswith("domain-") else "") for file_id in place["covers"]}
        for rows in (shown, set_aside):
            rows.sort(key=lambda row: (not row["fresh"], -row["private"], -row["files"], search.fold(row["path"] or row["name"]), row["id"]))
        fix = FIXES[kind.fix]
        result.append({"key": key, "title": kind.title, "why": kind.why, "level": kind.level, "patterns": kind.patterns, "choose": kind.choose, "rule": rule,
                       "fix": {"id": kind.fix, "title": fix.title, "text": fix.text, "approved": rule is not None or approved.get(kind.fix, fix.approved)},
                       "total": len(shown), "files": sum(row["files"] for row in shown), "fresh": sum(row["fresh"] for row in shown), "stuck": stuck,
                       "places": shown, "aside": set_aside, "items": items, **extra})

    for rule in conn.execute("SELECT * FROM todo_rules ORDER BY id").fetchall():
        found = _collection(conn, rule["collection_id"])
        if found is None:
            continue
        name, ids = found
        title, why, fix = RULES[rule["rule"]]
        source = links if rule["rule"] == "links" else editors
        places = []
        for place in source.values():
            inside = {file_id: at for file_id, at in place["covers"].items() if file_id in ids}
            if inside:
                places.append({**place, "covers": inside, "private": place["private"] & ids, "others": len(place["covers"]) - len(inside)})
        entry(f"rule-{rule['id']}", Kind(title.format(name), why, fix, "urgent", ()), places, rule["id"])
        for place in places if rule["rule"] == "links" else ():
            # Only listed twice when the link also covers something outside the collection that is worse.
            if place["can"] and not place["others"]:
                links.pop(place["id"], None)

    sorted_links: dict[str, list[dict[str, Any]]] = {"edit": [], "private": [], "findable": [], "open": []}
    for place in links.values():
        worst = "edit" if place["edits"] else "private" if place["private"] else "findable" if place["findable"] else "open"
        sorted_links[worst].append(place)
    # Everyone at a domain is one share, so it is removed by itself, without touching the people there who are named.
    for permission_id, domain in conn.execute("SELECT DISTINCT p.permission_id, p.domain FROM permissions p WHERE p.type = 'domain'"
                                              f" AND {search.UNTRUSTED_PERMISSION} ORDER BY 2").fetchall():
        about = Kind(f"Everyone at {domain} can open these", "You marked this domain as untrusted, and these are shared with all of it.", "untrusted", "urgent", ("P22",))
        entry(f"domain-{permission_id}", about, list(_places(conn, "p.permission_id = ?", (permission_id,)).values()), permission_id=permission_id)
    unwanted = [row[0] for row in conn.execute("SELECT DISTINCT p.email_address FROM permissions p WHERE p.email_address IS NOT NULL"
                                               f" AND {search.UNTRUSTED_PERMISSION} ORDER BY 1")]
    lookalikes = lookup.near_misses(conn)
    old = [row[0] for row in conn.execute("SELECT email FROM old_accounts WHERE email NOT IN (SELECT value FROM trusted_identities WHERE label = 'self') ORDER BY 1")
           if row[0] not in unwanted]
    old_places = _addresses(conn, old)
    # An address that is no longer used belongs in that group only, where the fix is to remove it.
    unmarked = _places(conn, f"p.type IN ('user', 'group') AND p.email_address IS NOT NULL AND {EDITS} AND {search.EXTERNAL_PERMISSION}"
                       f" AND {search.TRUST_LEVEL} != 'untrusted' AND p.email_address NOT IN (SELECT value FROM json_each(?))", (json.dumps(old),))
    found_places = {**sorted_links, "untrusted": [{**place, "ways": lookup.other_ways(conn, [place["id"]])} for place in _addresses(conn, unwanted)], "lookalike": [{**place, "near": lookalikes[place["id"]]["email"]} for place in _addresses(conn, [email for email in lookalikes if email not in unwanted])],
                    "editors": [place for place in unmarked.values() if place["private"]], "old": old_places}
    for key, kind in KINDS.items():
        extra = {"to_copy": len(copies.choose(conn, [place["id"] for place in old_places], None, None)[0])} if key == "old" and old_places else {}
        entry(key, kind, found_places[key], **extra)
    order = ["urgent", "soon", "later"]
    # Stable, so entries of one level keep the order above. An entry with everything set aside goes last.
    return sorted(result, key=lambda item: (not item["total"], order.index(item["level"])))


def _from_untrusted(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    """What untrusted people own and share with this account, by the topmost item. Google often hides the sharing, so this goes by owner."""
    rows = {row["id"]: row for row in conn.execute(
        "SELECT f.id, f.name, f.full_path AS path, f.mime_type, f.is_folder, f.owner_email, instr(f.risk_reasons, '\"sensitive_name\"') > 0 AS private"
        f" FROM files f WHERE f.trashed = 0 AND f.drive_id IS NULL AND {search.UNTRUSTED_OWNER}")}
    parent = {row[0]: row[1] for row in conn.execute("SELECT file_id, parent_id FROM file_parents") if row[0] in rows and row[1] in rows}
    found: dict[str, dict[str, Any]] = {}
    for file_id, row in rows.items():
        top, seen = file_id, {file_id}
        while top in parent and parent[top] not in seen:
            top = parent[top]
            seen.add(top)
        about = rows[top]
        place = found.setdefault(top, {"id": top, "name": about["name"], "path": about["path"], "mime_type": about["mime_type"], "is_folder": bool(about["is_folder"]),
                                       "mine": False, "owner": about["owner_email"], "can": False, "covers": {}, "private": set(), "emails": set(),
                                       "edits": False, "findable": False})
        place["covers"][file_id] = ""
        if row["private"]:
            place["private"].add(file_id)
    return found


_MEMBERS = "SELECT m.value FROM group_members m JOIN people_groups g ON g.id = m.group_id WHERE g.family = 1 AND m.match_type"
# Whether the owner of `f` is in a group that counts as family.
FAMILY = (f"(COALESCE(f.owner_email, '') IN ({_MEMBERS} = 'email') OR substr(f.owner_email, instr(f.owner_email, '@') + 1) IN ({_MEMBERS} = 'domain'))")


def shared(conn: sqlite3.Connection, now: str | None = None, text: str = "", case: str | None = None) -> list[dict[str, Any]]:
    """What other people own and this account can open, that may need something done. Each thing is listed once, under the first case that fits.

    With `case`, only that case is returned, with everything that fits it.
    """
    matched, recent = queries.matching(conn, text), _recent(now)
    alone = {row[0] for row in conn.execute("SELECT item FROM todo_aside WHERE kind = ?", (ALONE,))}
    ruled: set[str] = set()
    for rule in conn.execute("SELECT DISTINCT collection_id FROM todo_rules").fetchall():
        ruled |= (_collection(conn, rule[0]) or ("", set()))[1]
    links = {key: place for key, place in _places(conn, "p.type = 'anyone'").items() if not place["mine"]}
    editors = {key: place for key, place in _places(conn, f"p.type IN ('user', 'group') AND p.email_address IS NOT NULL AND {EDITS}"
               f" AND {search.EXTERNAL_PERMISSION}").items() if not place["mine"] and (place["private"] or ruled & set(place["covers"]))}
    # Where this account's own access starts, and nobody else is shown. Google hides the list from people who can't share.
    me = "(p.permission_id = (SELECT my_permission_id FROM sync_state) OR p.email_address = (SELECT account_email FROM sync_state))"
    named = _places(conn, me)
    only_me = {row[0] for row in conn.execute(
        f"SELECT p.file_id FROM permissions p JOIN files f ON f.id = p.file_id WHERE {me} AND p.role != 'owner' AND p.deleted = 0 AND f.owned_by_me = 0"
        " AND f.permissions_known = 1 AND f.trashed = 0 AND f.drive_id IS NULL AND COALESCE(p.source_file_id, p.file_id) = p.file_id"
        " AND NOT EXISTS (SELECT 1 FROM permissions o WHERE o.file_id = p.file_id AND o.role != 'owner' AND o.permission_id != p.permission_id)")}
    unwanted = _from_untrusted(conn)
    candidates = {**unwanted, **{key: named[key] for key in only_me if key in named}, **editors, **links}
    if not candidates:
        return []
    chosen = json.dumps(list(candidates))
    about = {row["id"]: row for row in conn.execute(
        f"SELECT f.id, f.owner_display_name, f.web_view_link, f.drive_id, f.is_folder, {copies.HAS_COPY} AS has_copy, {FAMILY} AS family,"
        " (SELECT t.level FROM trusted_identities t WHERE t.match_type = 'email' AND t.value = f.owner_email) AS level"
        " FROM files f WHERE f.id IN (SELECT value FROM json_each(?))", (chosen,))}
    standing = {row["id"]: copies.why_named_on(row) for row in copies.named_on(conn, list(candidates))}
    found: dict[str, tuple[list[dict[str, Any]], list[dict[str, Any]]]] = {key: ([], []) for key in CASES}
    for key, place in candidates.items():
        info, link, covers = about[key], links.get(key), set(place["covers"])
        fits = {"untrusted": key in unwanted, "personal": bool((link or key in editors) and (place["private"] or ruled & covers)),
                "family": bool(info["family"] and link), "direct": key in only_me and not info["family"],
                "other": bool(link and (link["edits"] or link["findable"]))}
        first = next((name for name in CASES if fits[name] and (case is None or name == case)), None)
        if first is None or first == "other" and any(fits[name] for name in ("untrusted", "personal", "family", "direct")):
            continue
        row = {**place, "files": len(covers), "private": len(place["private"]), "emails": sorted(place["emails"]) if key in editors else [],
               "fresh": sum(at[:19] >= recent for at in place["covers"].values() if at), "link": link is not None, "edits": bool(link and link["edits"]), "findable": bool(link and link["findable"]), "can_close": bool(link and link["can"]),
               "match": matched is None or key in matched or not matched.isdisjoint(covers),
               "inside": matched is not None and key not in matched and not matched.isdisjoint(covers),
               "owner_name": info["owner_display_name"], "url": info["web_view_link"], "has_copy": bool(info["has_copy"]),
               "stay": standing.get(key), "household": bool(info["family"] and info["level"] == "trusted")}
        for hidden in ("covers", "can"):
            del row[hidden]
        found[first][key in alone].append(row)
    result = []
    for key, (shown, left) in found.items():
        for rows in (shown, left):
            rows.sort(key=lambda row: (not row["fresh"], search.fold(row["owner"] or ""), search.fold(row["path"] or row["name"]), row["id"]))
        if shown or left:
            result.append({"key": key, "title": CASES[key].title, "why": CASES[key].why, "level": CASES[key].level, "total": len(shown),
                           "files": sum(row["files"] for row in shown), "fresh": sum(row["fresh"] for row in shown), "places": shown, "aside": left})
    return sorted(result, key=lambda item: not item["total"])


def rules(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return [{"id": row["id"], "title": RULES[row["rule"]][0].format(row["name"])} for row in conn.execute(
        "SELECT r.id, r.rule, c.name FROM todo_rules r JOIN collections c ON c.id = r.collection_id ORDER BY r.id")]
