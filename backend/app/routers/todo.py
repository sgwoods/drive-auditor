"""The Priority To Do list. Changes here are local notes only. Fixes are jobs, with a preview."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from .. import score, sync, todo
from ..deps import Reader, Slug, writer

router = APIRouter(prefix="/api/todo")


class Aside(BaseModel):
    key: Annotated[str, Field(max_length=200)]
    items: list[Annotated[str, Field(max_length=320)]] = Field(min_length=1, max_length=5000)
    aside: bool = True


class Approval(BaseModel):
    approved: bool


class Rule(BaseModel):
    collection: int
    rule: Literal["links", "editors"]


@router.get("")
def todo_list(conn: Reader, brief: bool = False, search: Annotated[str, Query(max_length=500)] = "") -> dict[str, Any]:
    entries = todo.find(conn, text=search)
    if brief:
        entries = [{key: value for key, value in entry.items() if key not in ("places", "aside")} for entry in entries if entry["total"]]
    return {"entries": entries, "rules": todo.rules(conn)}


@router.get("/score")
def risk_score(conn: Reader) -> dict[str, Any]:
    """The score for the whole list, and what it is made of."""
    return score.current(conn)


@router.get("/shared")
def shared_list(conn: Reader, case: Literal["untrusted", "personal", "family", "direct", "other"] | None = None,
                search: Annotated[str, Query(max_length=500)] = "") -> dict[str, Any]:
    """Things other people own."""
    return {"entries": todo.shared(conn, text=search, case=case)}


@router.put("/aside", status_code=204)
def set_aside(body: Aside, slug: Slug) -> None:
    with writer(slug) as conn:
        for item in body.items:
            conn.execute("DELETE FROM todo_aside WHERE kind = ? AND item = ?", (body.key, item))
            if body.aside:
                conn.execute("INSERT INTO todo_aside (kind, item, at) VALUES (?, ?, ?)", (body.key, item, sync._now()))


@router.put("/fixes/{fix}", status_code=204)
def approve(fix: str, body: Approval, slug: Slug) -> None:
    if fix not in todo.FIXES:
        raise HTTPException(404, "There is no such fix.")
    with writer(slug) as conn:
        conn.execute("INSERT INTO todo_fixes (fix, approved, at) VALUES (?, ?, ?) ON CONFLICT (fix) DO UPDATE SET approved = excluded.approved, at = excluded.at",
                     (fix, body.approved, sync._now()))


@router.post("/rules", status_code=204)
def add_rule(body: Rule, slug: Slug) -> None:
    with writer(slug) as conn:
        if not conn.execute("SELECT 1 FROM collections WHERE id = ?", (body.collection,)).fetchone():
            raise HTTPException(404, "This collection is gone.")
        conn.execute("INSERT OR IGNORE INTO todo_rules (collection_id, rule, created_at) VALUES (?, ?, ?)", (body.collection, body.rule, sync._now()))


@router.delete("/rules/{rule_id}", status_code=204)
def remove_rule(rule_id: int, slug: Slug) -> None:
    with writer(slug) as conn:
        if not conn.execute("DELETE FROM todo_rules WHERE id = ?", (rule_id,)).rowcount:
            raise HTTPException(404, "This rule is already gone.")
        conn.execute("DELETE FROM todo_aside WHERE kind = ?", (f"rule-{rule_id}",))
