"""People, the trusted list and the fix list. Changes here are local notes only."""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from .. import config, lookup, own, queries, sync
from ..auth import now_utc
from ..deps import Reader, Slug, writer
from .files import Limit, Offset

router = APIRouter(prefix="/api")
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
DOMAIN = re.compile(r"[^@\s]+\.[^@\s]+")
# Anyone can have an address here, so trusting the whole domain would hide strangers.
OPEN_DOMAINS = {"gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "msn.com", "yahoo.com",
                "yahoo.ca", "icloud.com", "me.com", "mac.com", "aol.com", "proton.me", "protonmail.com",
                "rogers.com", "bell.net", "sympatico.ca"}


SAME_ACCOUNT = ("(t.value = (SELECT account_email FROM sync_state) OR EXISTS (SELECT 1 FROM permissions p, sync_state s"
                " WHERE p.email_address = t.value AND p.permission_id = s.my_permission_id))")


class Mine(BaseModel):
    email: str = Field(max_length=320)


class Trust(BaseModel):
    match_type: Literal["email", "domain"]
    value: str = Field(max_length=320)
    level: Literal["trusted", "mostly", "uncertain", "untrusted"]


class Group(BaseModel):
    name: str = Field(min_length=1, max_length=40)


class Member(BaseModel):
    match_type: Literal["email", "domain"]
    value: str = Field(max_length=320)


class Link(BaseModel):
    email: str = Field(max_length=320)
    other: str = Field(max_length=320)


Emails = Annotated[list[Annotated[str, Field(max_length=320)]], Field(min_length=2, max_length=50)]


class Combine(BaseModel):
    """Several people who turn out to be one. The level and groups are always stated, so nothing is guessed."""
    emails: Emails
    name: str = Field(default="", max_length=80)
    level: Literal["trusted", "mostly", "uncertain", "untrusted"] | None
    groups: list[int] = Field(max_length=100)


class Many(BaseModel):
    match_type: Literal["email", "domain"]
    values: list[Annotated[str, Field(max_length=320)]] = Field(min_length=1, max_length=200)
    level: Literal["trusted", "mostly", "uncertain", "untrusted", "none"] | None = None
    group: int | None = None


class Name(BaseModel):
    email: str = Field(max_length=320)
    name: str = Field(max_length=80)


class FixItem(BaseModel):
    kind: Literal["file", "email", "domain"]
    value: str = Field(max_length=320)


class FixItems(BaseModel):
    items: list[FixItem] = Field(min_length=1, max_length=200)
    note: str = Field(default="", max_length=500)


class Note(BaseModel):
    note: str = Field(max_length=500)


@router.get("/people")
def people(conn: Reader, group_by: Literal["email", "domain"] = "email", untrusted_only: bool = False,
           search: Annotated[str, Query(max_length=200)] = "",
           group: Annotated[str | None, Query(max_length=40)] = None, level: Literal["untrusted"] | None = None, limit: Limit = 50,
           offset: Offset = 0) -> dict[str, Any]:
    return queries.people(conn, group_by=group_by, untrusted_only=untrusted_only, level=level, text=search, group=group,
                          limit=limit, offset=offset)


@router.get("/people/suggest")
def suggest(conn: Reader, q: Annotated[str, Query(max_length=100)]) -> list[dict[str, Any]]:
    return lookup.people(conn, q)


@router.get("/people/alike")
def alike(conn: Reader, email: Annotated[str, Query(max_length=320)]) -> list[dict[str, Any]]:
    return lookup.alike(conn, email)


@router.get("/people/near-misses")
def near_misses(conn: Reader) -> list[dict[str, Any]]:
    """Addresses that nearly match the owner's or a trusted person's, which may be typing mistakes."""
    return lookup.check_these(conn)


