"""Plans: ready-made steps for one kind of situation, applied to a person, one address, a group or a domain.

A plan only remembers where the owner got to. Each step that changes Drive opens the usual preview, so nothing here can change it.
Steps with a count settle themselves once nothing is left to do, and open again if a later sync finds more.

To add a plan, add a Template. A new kind of step also needs an entry in STEPS and its button in frontend/src/pages/Plans.tsx.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from typing import Any

from . import copies, names

STEPS = {  # Which steps settle themselves. The owner ticks the others.
    "trust": True, "group": False, "links": False, "see": False, "copy": True, "check": False, "remove": True, "retire": True, "close": False}


class PlanError(Exception):
    """This plan can't be made or shown. The message is for the owner."""


@dataclass(frozen=True)
class Step:
    key: str
    title: str
    text: str
    patterns: tuple[str, ...] = ()


@dataclass(frozen=True)
class Template:
    title: str
    text: str
    steps: tuple[Step, ...]
    reach: bool = False  # Copy everything they can open that someone else owns, not only what they own.
    everywhere: bool = False  # Remove them wherever Google allows, not only from what this account owns.


_CHECK = Step("check", "Check the copies", "Open a few on My copies and make sure they're complete before you go further.", ("P12",))
_RETIRE = Step("retire", "Mark as no longer used", "Puts a label beside the address everywhere, and keeps it on Old accounts so you can find what it"
               " still reaches. This is a note on this Mac.", ("P9",))
TEMPLATES = {
    "old-account": Template(
        "Old work or school account", "An address that is out of use, or soon will be. Save what matters before the organization deletes it.",
        (Step("see", "See what's there", "Look through what these addresses own and can open, so you know what matters."),
         Step("copy", "Copy what you don't own", "Saves your own copy of every file they own or can open that belongs to someone else. If you only want"
              " some, tick those in the list from step 1 instead, then skip this step.", ("P11", "P14")),
         _CHECK,
         Step("remove", "Remove their access to what you own", "An organization controls its own accounts, so an address nobody uses shouldn't still"
              " open your files.", ("P9",)),
         _RETIRE), reach=True),
    "died": Template(
        "Someone who has died", "Keep what they made, then make sure nobody can use their account to reach your files. There's no rush, and you can stop"
        " at any step.",
        (Step("see", "See what's there", "Look through what they own and what they can open."),
         Step("copy", "Copy what they own", "Google may delete an account after two years without use, and its files go with it.", ("P11", "P14")),
         _CHECK,
         Step("remove", "Remove their access", "Covers every file where Google lets you change the sharing, in case someone gets into the account.", ("P14",)),
         _RETIRE,
         Step("close", "Decide about the account", "Closing it can't be undone, so save everything first, including anything outside Drive.", ("P14",))),
        everywhere=True),
    "former": Template(
        "Someone you no longer work with", "They still use their address, but no longer need your files.",
        (Step("see", "See what's shared", "Look for anything they should keep. Tick what they don't need in that list if you'd rather go one by one."),
         Step("copy", "Copy what they own", "They can delete their files or stop sharing them at any time.", ("P11", "P13")),
         _CHECK,
         Step("remove", "Remove their access to what you own", "Past access on the People page still shows what they could open.", ("P13",)))),
    "family": Template(
        "Immediate family", "People you share with every day. This changes nothing in Drive.",
        (Step("trust", "Set how much you trust them", "Trust lowers the risk score, so strangers stand out.", ("P2",)),
         Step("group", "Put them in a group", "You can then filter files and people by the group."),
         Step("links", "Look for open links on what you share", "A file shared with family by name may also be open to anyone with its link.", ("P8", "P16")))),
}


def addresses(conn: sqlite3.Connection, kind: str, value: str) -> list[str]:
    """Everyone a plan covers. A person's addresses follow what is linked to them today."""
    if kind == "address":
        return [value]
    if kind == "person":
        return [value, *(row[0] for row in conn.execute("SELECT b.email FROM linked_addresses a JOIN linked_addresses b ON b.main = a.main"
                                                        " WHERE a.email = ? AND b.email != a.email ORDER BY b.email", (value,)))]
    if kind == "group":
        return [row[0] for row in conn.execute("SELECT value FROM group_members WHERE group_id = ? AND match_type = 'email' ORDER BY value", (value,))]
    return [row[0] for row in conn.execute(
        "SELECT email_address FROM permissions WHERE domain = :domain AND type = 'user' AND deleted = 0 AND email_address IS NOT NULL"
        " UNION SELECT owner_email FROM files WHERE owned_by_me = 0 AND substr(owner_email, instr(owner_email, '@') + 1) = :domain ORDER BY 1",
        {"domain": value})]


