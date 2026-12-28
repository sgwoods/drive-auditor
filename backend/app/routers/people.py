"""People, the trusted list and the fix list. Changes here are local notes only."""

from __future__ import annotations

import re
import sqlite3
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from .. import config, queries, sync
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
    label: Literal["family", "work", "trusted_external"]
    notes: str | None = Field(default=None, max_length=500)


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
           search: Annotated[str, Query(max_length=200)] = "", limit: Limit = 50,
           offset: Offset = 0) -> dict[str, Any]:
    return queries.people(conn, group_by=group_by, untrusted_only=untrusted_only, text=search,
                          limit=limit, offset=offset)


@router.get("/trusted")
def trusted(conn: Reader) -> list[dict[str, Any]]:
    return [dict(row) for row in conn.execute("SELECT * FROM trusted_identities ORDER BY label = 'self' DESC, value")]


@router.post("/trusted", status_code=201)
def add_trusted(body: Trust, slug: Slug) -> dict[str, Any]:
    value = body.value.strip().lower()
    if not (EMAIL if body.match_type == "email" else DOMAIN).fullmatch(value):
        raise HTTPException(422, f"'{body.value}' is not a valid {body.match_type}.")
    if body.match_type == "domain" and value in OPEN_DOMAINS:
        raise HTTPException(422, f"Anyone can have a {value} address. Trust people there one at a time.")
    settings = config.load_settings()
    with writer(slug) as conn:
        try:
            row = conn.execute("INSERT INTO trusted_identities (match_type, value, label, notes, created_at)"
                               " VALUES (?, ?, ?, ?, ?) RETURNING *",
                               (body.match_type, value, body.label, body.notes, now_utc())).fetchone()
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409, f"{value} is already trusted.") from exc
        sync.rescore(conn, settings)
        return dict(row)


@router.delete("/trusted/{identity_id}", status_code=204)
def remove_trusted(identity_id: int, slug: Slug) -> None:
    settings = config.load_settings()
    with writer(slug) as conn:
        row = conn.execute("SELECT label FROM trusted_identities WHERE id = ?", (identity_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "This entry is already gone.")
        if row["label"] == "self":
            raise HTTPException(409, "Your own address always stays trusted.")
        conn.execute("DELETE FROM trusted_identities WHERE id = ?", (identity_id,))
        sync.rescore(conn, settings)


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