@router.get("/people/not-same")
def not_same(conn: Reader, email: Annotated[str, Query(max_length=320)]) -> list[str]:
    """Addresses the owner said belong to someone else than this person."""
    email = email.strip().lower()
    mine = json.dumps([email, *_others(conn, "email", email)])
    return [row[0] for row in conn.execute("SELECT other FROM not_same WHERE email IN (SELECT value FROM json_each(:mine))"
                                           " UNION SELECT email FROM not_same WHERE other IN (SELECT value FROM json_each(:mine))", {"mine": mine})]


@router.post("/people/not-same", status_code=204)
def set_not_same(body: Link, slug: Slug) -> None:
    """Stop suggesting one address for this person."""
    email, other = _identity("email", body.email), _identity("email", body.other)
    with writer(slug) as conn:
        if other in (email, *_others(conn, "email", email)):
            raise HTTPException(409, "This address is linked to them. Unlink it first.")
        for address in (other, *_others(conn, "email", other)):
            conn.execute("INSERT OR IGNORE INTO not_same (email, other) VALUES (?, ?)", (email, address))


@router.delete("/people/not-same", status_code=204)
def undo_not_same(email: Annotated[str, Query(max_length=320)], other: Annotated[str, Query(max_length=320)], slug: Slug) -> None:
    email, other = email.strip().lower(), other.strip().lower()
    with writer(slug) as conn:
        everyone = [email, *_others(conn, "email", email)]
        theirs = [other, *_others(conn, "email", other)]
        conn.execute("DELETE FROM not_same WHERE (email IN (SELECT value FROM json_each(:a)) AND other IN (SELECT value FROM json_each(:b)))"
                     " OR (email IN (SELECT value FROM json_each(:b)) AND other IN (SELECT value FROM json_each(:a)))",
                     {"a": json.dumps(everyone), "b": json.dumps(theirs)})


@router.get("/people/mine")
def my_addresses(conn: Reader) -> list[dict[str, Any]]:
    """The owner's own addresses. Those of the account itself are fixed."""
    return [{"email": row[0], "fixed": bool(row[1])} for row in conn.execute(
        f"SELECT t.value, {SAME_ACCOUNT} FROM trusted_identities t WHERE t.label = 'self' ORDER BY 2 DESC, 1")]


@router.post("/people/mine", status_code=204)
def add_mine(body: Mine, slug: Slug) -> None:
    """Count another address as the owner's own, so nothing here takes its access away."""
    email = _identity("email", body.email)
    settings = config.load_settings()
    with writer(slug) as conn:
        if conn.execute("SELECT 1 FROM old_accounts WHERE email = ?", (email,)).fetchone():
            raise HTTPException(409, "This address is marked as no longer used. Put it back in use first.")
        own.claim(conn, email)
        conn.execute("DELETE FROM group_members WHERE match_type = 'email' AND value = ?", (email,))
        sync.rescore(conn, settings)


@router.delete("/people/mine", status_code=204)
def remove_mine(email: Annotated[str, Query(max_length=320)], slug: Slug) -> None:
    settings = config.load_settings()
    with writer(slug) as conn:
        row = conn.execute(f"SELECT {SAME_ACCOUNT} FROM trusted_identities t WHERE t.label = 'self' AND t.value = ?", (email.strip().lower(),)).fetchone()
        if row is None:
            raise HTTPException(404, "This address isn't marked as yours.")
        if row[0]:
            raise HTTPException(409, "Google says this address belongs to the account you signed in with.")
        conn.execute("DELETE FROM trusted_identities WHERE value = ?", (email.strip().lower(),))
        sync.rescore(conn, settings)


@router.get("/people/past")
def past_people(conn: Reader, search: Annotated[str, Query(max_length=200)] = "", limit: Limit = 50, offset: Offset = 0) -> dict[str, Any]:
    return queries.past_people(conn, search, limit, offset)


@router.get("/people/past-access")
def past_access(conn: Reader, email: Annotated[str, Query(max_length=320)], limit: Limit = 50, offset: Offset = 0) -> dict[str, Any]:
    return queries.past_access(conn, email, limit, offset)