def check(conn: sqlite3.Connection, kind: str, value: str) -> None:
    """Refuse a plan that would cover the owner, nobody, or more people than one preview can hold."""
    everyone = addresses(conn, kind, value)
    if conn.execute("SELECT 1 FROM trusted_identities WHERE label = 'self' AND value IN (SELECT value FROM json_each(?))", (_json(everyone),)).fetchone():
        raise PlanError("This includes your own address, so a plan could take away your own access. Choose the others one at a time.")
    if not everyone:
        raise PlanError("There is nobody here to start a plan for.")
    if kind != "domain" and len(everyone) > 200:
        raise PlanError("A plan can cover up to 200 addresses. Use a smaller group.")


def _json(values: list[str]) -> str:
    return json.dumps(values)


def _access(conn: sqlite3.Connection, kind: str, value: str, everyone: list[str], everywhere: bool) -> tuple[int, int]:
    """How many files they can open where the sharing can be changed, and how many where Google won't allow it."""
    match, given = ("+p.domain = ?", value) if kind == "domain" else ("p.email_address IN (SELECT value FROM json_each(?))", _json(everyone))
    row = conn.execute("SELECT COUNT(DISTINCT CASE WHEN s.can_share THEN p.file_id END), COUNT(DISTINCT CASE WHEN NOT s.can_share THEN p.file_id END)"
                       " FROM permissions p JOIN files s ON s.id = COALESCE(p.source_file_id, p.file_id)"
                       f" WHERE p.role != 'owner' AND p.deleted = 0 AND {match} {'' if everywhere else 'AND s.owned_by_me = 1'}", (given,)).fetchone()
    return row[0], row[1]


def describe(conn: sqlite3.Connection, plan: sqlite3.Row) -> dict[str, Any]:
    """A plan with its steps, how far each one is, and what the page needs to start it."""
    template, kind, value = TEMPLATES[plan["template"]], plan["kind"], plan["value"]
    everyone = addresses(conn, kind, value)
    name = value
    if kind in ("person", "address"):
        name = names.best(conn, {value: everyone}).get(value) or value
    elif kind == "group":
        found = conn.execute("SELECT name FROM people_groups WHERE id = ?", (value,)).fetchone()
        name = found["name"] if found else None
    keys = {step.key for step in template.steps}
    listed = _json(everyone)
    facts: dict[str, Any] = {}
    if "copy" in keys:
        if kind == "domain" or template.reach:
            left, copied = copies.choose_reached(conn, [] if kind == "domain" else everyone, value if kind == "domain" else None)
        else:
            left, copied = copies.choose(conn, everyone, None, None)
        facts |= {"to_copy": len(left), "copied": copied}
    if "remove" in keys:
        facts["open"], facts["stuck"] = _access(conn, kind, value, everyone, template.everywhere)
    if "retire" in keys:
        facts["not_marked"] = conn.execute("SELECT COUNT(*) FROM json_each(?) WHERE value NOT IN (SELECT email FROM old_accounts)", (listed,)).fetchone()[0]
    if "trust" in keys:
        facts["not_trusted"] = (conn.execute("SELECT COUNT(*) FROM json_each(?) WHERE value NOT IN (SELECT value FROM trusted_identities WHERE level IN"
                                             " ('trusted', 'mostly'))", (_json([value]) if kind == "domain" else listed,)).fetchone()[0])
    settled = {"copy": not facts.get("to_copy"), "remove": not facts.get("open"), "retire": not facts.get("not_marked"), "trust": not facts.get("not_trusted")}
    marks = {row["step"]: row["state"] for row in conn.execute("SELECT step, state FROM plan_steps WHERE plan_id = ?", (plan["id"],))}
    steps = []
    for step in template.steps:
        state = "done" if STEPS[step.key] and settled[step.key] else marks.get(step.key, "open")
        steps.append({"key": step.key, "title": step.title, "text": step.text, "patterns": step.patterns, "state": state, "settles": STEPS[step.key]})
    return {"id": plan["id"], "template": plan["template"], "title": template.title, "kind": kind, "value": value, "name": name,
            "addresses": everyone[:200], "address_count": len(everyone), "reach": template.reach or kind == "domain", "everywhere": template.everywhere,
            "facts": facts, "steps": steps, "finished": all(step["state"] != "open" for step in steps),
            "whole_domains": [row[0] for row in conn.execute("SELECT value FROM group_members WHERE group_id = ? AND match_type = 'domain'", (value,))]
            if kind == "group" else []}
