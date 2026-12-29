"""A private checklist of accounts to close. Changes here are local notes only. Copying and removing access are jobs."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from .. import names
from ..auth import now_utc
from ..copies import COPYABLE, HAS_COPY
from ..deps import Reader, Slug, writer
from .people import _identity, _others

router = APIRouter(prefix="/api/old-accounts")


class Accounts(BaseModel):
    emails: list[str] = Field(default=[], max_length=50)
    group: str | None = Field(default=None, max_length=40)


class Update(BaseModel):
    note: str | None = Field(default=None, max_length=500)
    closed: bool | None = None


@router.get("")
def old_accounts(conn: Reader) -> list[dict[str, Any]]:
    named = "p.email_address = o.email AND p.role != 'owner' AND p.deleted = 0"
    rows = [dict(row) for row in conn.execute(
        "SELECT o.email, o.note, o.closed_at,"
        f" (SELECT COUNT(*) FROM files f WHERE f.owner_email = o.email AND {COPYABLE}) AS owned,"
        f" (SELECT COUNT(*) FROM files f WHERE f.owner_email = o.email AND {COPYABLE} AND {HAS_COPY}) AS copied,"
        f" (SELECT COUNT(DISTINCT p.file_id) FROM permissions p WHERE {named}) AS can_open,"
        " (SELECT COUNT(DISTINCT p.file_id) FROM permissions p JOIN files s ON s.id = COALESCE(p.source_file_id, p.file_id)"
        f"  WHERE {named} AND s.can_share = 0) AS stuck"
        " FROM old_accounts o ORDER BY o.email")]
    called = names.best(conn, {row["email"]: [row["email"], *_others(conn, "email", row["email"])] for row in rows})
    rows = [{**row, "name": called.get(row["email"])} for row in rows]
    return sorted(rows, key=lambda row: (row["closed_at"] is not None, row["name"] is None, (row["name"] or "").casefold()))


@router.post("", status_code=201)
def add(body: Accounts, slug: Slug) -> dict[str, int]:
    with writer(slug) as conn:
        chosen = {_identity("email", email) for email in body.emails}
        if body.group:
            chosen |= {row[0] for row in conn.execute("SELECT m.value FROM group_members m JOIN people_groups g ON g.id = m.group_id"
                                                      " WHERE m.match_type = 'email' AND g.name = ?", (body.group,))}
        chosen |= {other for email in chosen for other in _others(conn, "email", email)}
        mine = {row[0] for row in conn.execute("SELECT value FROM trusted_identities WHERE label = 'self'")}
        if chosen & mine:
            raise HTTPException(409, "Your own address can't go on this list.")
        if not chosen:
            raise HTTPException(422, "Choose at least one person.")
        return {"added": sum(conn.execute("INSERT OR IGNORE INTO old_accounts (email, created_at) VALUES (?, ?)",
                                          (email, now_utc())).rowcount for email in sorted(chosen))}


@router.patch("", status_code=204)
def update(email: Annotated[str, Query(max_length=320)], body: Update, slug: Slug) -> None:
    with writer(slug) as conn:
        if not conn.execute("SELECT 1 FROM old_accounts WHERE email = ?", (email,)).fetchone():
            raise HTTPException(404, "This account isn't on the list.")
        if body.note is not None:
            conn.execute("UPDATE old_accounts SET note = ? WHERE email = ?", (body.note, email))
        if body.closed is not None:
            conn.execute("UPDATE old_accounts SET closed_at = ? WHERE email = ?", (now_utc() if body.closed else None, email))


@router.delete("", status_code=204)
def remove(email: Annotated[str, Query(max_length=320)], slug: Slug) -> None:
    with writer(slug) as conn:
        if not conn.execute("DELETE FROM old_accounts WHERE email = ?", (email,)).rowcount:
            raise HTTPException(404, "This account is already off the list.")