@router.put("/people/name", status_code=204)
def set_name(body: Name, slug: Slug) -> None:
    """Choose what to call someone here. An empty name goes back to Google's."""
    email = _identity("email", body.email)
    with writer(slug) as conn:
        _set_name(conn, [email, *_others(conn, "email", email)], body.name)


def _set_name(conn: sqlite3.Connection, addresses: list[str], name: str) -> None:
    name = " ".join(name.split())
    for address in addresses:
        conn.execute("DELETE FROM person_names WHERE email = ? AND chosen = 1", (address,))
        if name:
            conn.execute("INSERT INTO person_names (email, name, chosen) VALUES (?, ?, 1)", (address, name))


@router.get("/trusted")
def trusted(conn: Reader) -> list[dict[str, Any]]:
    return [dict(row) for row in conn.execute("SELECT * FROM trusted_identities ORDER BY label = 'self' DESC, value")]


def _identity(match_type: str, value: str) -> str:
    value = value.strip().lower()
    if not (EMAIL if match_type == "email" else DOMAIN).fullmatch(value):
        raise HTTPException(422, f"'{value}' is not a valid {match_type}.")
    if match_type == "domain" and value in OPEN_DOMAINS:
        raise HTTPException(422, f"Anyone can have a {value} address. Choose people there one at a time.")
    return value


@router.put("/trusted")
def set_trust(body: Trust, slug: Slug) -> dict[str, Any]:
    value = _identity(body.match_type, body.value)
    settings = config.load_settings()
    with writer(slug) as conn:
        found = conn.execute("SELECT * FROM trusted_identities WHERE value = ?", (value,)).fetchone()
        if found and found["label"] == "self":
            raise HTTPException(409, "Your own address always stays trusted.")
        row = conn.execute(
            "INSERT INTO trusted_identities (match_type, value, label, level, created_at)"
            " VALUES (?, ?, 'trusted_external', ?, ?) ON CONFLICT (value) DO UPDATE SET level = excluded.level RETURNING *",
            (body.match_type, value, body.level, now_utc())).fetchone()
        for other in _others(conn, body.match_type, value):
            _set_level(conn, other, body.level)
        sync.rescore(conn, settings)
        return dict(row)


def _others(conn: sqlite3.Connection, match_type: str, value: str) -> list[str]:
    """The other addresses of the same person. What you decide about one applies to all."""
    if match_type != "email":
        return []
    return [row[0] for row in conn.execute(
        "SELECT b.email FROM linked_addresses a JOIN linked_addresses b ON b.main = a.main"
        " WHERE a.email = ? AND b.email != a.email", (value,))]


def _set_level(conn: sqlite3.Connection, value: str, level: str, match_type: str = "email") -> None:
    conn.execute("INSERT INTO trusted_identities (match_type, value, label, level, created_at)"
                 " VALUES (?, ?, 'trusted_external', ?, ?)"
                 " ON CONFLICT (value) DO UPDATE SET level = excluded.level", (match_type, value, level, now_utc()))


@router.post("/people/links", status_code=204)
def link(body: Link, slug: Slug) -> None:
    """Treat two addresses as one person, who then has one trust level and one set of groups."""
    email, other = _identity("email", body.email), _identity("email", body.other)
    settings = config.load_settings()
    with writer(slug) as conn:
        main, joining = _join(conn, email, other)
        everyone = [main, *_others(conn, "email", main)]
        levels = {row["value"]: row["level"] for row in conn.execute(
            "SELECT value, level FROM trusted_identities WHERE match_type = 'email'")}
        # Linking never quietly clears someone the owner doesn't trust.
        level = "untrusted" if "untrusted" in (levels.get(main), levels.get(joining)) else levels.get(main) or levels.get(joining)
        for address in everyone:
            if level:
                _set_level(conn, address, level)
            conn.execute("INSERT OR IGNORE INTO group_members (group_id, match_type, value)"
                         " SELECT DISTINCT m.group_id, 'email', ? FROM group_members m JOIN linked_addresses l ON l.email = m.value"
                         " WHERE m.match_type = 'email' AND l.main = ?", (address, main))
        sync.rescore(conn, settings)


