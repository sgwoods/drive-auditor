"""Better names for folders with general ones. Skipping is a local note. Renaming is a job, with a preview."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from .. import folder_names
from ..auth import now_utc
from ..deps import Reader, Slug, writer

router = APIRouter(prefix="/api/folder-names")


class Skip(BaseModel):
    ids: Annotated[list[str], Field(min_length=1, max_length=5000)]
    skipped: bool


@router.get("")
def suggestions(conn: Reader, skipped: bool = False) -> dict[str, Any]:
    return folder_names.suggest(conn, skipped)


@router.post("/skip", status_code=204)
def skip(body: Skip, slug: Slug) -> None:
    with writer(slug) as conn:
        folder_names.skip(conn, body.ids, body.skipped, now_utc())
