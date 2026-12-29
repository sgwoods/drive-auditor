"""People, the trusted list and the fix list. Changes here are local notes only."""

from __future__ import annotations

import re
import sqlite3
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from .. import config, lookup, queries, sync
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


class Trust(BaseModel):
    match_type: Literal["email", "domain"]
    value: str = Field(max_length=320)
    level: Literal["trusted", "mostly", "uncertain"]


class Group(BaseModel):
    name: str = Field(min_length=1, max_length=40)


class Member(BaseModel):
    match_type: Literal["email", "domain"]
    value: str = Field(max_length=320)


class Link(BaseModel):
    email: str = Field(max_length=320)
    other: str = Field(max_length=320)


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
           group: Annotated[str | None, Query(max_length=40)] = None, limit: Limit = 50,
           offset: Offset = 0) -> dict[str, Any]:
    return queries.people(conn, group_by=group_by, untrusted_only=untrusted_only, text=search, group=group,
                          limit=limit, offset=offset)


@router.get("/people/suggest")
def suggest(conn: Reader, q: Annotated[str, Query(max_length=100)]) -> list[dict[str, Any]]:
    return lookup.people(conn, q)


@router.get("/people/past")
def past_people(conn: Reader, search: Annotated[str, Query(max_length=200)] = "", limit: Limit = 50, offset: Offset = 0) -> dict[str, Any]:
    return queries.past_people(conn, search, limit, offset)


@router.get("/people/past-access")
def past_access(conn: Reader, email: Annotated[str, Query(max_length=320)], limit: Limit = 50, offset: Offset = 0) -> dict[str, Any]:
    return queries.past_access(conn, email, limit, offset)


@router.put("/people/name", status_code=204)
def set_name(body: Name, slug: Slug) -> None:
    """Choose what to call someone here. An empty name goes back to Google's."""
    email, name = _identity("email", body.email), " ".join(body.name.split())
    with writer(slug) as conn:
        for address in (email, *_others(conn, "email", email)):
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


def _set_level(conn: sqlite3.Connection, email: str, level: str) -> None:
    conn.execute("INSERT INTO trusted_identities (match_type, value, label, level, created_at)"
                 " VALUES ('email', ?, 'trusted_external', ?, ?)"
                 " ON CONFLICT (value) DO UPDATE SET level = excluded.level", (email, level, now_utc()))


@router.post("/people/links", status_code=204)
def link(body: Link, slug: Slug) -> None:
    """Treat two addresses as one person, who then has one trust level and one set of groups."""
    email, other = _identity("email", body.email), _identity("email", body.other)
    settings = config.load_settings()
    with writer(slug) as conn:
        def main_of(address: str) -> str:
            row = conn.execute("SELECT main FROM linked_addresses WHERE email = ?", (address,)).fetchone()
            return row["main"] if row else address

        for address in (email, other):
            if conn.execute("SELECT 1 FROM trusted_identities WHERE label = 'self' AND value = ?", (address,)).fetchone():
                raise HTTPException(409, "Your own address can't be linked to someone else's.")
            if not conn.execute("SELECT 1 FROM permissions WHERE email_address = ? UNION SELECT 1 FROM files WHERE owner_email = ?"
                                " UNION SELECT 1 FROM audit_log WHERE target_email = ?", (address,) * 3).fetchone():
                raise HTTPException(404, f"{address} isn't on any of your files.")
        main, joining = main_of(email), main_of(other)
        if main == joining:
            raise HTTPException(409, "These are already the same person.")
        for address in {main, joining, email, other}:
            name = conn.execute("SELECT MAX(display_name) FROM permissions WHERE email_address = ?", (address,)).fetchone()[0]
            conn.execute("INSERT OR IGNORE INTO linked_addresses (email, main, name) VALUES (?, ?, ?)", (address, main_of(address), name))
        conn.execute("UPDATE linked_addresses SET main = ? WHERE main = ?", (main, joining))
        everyone = [main, *_others(conn, "email", main)]
        levels = {row["value"]: row["level"] for row in conn.execute(
            "SELECT value, level FROM trusted_identities WHERE match_type = 'email'")}
        level = levels.get(main) or levels.get(joining)
        for address in everyone:
            if level:
                _set_level(conn, address, level)
            conn.execute("INSERT OR IGNORE INTO group_members (group_id, match_type, value)"
                         " SELECT DISTINCT m.group_id, 'email', ? FROM group_members m JOIN linked_addresses l ON l.email = m.value"
                         " WHERE m.match_type = 'email' AND l.main = ?", (address, main))
        sync.rescore(conn, settings)


@router.delete("/people/links", status_code=204)
def unlink(email: Annotated[str, Query(max_length=320)], slug: Slug) -> None:
    """Make an address a separate person again. It keeps its trust level and groups."""
    email = email.strip().lower()
    with writer(slug) as conn:
        row = conn.execute("SELECT main FROM linked_addresses WHERE email = ?", (email,)).fetchone()
        if row is None:
            raise HTTPException(404, "This address isn't linked.")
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


@router.post("/groups", status_code=201)
def add_group(body: Group, slug: Slug) -> dict[str, Any]:
    name = " ".join(body.name.split())
    if not name or '"' in name:
        raise HTTPException(422, "Give the group a name without quotation marks.")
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