def _main_of(conn: sqlite3.Connection, address: str) -> str:
    row = conn.execute("SELECT main FROM linked_addresses WHERE email = ?", (address,)).fetchone()
    return row["main"] if row else address


def _join(conn: sqlite3.Connection, email: str, other: str) -> tuple[str, str]:
    """Link two addresses, and everyone already linked to them. Returns the main address, and the one that joined it."""
    for address in (email, other):
        if conn.execute("SELECT 1 FROM trusted_identities WHERE label = 'self' AND value = ?", (address,)).fetchone():
            raise HTTPException(409, "Your own address can't be linked to someone else's.")
        if not conn.execute("SELECT 1 FROM permissions WHERE email_address = ? UNION SELECT 1 FROM files WHERE owner_email = ?"
                            " UNION SELECT 1 FROM audit_log WHERE target_email = ?", (address,) * 3).fetchone():
            raise HTTPException(404, f"{address} isn't on any of your files.")
    conn.execute("DELETE FROM not_same WHERE (email = :a AND other = :b) OR (email = :b AND other = :a)", {"a": email, "b": other})
    main, joining = _main_of(conn, email), _main_of(conn, other)
    if main == joining:
        raise HTTPException(409, "These are already the same person.")
    for address in {main, joining, email, other}:
        name = conn.execute("SELECT MAX(display_name) FROM permissions WHERE email_address = ?", (address,)).fetchone()[0]
        conn.execute("INSERT OR IGNORE INTO linked_addresses (email, main, name) VALUES (?, ?, ?)", (address, _main_of(conn, address), name))
    conn.execute("UPDATE linked_addresses SET main = ? WHERE main = ?", (main, joining))
    return main, joining


@router.post("/people/combine")
def combine(body: Combine, slug: Slug) -> dict[str, Any]:
    """Make several people one, with the name, trust level and groups that were chosen for them."""
    emails = list(dict.fromkeys(_identity("email", email) for email in body.emails))
    if len(emails) < 2:
        raise HTTPException(422, "Choose at least two people to combine.")
    settings = config.load_settings()
    with writer(slug) as conn:
        for other in emails[1:]:
            _join(conn, emails[0], other)
        main = _main_of(conn, emails[0])
        everyone = [main, *_others(conn, "email", main)]
        _set_name(conn, everyone, body.name)
        for address in everyone:
            if body.level:
                _set_level(conn, address, body.level)
            else:
                conn.execute("DELETE FROM trusted_identities WHERE value = ?", (address,))
            conn.execute("DELETE FROM group_members WHERE match_type = 'email' AND value = ?", (address,))
            for group in body.groups:
                _join_group(conn, group, "email", address)
        sync.rescore(conn, settings)
        return {"value": main, "addresses": everyone}


def _join_group(conn: sqlite3.Connection, group_id: int, match_type: str, value: str) -> None:
    if not conn.execute("SELECT 1 FROM people_groups WHERE id = ?", (group_id,)).fetchone():
        raise HTTPException(404, "This group is gone.")
    conn.execute("INSERT OR IGNORE INTO group_members (group_id, match_type, value) VALUES (?, ?, ?)", (group_id, match_type, value))


@router.put("/people/many", status_code=204)
def set_many(body: Many, slug: Slug) -> None:
    """Set the trust level, or add a group, for several people or domains at once."""
    chosen = [_identity(body.match_type, value) for value in body.values]
    settings = config.load_settings()
    with writer(slug) as conn:
        values = {each for value in chosen for each in (value, *_others(conn, body.match_type, value))}
        for value in values:
            if body.level and conn.execute("SELECT 1 FROM trusted_identities WHERE label = 'self' AND value = ?", (value,)).fetchone():
                raise HTTPException(409, "Your own address always stays trusted.")
            if body.level == "none":
                conn.execute("DELETE FROM trusted_identities WHERE value = ?", (value,))
            elif body.level:
                _set_level(conn, value, body.level, body.match_type)
            if body.group is not None:
                _join_group(conn, body.group, body.match_type, value)
        if body.level:
            sync.rescore(conn, settings)


