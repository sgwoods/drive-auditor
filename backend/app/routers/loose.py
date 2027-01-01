"""Suggested groups for files in no folder. Skipping is a local note. Filing a group is a job, like every move."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from .. import batches
from ..auth import now_utc
from ..deps import Reader, Slug, writer

router = APIRouter(prefix="/api/loose")


class Skip(BaseModel):
    ids: Annotated[list[str], Field(min_length=1, max_length=5000)]
    skipped: bool


@router.get("")
def suggestions(conn: Reader, skipped: bool = False) -> dict[str, Any]:
    return batches.suggest(conn, skipped)


@router.post("/skip", status_code=204)
def skip(body: Skip, slug: Slug) -> None:
    with writer(slug) as conn:
        batches.skip(conn, body.ids, body.skipped, now_utc())
