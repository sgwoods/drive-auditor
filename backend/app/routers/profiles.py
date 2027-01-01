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

from .. import auth, backup, config, db, secret_store
from ..deps import Slug, prepare
from ..tasks import TaskRunner

router = APIRouter(prefix="/api")


class SignIn(BaseModel):
    slug: str
    label: str | None = None
    changes: bool | None = None  # Ask Google for access that can change sharing.


def _runner(request: Request) -> TaskRunner:
    return request.app.state.tasks


def _describe(meta: dict[str, Any], runner: TaskRunner) -> dict[str, Any]:
    slug = meta["slug"]
    task = runner.latest(slug)
    can_change, saved = False, {"ready": False, "folder": "", "last_at": None}
    try:
        status = "signed_in" if secret_store.get_token(slug) else "sign_in_needed"
        can_change, saved = auth.allows_changes(slug), backup.status(slug)
    except secret_store.SecretStoreError:
        status = "keychain_unavailable"
    if task and task.needs_sign_in:
        status = "sign_in_needed"
    synced = paused = None
    if config.db_path(slug).exists():
        prepare(slug)
        conn = db.connect_readonly(config.db_path(slug))
        try:
            row = conn.execute("SELECT last_full_sync_at, last_incremental_sync_at FROM sync_state").fetchone()
            synced = max(filter(None, row), default=None) if row else None
            waiting = conn.execute("SELECT id FROM jobs WHERE status = 'paused' ORDER BY started_at DESC").fetchone()
            paused = waiting[0] if waiting else None
        finally:
            conn.close()
    return {**meta, "auth_status": status, "last_sync_at": synced,
            "can_change": can_change, "backup": saved, "paused_job": paused, "daily_sync": config.load_settings().daily_sync,
            "daily_problem": task.message if task and task.automatic and task.status == "failed" and not task.needs_sign_in else None,
            "task": asdict(task) if task and task.status == "running" else None}


@router.get("/profiles")
def profiles(request: Request) -> list[dict[str, Any]]:
    return [_describe(meta, _runner(request)) for meta in auth.list_profiles()]


@router.post("/profiles/auth", status_code=202)
def sign_in(body: SignIn, request: Request) -> dict[str, str]:
    config.validate_slug(body.slug)
    return {"task_id": _runner(request).start_sign_in(body.slug, body.label, body.changes).id}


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
            now = asdict(task)
            current = json.dumps(now)
            if current != previous:
                yield f"data: {current}\n\n"
                previous = current
            if now["status"] != "running":  # What was sent, because the task may have ended since.
                return
            await asyncio.sleep(0.3)

    return StreamingResponse(events(), media_type="text/event-stream")