@router.delete("/people/links", status_code=204)
def unlink(email: Annotated[str, Query(max_length=320)], slug: Slug, everyone: bool = False) -> None:
    """Make an address a separate person again, or with `everyone`, split a person into all of their addresses.
    Each keeps its trust level and groups. A name you chose for the whole person goes back to Google's when they're split."""
    email = email.strip().lower()
    with writer(slug) as conn:
        row = conn.execute("SELECT main FROM linked_addresses WHERE email = ?", (email,)).fetchone()
        if row is None:
            raise HTTPException(404, "This address isn't linked.")
        if everyone:
            _set_name(conn, [email, *_others(conn, "email", email)], "")
            conn.execute("DELETE FROM linked_addresses WHERE main = ?", (row["main"],))
            return
        left = _others(conn, "email", email)
        conn.execute("DELETE FROM linked_addresses WHERE email = ?", (email,))
        if len(left) == 1:
            conn.execute("DELETE FROM linked_addresses WHERE email = ?", left)
        elif row["main"] == email:
            conn.execute("UPDATE linked_addresses SET main = ? WHERE main = ?", (min(left), email))


@router.delete("/trusted/{identity_id}", status_code=204)
def remove_trusted(identity_id: int, slug: Slug) -> None:
    settings = config.load_settings()
    with writer(slug) as conn:
        row = conn.execute("SELECT label, match_type, value FROM trusted_identities WHERE id = ?", (identity_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "This entry is already gone.")
        if row["label"] == "self":
            raise HTTPException(409, "Your own address always stays trusted.")
        for value in (row["value"], *_others(conn, row["match_type"], row["value"])):
            conn.execute("DELETE FROM trusted_identities WHERE value = ?", (value,))
        sync.rescore(conn, settings)


@router.get("/groups")
def groups(conn: Reader) -> list[dict[str, Any]]:
    return queries.groups(conn)


def _group_name(name: str) -> str:
    name = " ".join(name.split())
    if not name or '"' in name:
        raise HTTPException(422, "Give the group a name without quotation marks.")
    return name


@router.post("/groups", status_code=201)
def add_group(body: Group, slug: Slug) -> dict[str, Any]:
    name = _group_name(body.name)
    with writer(slug) as conn:
        try:
            return dict(conn.execute("INSERT INTO people_groups (name, created_at) VALUES (?, ?) RETURNING id, name",
                                     (name, now_utc())).fetchone())
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409, f"You already have a group called {name}.") from exc


@router.delete("/groups/{group_id}", status_code=204)
def remove_group(group_id: int, slug: Slug) -> None:
    with writer(slug) as conn:
        if not conn.execute("DELETE FROM people_groups WHERE id = ?", (group_id,)).rowcount:
            raise HTTPException(404, "This group is already gone.")


def _follow(conn: sqlite3.Connection, old: str, new: str) -> None:
    """Keep collections working that search by a group whose name changes."""
    asks = re.compile(rf'(?<!\w)group:(?:"{re.escape(old)}"|{re.escape(old)}(?!\S))', re.IGNORECASE)
    for row in conn.execute("SELECT id, terms FROM collections").fetchall():
        terms = [asks.sub(lambda _: f'group:"{new}"', term) for term in json.loads(row["terms"])]
        conn.execute("UPDATE collections SET terms = ? WHERE id = ?", (json.dumps(terms, ensure_ascii=False), row["id"]))


class Family(BaseModel):
    family: bool


@router.put("/groups/{group_id}/family", status_code=204)
def mark_family(group_id: int, body: Family, slug: Slug) -> None:
    """Whether everyone in this group counts as family on Priority To Do."""
    with writer(slug) as conn:
        if not conn.execute("UPDATE people_groups SET family = ? WHERE id = ?", (body.family, group_id)).rowcount:
            raise HTTPException(404, "This group is gone.")


