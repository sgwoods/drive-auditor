"""Collections of related items. Changes here are local notes only."""

from __future__ import annotations

import json
import sqlite3
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .. import collections, lookup, search
from ..auth import now_utc
from ..deps import Reader, Slug, writer

router = APIRouter(prefix="/api/collections")


class Collection(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    terms: list[Annotated[str, Field(max_length=200)]] = Field(default=[], max_length=50)
    people: list[Annotated[str, Field(max_length=320)]] = Field(default=[], max_length=50)
    match: Literal["both", "either"] = "both"
    include_inside: bool = True


class Draft(Collection):
    name: str = Field(default="", max_length=60)
    id: int = 0


class Items(BaseModel):
    ids: list[Annotated[str, Field(max_length=200)]] = Field(min_length=1, max_length=200)
    state: Literal["added", "removed", "automatic"]


def _clean(body: Collection, conn: sqlite3.Connection) -> tuple[str, str, str, str, bool]:
    name = " ".join(body.name.split())
    if not name and not isinstance(body, Draft):
        raise HTTPException(422, "Give the collection a name.")
    terms, people = (list(dict.fromkeys(entry.strip() for entry in entries if entry.strip()))
                     for entries in (body.terms, body.people))
    collections.check(conn, terms)
    return name, json.dumps(terms), json.dumps(people), body.match, body.include_inside


def _taken(name: str) -> HTTPException:
    return HTTPException(409, f"You already have a collection called {name}.")


@router.get("")
def every(conn: Reader) -> list[dict[str, Any]]:
    with collections.LOCK:
        return collections.every(conn)


@router.get("/{collection_id}")
def one(collection_id: int, conn: Reader) -> dict[str, Any]:
    row = collections.get(conn, collection_id)
    if row is None:
        raise HTTPException(404, "This collection is gone.")
    with collections.LOCK:
        return collections.detail(conn, row)


@router.post("", status_code=201)
def add(body: Collection, reading: Reader, slug: Slug) -> dict[str, int]:
    saved = _clean(body, reading)
    with writer(slug) as conn:
        try:
            return {"id": conn.execute("INSERT INTO collections (name, terms, people, match, include_inside, created_at)"
                                       " VALUES (?, ?, ?, ?, ?, ?)",
                                       (*saved, now_utc())).lastrowid or 0}
        except sqlite3.IntegrityError as exc:
            raise _taken(saved[0]) from exc


@router.post("/preview")
def preview(body: Draft, conn: Reader) -> dict[str, Any]:
    """What a collection would hold, before it is saved, and who else is on its people's files."""
    name, terms, people, match, inside = _clean(body, conn)
    with collections.LOCK:
        found = collections.detail(conn, {"id": body.id, "name": name, "terms": terms, "people": people, "match": match,
                                          "include_inside": inside})
        return {**found, "alongside": lookup.alongside(conn, json.loads(people))}


@router.put("/{collection_id}", status_code=204)
def change(collection_id: int, body: Collection, reading: Reader, slug: Slug) -> None:
    saved = _clean(body, reading)
    with writer(slug) as conn:
        try:
            changed = conn.execute("UPDATE collections SET name = ?, terms = ?, people = ?, match = ?, include_inside = ? WHERE id = ?",
                                   (*saved, collection_id)).rowcount
        except sqlite3.IntegrityError as exc:
            raise _taken(saved[0]) from exc
        if not changed:
            raise HTTPException(404, "This collection is gone.")


@router.delete("/{collection_id}", status_code=204)
def remove(collection_id: int, slug: Slug) -> None:
    with writer(slug) as conn:
        if not conn.execute("DELETE FROM collections WHERE id = ?", (collection_id,)).rowcount:
            raise HTTPException(404, "This collection is already gone.")


@router.post("/{collection_id}/group", status_code=201)
def make_group(collection_id: int, slug: Slug) -> dict[str, Any]:
    """Put a collection's people in a group of the same name. Entries that aren't a whole address could mean anyone, so they stay out."""
    with writer(slug) as conn:
        row = collections.get(conn, collection_id)
        if row is None:
            raise HTTPException(404, "This collection is gone.")
        people = json.loads(row["people"])
        addresses = [entry.lower() for entry in people if search.ADDRESS.fullmatch(entry.lower())]
        if not addresses:
            raise HTTPException(422, "Add people by their address first, so it's clear who belongs in the group.")
        name = row["name"].replace('"', "").strip()[:40].strip()
        if not name:
            raise HTTPException(422, "Give the collection a name without quotation marks first.")
        conn.execute("INSERT OR IGNORE INTO people_groups (name, created_at) VALUES (?, ?)", (name, now_utc()))
        group = conn.execute("SELECT id, name FROM people_groups WHERE name = ? COLLATE NOCASE", (name,)).fetchone()
        for address in addresses:
            conn.execute("INSERT OR IGNORE INTO group_members (group_id, match_type, value)"
                         f" SELECT ?, 'email', value FROM (SELECT ? AS value UNION {search.LINKED}a.email = ?)",
                         (group["id"], address, address))
        return {"id": group["id"], "name": group["name"], "added": len(addresses),
                "left_out": [entry for entry in people if entry.lower() not in addresses]}


@router.post("/{collection_id}/items", status_code=204)
def set_items(collection_id: int, body: Items, slug: Slug) -> None:
    """Put items in or take them out by hand, or go back to what the searches say."""
    with writer(slug) as conn:
        if not conn.execute("SELECT 1 FROM collections WHERE id = ?", (collection_id,)).fetchone():
            raise HTTPException(404, "This collection is gone.")
        for file_id in body.ids:
            if body.state == "automatic":
                conn.execute("DELETE FROM collection_files WHERE collection_id = ? AND file_id = ?", (collection_id, file_id))
            else:
                conn.execute("INSERT INTO collection_files (collection_id, file_id, included) VALUES (?, ?, ?)"
                             " ON CONFLICT (collection_id, file_id) DO UPDATE SET included = excluded.included",
                             (collection_id, file_id, body.state == "added"))
