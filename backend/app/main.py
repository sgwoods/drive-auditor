"""The local web service. It listens on 127.0.0.1 only and needs a key made fresh for each run."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from . import asks, auth, backup, config, db, dropbox_client, login as login_start, remediation, search, secret_store, sync, tasks
from .access import COOKIE, Access
from .routers import asks as ask_files, collections, dates, dropbox, files, folder_names, jobs, login, loose, old_accounts, people, plans, private_words, profiles, todo

HOST = "127.0.0.1"
PORT = 8765
STATIC = Path(__file__).resolve().parents[1] / "static"
LOCAL_NAMES = {"127.0.0.1", "localhost"}
HEADERS = {
    # Google's previews load in the browser, never through this service.
    "Content-Security-Policy": "default-src 'self'; frame-src https://drive.google.com https://docs.google.com; style-src 'self' 'unsafe-inline'; img-src 'self' data:;"
                               " object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Cross-Origin-Resource-Policy": "same-origin",
}
STATUS = {
    remediation.JobNotFound: 404, remediation.JobError: 409, backup.BackupError: 409, asks.AskError: 409, login_start.LoginError: 409, auth.ProfileNotFound: 404, auth.AuthError: 400, config.ConfigError: 400, search.SearchError: 422,
    dropbox_client.DropboxError: 409, db.DatabaseError: 409, sync.SyncError: 409, tasks.Busy: 409, secret_store.SecretStoreError: 503,
}


def _host_name(value: str) -> str | None:
    try:
        return urlsplit(f"//{value}").hostname
    except ValueError:
        return None


def is_local_request(request: Request) -> bool:
    """Refuse other web sites, including ones that point their own name at this computer."""
    host = request.headers.get("host", "")
    if _host_name(host) not in LOCAL_NAMES:
        return False
    origin = request.headers.get("origin")
    if origin is not None and origin != f"http://{host}":
        return False
    return request.headers.get("sec-fetch-site", "none") in ("same-origin", "none") or (
        request.method == "GET" and not request.url.path.startswith("/api/"))


def create_app(access: Access) -> FastAPI:
    app = FastAPI(title="Drive Auditor", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.tasks = tasks.TaskRunner()
    app.state.dropbox = dropbox_client.SignIns()

    @app.middleware("http")
    async def protect(request: Request, call_next) -> Response:
        if not is_local_request(request):
            return PlainTextResponse("Open Drive Auditor at http://127.0.0.1:8765", status_code=403)
        if request.url.path.startswith("/api/") and not access.allows(request.cookies.get(COOKIE)):
            return JSONResponse({"detail": "This browser isn't connected to Drive Auditor yet. Open the link shown in the"
                                           " terminal window where it's running, or run: make restart"}, status_code=401)
        response = await call_next(request)
        response.headers.update(HEADERS)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        else:
            response.headers["Cache-Control"] = "no-cache"  # Check for a newer build on every load.
        return response

    async def plain_error(request: Request, exc: Exception) -> JSONResponse:
        code = next(code for kind, code in STATUS.items() if isinstance(exc, kind))
        return JSONResponse({"detail": str(exc)}, status_code=code)

    async def locked(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse({"detail": "The local database is busy. Try again in a moment."}, status_code=503)

    async def busy(request: Request, exc: Exception) -> JSONResponse:
        """Say what is really running, so the page can wait for it."""
        slug = request.query_params.get("profile") or request.headers.get("x-profile-slug") or ""
        task = app.state.tasks.latest(slug)
        running = task is not None and task.status == "running"
        if isinstance(exc, tasks.Busy) and not running:
            return JSONResponse({"detail": str(exc)}, status_code=409)  # Such as a restart that is about to happen.
        return JSONResponse({"detail": f"{tasks.describe(task)} Try again when it ends.", "busy": tasks.describe(task)}, status_code=409)

    for kind in STATUS:
        app.add_exception_handler(kind, plain_error)
    app.add_exception_handler(sqlite3.OperationalError, locked)
    app.add_exception_handler(sync.Locked, busy)
    app.add_exception_handler(tasks.Busy, busy)

    @app.get("/open")
    def open_page(key: str = "") -> Response:
        if not access.redeem(key):
            return PlainTextResponse("This link has been used or is from an earlier run. Open the newest link shown in the terminal"
                                     " window where Drive Auditor is running, or run: make restart", status_code=403)
        response = RedirectResponse("/", status_code=303)
        response.set_cookie(COOKIE, access.session, httponly=True, samesite="strict")
        return response

    for module in (profiles, dates, dropbox, files, folder_names, people, collections, ask_files, jobs, login, loose, old_accounts, plans, private_words, todo):
        app.include_router(module.router)
    if (STATIC / "index.html").exists():
        app.mount("/", StaticFiles(directory=STATIC, html=True))
    else:
        @app.get("/")
        def not_built() -> PlainTextResponse:
            return PlainTextResponse("The web page isn't built yet. Run: make build", status_code=503)
    return app
