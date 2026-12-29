"""Plans: where the owner got to in a set of steps. Changes here are local notes only. Copying and removing access are jobs."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .. import plans
from ..auth import now_utc
from ..deps import Reader, Slug, writer
from .people import _identity

router = APIRouter(prefix="/api/plans")


class Start(BaseModel):
    template: Annotated[str, Field(max_length=40)]
    kind: Literal["person", "address", "group", "domain"]
    value: Annotated[str, Field(max_length=320)]  # An address, a domain, or a group's id.


class Mark(BaseModel):
    state: Literal["done", "skipped", "open"]


@router.get("/templates")
def templates() -> list[dict[str, Any]]:
    return [{"id": key, "title": template.title, "text": template.text, "steps": [step.title for step in template.steps]}
            for key, template in plans.TEMPLATES.items()]


@router.get("")
def every_plan(conn: Reader) -> list[dict[str, Any]]:
    found = [plans.describe(conn, row) for row in conn.execute("SELECT * FROM plans ORDER BY id DESC") if row["template"] in plans.TEMPLATES]
    return sorted(found, key=lambda plan: plan["finished"])


@router.post("", status_code=201)
def start(body: Start, slug: Slug) -> dict[str, int]:
    if body.template not in plans.TEMPLATES:
        raise HTTPException(422, "Choose one of the plans.")
    with writer(slug) as conn:
        if body.kind == "group":
            value = body.value
            if not conn.execute("SELECT 1 FROM people_groups WHERE id = ?", (value,)).fetchone():
                raise HTTPException(404, "This group is gone.")
        else:
            value = _identity("domain" if body.kind == "domain" else "email", body.value)
        try:
            plans.check(conn, body.kind, value)
        except plans.PlanError as exc:
            raise HTTPException(409, str(exc)) from exc
        conn.execute("INSERT OR IGNORE INTO plans (template, kind, value, created_at) VALUES (?, ?, ?, ?)", (body.template, body.kind, value, now_utc()))
        # Starting the same plan again goes back to it.
        return {"id": conn.execute("SELECT id FROM plans WHERE template = ? AND kind = ? AND value = ?", (body.template, body.kind, value)).fetchone()[0]}


def _find(conn: Any, plan_id: int) -> Any:
    row = conn.execute("SELECT * FROM plans WHERE id = ?", (plan_id,)).fetchone()
    if row is None or row["template"] not in plans.TEMPLATES:
        raise HTTPException(404, "This plan is gone.")
    return row


@router.put("/{plan_id}/steps/{step}", status_code=204)
def mark(plan_id: int, step: str, body: Mark, slug: Slug) -> None:
    with writer(slug) as conn:
        if step not in {each.key for each in plans.TEMPLATES[_find(conn, plan_id)["template"]].steps}:
            raise HTTPException(404, "This plan has no such step.")
        if body.state == "done" and plans.STEPS[step]:
            raise HTTPException(422, "This step is done once nothing is left. You can skip it instead.")
        conn.execute("DELETE FROM plan_steps WHERE plan_id = ? AND step = ?", (plan_id, step))
        if body.state != "open":
            conn.execute("INSERT INTO plan_steps (plan_id, step, state, at) VALUES (?, ?, ?, ?)", (plan_id, step, body.state, now_utc()))


@router.post("/{plan_id}/retire", status_code=204)
def retire(plan_id: int, slug: Slug) -> None:
    """Put exactly the addresses this plan covers on the old accounts list."""
    with writer(slug) as conn:
        plan = _find(conn, plan_id)
        try:
            plans.check(conn, plan["kind"], plan["value"])
        except plans.PlanError as exc:
            raise HTTPException(409, str(exc)) from exc
        for email in plans.addresses(conn, plan["kind"], plan["value"]):
            conn.execute("INSERT OR IGNORE INTO old_accounts (email, created_at) VALUES (?, ?)", (email, now_utc()))


@router.delete("/{plan_id}", status_code=204)
def remove(plan_id: int, slug: Slug) -> None:
    with writer(slug) as conn:
        if not conn.execute("DELETE FROM plans WHERE id = ?", (plan_id,)).rowcount:
            raise HTTPException(404, "This plan is already gone.")
