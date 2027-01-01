"""Overview, folders, files and links."""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Path, Query, Request
from pydantic import BaseModel, Field

from .. import collections, marks, queries, remediation, sync, todo
from ..auth import now_utc
from ..drive_client import DriveError, ReauthRequired
from ..deps import Reader, Slug, prepare, writer

router = APIRouter(prefix="/api")
Search = Annotated[str, Query(max_length=500)]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]
Role = Literal["reader", "commenter", "writer", "fileOrganizer", "organizer"]


@router.get("/dashboard")
def dashboard(conn: Reader) -> dict[str, Any]:
    return queries.dashboard(conn)


@router.get("/folders/tree")
def folder_tree(conn: Reader, parent_id: str | None = None) -> list[dict[str, Any]]:
    return queries.folder_tree(conn, parent_id)


@router.get("/types")
def types(conn: Reader, owned_only: bool = False) -> list[dict[str, Any]]:
    return queries.types(conn, owned_only=owned_only)


@router.get("/types/{kind}/folders")
def type_folders(kind: Annotated[str, Path(pattern="^[a-z]+$")], conn: Reader, owned_only: bool = False,
                 limit: Limit = 50, offset: Offset = 0) -> dict[str, Any]:
    return queries.type_folders(conn, kind, owned_only=owned_only, limit=limit, offset=offset)


@router.get("/files")
def files(conn: Reader, parent_id: str | None = None, under: str | None = None,
          search: Search = "",
          risk_min: Annotated[int, Query(ge=0, le=100)] = 0, anyone_only: bool = False, owned_only: bool = False,
          external_only: bool = False, email: str | None = None, domain: str | None = None,
          people: Annotated[str, Query(max_length=20000)] = "",
          source_id: str | None = None, permission_id: str | None = None, collection: int | None = None,
          sort: Literal["name", "risk", "modified", "path", "size", "owner", "people"] = "risk", descending: bool = True,
          limit: Limit = 50, offset: Offset = 0) -> dict[str, Any]:
    filters = dict(parent_id=parent_id, under=under, text=search, risk_min=risk_min,
                   anyone_only=anyone_only, owned_only=owned_only, external_only=external_only,
                   people=people.split(",") if people else None, email=email, domain=domain, source_id=source_id, permission_id=permission_id,
                   sort=sort, descending=descending, limit=limit, offset=offset)
    if collection is None:
        return queries.files(conn, **filters)
    row = collections.get(conn, collection)
    if row is None:
        raise HTTPException(404, "This collection is gone.")
    with collections.LOCK:
        return queries.files(conn, only=collections.members(conn, row), **filters)


@router.get("/files/{file_id}")
def file_detail(file_id: str, conn: Reader) -> dict[str, Any]:
    found = queries.file_detail(conn, file_id)
    if found is None:
        raise HTTPException(404, "This file is not in the last sync.")
    return found


@router.post("/files/{file_id}/refresh")
def refresh_file(file_id: str, slug: Slug, request: Request) -> dict[str, Any]:
    """Read this one item from Drive again. Drive itself is not changed."""
    prepare(slug)
    try:
        request.app.state.tasks.refresh_file(slug, file_id)
    except sync.FileGone as exc:
        raise HTTPException(404, str(exc)) from exc
    except ReauthRequired as exc:
        raise HTTPException(409, "Your Google sign-in has ended. Sign in again from the left menu to check Drive.") from exc
    except DriveError as exc:
        raise HTTPException(502, str(exc)) from exc
    return {"refreshed": True}


@router.get("/links")
def links(conn: Reader, type: Literal["anyone", "domain"] = "anyone", role: Role | None = None,
          owned_only: bool = False, kept: bool | None = None, search: Search = "", limit: Limit = 50, offset: Offset = 0) -> dict[str, Any]:
    return queries.shares(conn, types=[type], role=role, owned_only=owned_only, kept=kept, text=search, limit=limit, offset=offset)


