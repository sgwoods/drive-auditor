"""Accounts, sign-in and sync."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from .. import auth, config, db, secret_store
from ..deps import Slug
from ..tasks import TaskRunner

router = APIRouter(prefix="/api")


class SignIn(BaseModel):
    slug: str
    label: str | None = None


def _runner(request: Request) -> TaskRunner:
    return request.app.state.tasks


def _describe(meta: dict[str, Any], runner: TaskRunner) -> dict[str, Any]:
    slug = meta["slug"]
    task = runner.latest(slug)
    try:
        status = "signed_in" if secret_store.get_token(slug) else "sign_in_needed"
    except secret_store.SecretStoreError:
        status = "keychain_unavailable"
    if task and task.needs_sign_in:
        status = "sign_in_needed"
    synced = None
    if config.db_path(slug).exists():
        conn = db.connect_readonly(config.db_path(slug))
        try:
            row = conn.execute("SELECT last_full_sync_at, last_incremental_sync_at FROM sync_state").fetchone()
            synced = max(filter(None, row), default=None) if row else None
        finally:
            conn.close()
    return {**meta, "auth_status": status, "last_sync_at": synced,
            "task": asdict(task) if task and task.status == "running" else None}


@router.get("/profiles")
def profiles(request: Request) -> list[dict[str, Any]]:
    return [_describe(meta, _runner(request)) for meta in auth.list_profiles()]


@router.post("/profiles/auth", status_code=202)
def sign_in(body: SignIn, request: Request) -> dict[str, str]:
    config.validate_slug(body.slug)
    return {"task_id": _runner(request).start_sign_in(body.slug, body.label).id}


@router.post("/sync/{mode}", status_code=202)
def start_sync(mode: str, slug: Slug, request: Request) -> dict[str, str]:
    if mode not in ("full", "incremental"):
        raise HTTPException(404, "Choose a full or an incremental sync.")
    return {"sync_id": _runner(request).start_sync(slug, mode).id}


@router.get("/sync/{sync_id}/stream")
async def stream(sync_id: str, request: Request) -> StreamingResponse:
    task = _runner(request).get(sync_id)
    if task is None:
        raise HTTPException(404, "This sync is no longer known.")

    async def events() -> AsyncIterator[str]:
        previous = None
        while True:
            current = json.dumps(asdict(task))
            if current != previous:
                yield f"data: {current}\n\n"
                previous = current
            if task.status != "running":
                return
            await asyncio.sleep(0.3)

    return StreamingResponse(events(), media_type="text/event-stream")
