"""Overview, folders, files and links."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Path, Query

from .. import collections, queries
from ..deps import Reader

router = APIRouter(prefix="/api")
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
          search: Annotated[str, Query(max_length=500)] = "",
          risk_min: Annotated[int, Query(ge=0, le=100)] = 0, anyone_only: bool = False, owned_only: bool = False,
          external_only: bool = False, email: str | None = None, domain: str | None = None,
          source_id: str | None = None, permission_id: str | None = None, collection: int | None = None,
          sort: Literal["name", "risk", "modified", "path", "size", "owner", "people"] = "risk", descending: bool = True,
          limit: Limit = 50, offset: Offset = 0) -> dict[str, Any]:
    filters = dict(parent_id=parent_id, under=under, text=search, risk_min=risk_min,
                   anyone_only=anyone_only, owned_only=owned_only, external_only=external_only,
                   email=email, domain=domain, source_id=source_id, permission_id=permission_id,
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


@router.get("/links")
def links(conn: Reader, type: Literal["anyone", "domain"] = "anyone", role: Role | None = None,
          owned_only: bool = False, limit: Limit = 50, offset: Offset = 0) -> dict[str, Any]:
    return queries.shares(conn, types=[type], role=role, owned_only=owned_only, limit=limit, offset=offset)


@router.get("/shares")
def shares(conn: Reader, email: str | None = None, domain: str | None = None, external_only: bool = False,
           owned_only: bool = False, limit: Limit = 50, offset: Offset = 0) -> dict[str, Any]:
    types = ["user", "group", "domain"] if email or domain or external_only else ["anyone", "user", "group", "domain"]
    return queries.shares(conn, types=types, email=email, domain=domain, external_only=external_only,
                          owned_only=owned_only, limit=limit, offset=offset)