@router.get("/public-folders")
def public_folders(conn: Reader, owned_only: bool = False, search: Search = "", limit: Limit = 50, offset: Offset = 0) -> dict[str, Any]:
    return queries.public_folders(conn, owned_only=owned_only, text=search, limit=limit, offset=offset)


@router.get("/own-copies")
def own_copies(conn: Reader, search: str = "", state: Literal["left", "kept"] | None = None, limit: Limit = 50, offset: Offset = 0) -> dict[str, Any]:
    return queries.own_copies(conn, search, state, limit=limit, offset=offset)


@router.get("/notices")
def notices(conn: Reader, limit: Limit = 50, offset: Offset = 0) -> dict[str, Any]:
    return queries.notices(conn, limit=limit, offset=offset)


@router.delete("/notices", status_code=204)
def clear_notices(slug: Slug, up_to: str) -> None:
    """Clear what was on screen. Anything a later sync found stays."""
    with writer(slug) as conn:
        conn.execute("DELETE FROM notices WHERE found_at <= ?", (up_to,))


class Kept(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=5000)
    kept: bool


@router.post("/public-on-purpose", status_code=204)
def keep_public(body: Kept, slug: Slug) -> None:
    """A local note that link changes leave these alone. It doesn't share anything."""
    with writer(slug) as conn:
        for file_id in body.ids:
            if not body.kept:
                conn.execute("DELETE FROM kept_public WHERE file_id = ?", (file_id,))
            elif conn.execute("SELECT 1 FROM files WHERE id = ?", (file_id,)).fetchone():
                conn.execute("INSERT OR IGNORE INTO kept_public (file_id, created_at) VALUES (?, ?)", (file_id, now_utc()))
            else:
                raise HTTPException(404, "This file is not in the last sync.")


class Finished(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=5000)
    finished: bool


@router.post("/finished", status_code=204)
def mark_finished(body: Finished, slug: Slug) -> None:
    """A local note that these are probably no longer needed. It deletes, moves and shares nothing."""
    with writer(slug) as conn:
        if not body.finished:
            conn.executemany("DELETE FROM finished WHERE file_id = ?", [(file_id,) for file_id in body.ids])
            return
        there = {row[0] for row in conn.execute("SELECT id FROM files WHERE id IN (SELECT value FROM json_each(?))", (json.dumps(body.ids),))}
        if there != set(body.ids):
            raise HTTPException(404, "Some of these are not in the last sync.")
        conn.executemany("INSERT OR IGNORE INTO finished (file_id, created_at) VALUES (?, ?)", [(file_id, now_utc()) for file_id in body.ids])


@router.get("/finished")
def finished(conn: Reader, search: Search = "") -> dict[str, Any]:
    return marks.finished(conn, queries.matching(conn, search), todo.FAMILY)


class Items(BaseModel):
    ids: list[str] = Field(max_length=1000)


@router.post("/marks")
def item_marks(body: Items, conn: Reader) -> dict[str, dict[str, Any]]:
    """What to warn about on each row. Only reads, but the list of rows is too long for an address."""
    return marks.describe(conn, body.ids)


class Ticked(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=5000)


@router.post("/files/people")
def files_people(body: Ticked, conn: Reader) -> dict[str, Any]:
    """Who can open these, to choose from before a change is previewed. Only reads, but the list of files is too long for an address."""
    return remediation.who_has_access(conn, body.ids)


@router.get("/shares")
def shares(conn: Reader, email: str | None = None, emails: Annotated[str, Query(max_length=20000)] = "", domain: str | None = None, external_only: bool = False,
           owned_only: bool = False, limit: Limit = 50, offset: Offset = 0) -> dict[str, Any]:
    types = ["user", "group", "domain"] if email or emails or domain or external_only else ["anyone", "user", "group", "domain"]
    return queries.shares(conn, types=types, email=email, emails=emails.split(",") if emails else None, domain=domain, external_only=external_only,
                          owned_only=owned_only, limit=limit, offset=offset)