@router.put("/groups/{group_id}", status_code=204)
def rename_group(group_id: int, body: Group, slug: Slug) -> None:
    name = _group_name(body.name)
    with writer(slug) as conn:
        row = conn.execute("SELECT name FROM people_groups WHERE id = ?", (group_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "This group is gone.")
        try:
            conn.execute("UPDATE people_groups SET name = ? WHERE id = ?", (name, group_id))
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409, f"You already have a group called {name}. To put them together, use Merge into.") from exc
        _follow(conn, row["name"], name)


@router.post("/groups/{group_id}/merge", status_code=204)
def merge_group(group_id: int, into: int, slug: Slug) -> None:
    """Move everyone into another group and remove this one. Collections that search by it follow along."""
    if group_id == into:
        raise HTTPException(422, "Choose a different group.")
    with writer(slug) as conn:
        names_by_id = {row["id"]: row["name"] for row in conn.execute("SELECT id, name FROM people_groups WHERE id IN (?, ?)", (group_id, into))}
        if len(names_by_id) < 2:
            raise HTTPException(404, "This group is gone.")
        conn.execute("INSERT OR IGNORE INTO group_members (group_id, match_type, value)"
                     " SELECT ?, match_type, value FROM group_members WHERE group_id = ?", (into, group_id))
        _follow(conn, names_by_id[group_id], names_by_id[into])
        conn.execute("UPDATE OR IGNORE plans SET value = ? WHERE kind = 'group' AND value = ?", (str(into), str(group_id)))
        conn.execute("DELETE FROM people_groups WHERE id = ?", (group_id,))


@router.put("/groups/{group_id}/members", status_code=204)
def add_member(group_id: int, body: Member, slug: Slug) -> None:
    value = _identity(body.match_type, body.value)
    with writer(slug) as conn:
        if not conn.execute("SELECT 1 FROM people_groups WHERE id = ?", (group_id,)).fetchone():
            raise HTTPException(404, "This group is gone.")
        for each in (value, *_others(conn, body.match_type, value)):
            conn.execute("INSERT OR IGNORE INTO group_members (group_id, match_type, value) VALUES (?, ?, ?)",
                         (group_id, body.match_type, each))


@router.delete("/groups/{group_id}/members", status_code=204)
def remove_member(group_id: int, body: Member, slug: Slug) -> None:
    with writer(slug) as conn:
        value = body.value.strip().lower()
        for each in (value, *_others(conn, body.match_type, value)):
            conn.execute("DELETE FROM group_members WHERE group_id = ? AND match_type = ? AND value = ?",
                         (group_id, body.match_type, each))


@router.get("/fix-list")
def fix_list(conn: Reader) -> list[dict[str, Any]]:
    return queries.fix_list(conn)


@router.post("/fix-list", status_code=201)
def add_to_fix_list(body: FixItems, slug: Slug) -> dict[str, int]:
    with writer(slug) as conn:
        added = 0
        for item in body.items:
            value = item.value if item.kind == "file" else item.value.strip().lower()
            added += conn.execute("INSERT OR IGNORE INTO fix_list (kind, value, note, created_at) VALUES (?, ?, ?, ?)",
                                  (item.kind, value, body.note, now_utc())).rowcount
        return {"added": added}


@router.patch("/fix-list/{item_id}", status_code=204)
def change_note(item_id: int, body: Note, slug: Slug) -> None:
    with writer(slug) as conn:
        if not conn.execute("UPDATE fix_list SET note = ? WHERE id = ?", (body.note, item_id)).rowcount:
            raise HTTPException(404, "This entry is already gone.")


@router.delete("/fix-list/{item_id}", status_code=204)
def remove_from_fix_list(item_id: int, slug: Slug) -> None:
    with writer(slug) as conn:
        if not conn.execute("DELETE FROM fix_list WHERE id = ?", (item_id,)).rowcount:
            raise HTTPException(404, "This entry is already gone.")
