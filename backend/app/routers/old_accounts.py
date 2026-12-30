"""A private checklist of accounts to close. Changes here are local notes only. Copying and removing access are jobs."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from .. import held, names
from ..auth import now_utc
from ..copies import COPYABLE, HAS_COPY
from ..deps import Reader, Slug, writer
from .people import OPEN_DOMAINS, _identity, _others

router = APIRouter(prefix="/api/old-accounts")


class Accounts(BaseModel):
    emails: list[str] = Field(default=[], max_length=200)
    group: str | None = Field(default=None, max_length=40)
    exact: bool = False  # Only these addresses, because the person still uses their others.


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
        f"  WHERE {named} AND (NOT (s.owned_by_me = 1 AND s.can_share = 1) OR {held.HELD})) AS stuck"
        " FROM old_accounts o ORDER BY o.email", (held.listed(conn),))]
    called = names.best(conn, {row["email"]: [row["email"], *_others(conn, "email", row["email"])] for row in rows})
    rows = [{**row, "name": called.get(row["email"]), "personal": row["email"].partition("@")[2] in OPEN_DOMAINS} for row in rows]
    return sorted(rows, key=lambda row: (row["closed_at"] is not None, row["name"] is None, (row["name"] or "").casefold()))


@router.get("/at/{domain}")
def at_domain(domain: str, conn: Reader) -> list[dict[str, Any]]:
    """Every address at one domain, so the owner can pick out the ones no longer used."""
    rows = [dict(row) for row in conn.execute(
        "SELECT i.email, COUNT(DISTINCT i.file_id) AS file_count, i.email IN (SELECT email FROM old_accounts) AS listed FROM ("
        " SELECT email_address AS email, file_id FROM permissions WHERE domain = :domain AND type = 'user' AND role != 'owner' AND deleted = 0"
        " UNION SELECT owner_email, id FROM files WHERE owned_by_me = 0 AND substr(owner_email, instr(owner_email, '@') + 1) = :domain) i"
        " WHERE i.email IS NOT NULL AND i.email NOT IN (SELECT value FROM trusted_identities WHERE label = 'self')"
        " GROUP BY i.email ORDER BY file_count DESC, i.email", {"domain": domain.strip().lower()})]
    called = names.best(conn, {row["email"]: [row["email"]] for row in rows})
    return [{**row, "listed": bool(row["listed"]), "name": called.get(row["email"])} for row in rows]


@router.post("", status_code=201)
def add(body: Accounts, slug: Slug) -> dict[str, int]:
    with writer(slug) as conn:
        chosen = {_identity("email", email) for email in body.emails}
        if body.group:
            chosen |= {row[0] for row in conn.execute("SELECT m.value FROM group_members m JOIN people_groups g ON g.id = m.group_id"
                                                      " WHERE m.match_type = 'email' AND g.name = ?", (body.group,))}
        if not body.exact:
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
