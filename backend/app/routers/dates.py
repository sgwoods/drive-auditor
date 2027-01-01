"""Modified dates that earlier changes altered. Looking for the old ones only reads. Putting them back is a job, with a preview."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from .. import date_repair
from ..deps import Reader, Slug

router = APIRouter(prefix="/api/dates")


@router.get("")
def overview(conn: Reader) -> dict[str, Any]:
    return date_repair.overview(conn)


@router.post("/look", status_code=202)
def look(slug: Slug, request: Request) -> dict[str, str]:
    return {"task_id": request.app.state.tasks.start_dates(slug).id}
