"""The Dropbox check. It reads Dropbox and changes nothing there."""

from __future__ import annotations

import re
from dataclasses import asdict
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse, RedirectResponse, Response
from pydantic import BaseModel

from .. import config, db, dropbox_check, secret_store
from ..deps import Slug, prepare
from ..dropbox_client import RETURN_TO, DropboxError, DropboxSignIn

router = APIRouter()
APP_KEY = re.compile(r"[a-z0-9]{8,40}")
PAGE = 50


class AppKey(BaseModel):
    app_key: str


class Check(BaseModel):
    every_item: bool = False


def _drive_trust(slug: str) -> dict[tuple[str, str], str]:
    if not config.db_path(slug).exists():
        return {}
    prepare(slug)
    conn = db.connect_readonly(config.db_path(slug))
    try:
        return dropbox_check.trust_from(conn)
    finally:
        conn.close()


def _key(slug: str) -> str:
    return f"dropbox/{slug}"


@router.get("/api/dropbox")
def overview(request: Request, slug: Slug) -> dict[str, Any]:
    trust, found = _drive_trust(slug), []
    for meta in dropbox_check.accounts():
        task = request.app.state.tasks.latest(_key(meta["slug"]))
        conn = dropbox_check.connect(meta["slug"])
        try:
            totals = dropbox_check.summary(conn, dropbox_check.places(conn, meta["email"], trust))
        finally:
            conn.close()
        signed_in = secret_store.get_dropbox(meta["slug"]) is not None and not (task and task.needs_sign_in)
        found.append({**meta, "signed_in": signed_in, "summary": totals, "task": asdict(task) if task else None})
    return {"app_key": secret_store.get_dropbox_app(), "return_to": RETURN_TO, "accounts": found}


@router.put("/api/dropbox/app")
def save_app(body: AppKey) -> dict[str, bool]:
    key = body.app_key.strip()
    if not APP_KEY.fullmatch(key):
        raise HTTPException(422, "That doesn't look like an app key. It's about 15 small letters and digits, next to App key on the Settings tab.")
    secret_store.set_dropbox_app(key)
    return {"saved": True}


@router.get("/api/dropbox/sign-in")
def sign_in(request: Request) -> Response:
    key = secret_store.get_dropbox_app()
    if key is None:
        raise HTTPException(409, "Save the app key first.")
    return RedirectResponse(request.app.state.dropbox.begin(key), status_code=303)


@router.get("/dropbox/done")
def signed_in(request: Request, state: str = "", code: str = "", error: str = "") -> Response:
    """Where Dropbox sends the browser back. Only a sign-in started from the page, moments ago, is accepted."""
    started = request.app.state.dropbox.take(state)
    if started is None:
        return PlainTextResponse("This sign-in has already been used or took too long. Go back to Drive Auditor and choose Sign in to Dropbox again.", status_code=403)
    if error or not code:
        return PlainTextResponse("Dropbox wasn't connected, and nothing was saved. Go back to Drive Auditor to try again.")
    try:
        dropbox_check.add_account(*started, code)
    except (DropboxError, DropboxSignIn, secret_store.SecretStoreError) as exc:
        return PlainTextResponse(f"Dropbox wasn't connected. {exc}", status_code=400)
    return PlainTextResponse("Dropbox is connected, for reading only. Close this tab and go back to Drive Auditor.")


@router.post("/api/dropbox/{account}/check", status_code=202)
def check(account: str, body: Check, request: Request) -> dict[str, str]:
    dropbox_check.get(account)
    return {"task_id": request.app.state.tasks.start_dropbox(account, body.every_item).id}


@router.post("/api/dropbox/{account}/stop")
def stop(account: str, request: Request) -> dict[str, bool]:
    task = request.app.state.tasks.latest(_key(account))
    if task and task.status == "running":
        task.stop = "cancelled"
    return {"stopping": bool(task and task.status == "running")}


@router.delete("/api/dropbox/{account}")
def forget(account: str, request: Request) -> dict[str, bool]:
    task = request.app.state.tasks.latest(_key(account))
    if task and task.status == "running":
        raise HTTPException(409, "Stop the check first.")
    dropbox_check.forget(account)
    return {"forgotten": True}


def _matches(place: dict[str, Any], search: str, who: str) -> bool:
    if who and not any(who == (person["email"] or f"{person['kind']} {person['name']}") for person in place["people"]):
        return False
    words = search.casefold().split()
    text = " ".join([place["name"], place["path"] or "", *place["owners"], *(f"{person['name'] or ''} {person['email'] or ''}" for person in place["people"])]).casefold()
    return all(word in text for word in words)


@router.get("/api/dropbox/{account}/places")
def places(account: str, slug: Slug, kind: Literal["all", "open", "mine", "theirs"] = "all", search: str = "", who: str = "", offset: int = 0) -> dict[str, Any]:
    meta = dropbox_check.get(account)
    conn = dropbox_check.connect(account)
    try:
        found = dropbox_check.places(conn, meta["email"], _drive_trust(slug))
    finally:
        conn.close()
    wanted = {"all": lambda place: True, "open": dropbox_check.is_open, "mine": lambda place: place["shared"] and place["mine"],
              "theirs": lambda place: place["shared"] and not place["mine"]}[kind]
    found = [place for place in found if wanted(place) and _matches(place, search, who)]
    return {"total": len(found), "items": found[max(offset, 0):max(offset, 0) + PAGE]}


@router.get("/api/dropbox/{account}/people")
def people(account: str, slug: Slug, search: str = "", offset: int = 0) -> dict[str, Any]:
    meta = dropbox_check.get(account)
    conn = dropbox_check.connect(account)
    try:
        found = dropbox_check.everyone(dropbox_check.places(conn, meta["email"], _drive_trust(slug)))
    finally:
        conn.close()
    found = [person for person in found if all(word in f"{person['name'] or ''} {person['email'] or ''}".casefold() for word in search.casefold().split())]
    return {"total": len(found), "items": found[max(offset, 0):max(offset, 0) + PAGE]}
