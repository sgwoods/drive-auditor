"""Changes to sharing, and own copies: plan, confirm, follow, and look back.

Planning only reads the local database. Drive is changed by /execute and /resume, and only for a plan the owner has seen.
"""

from __future__ import annotations

import csv
import io
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .. import auth, backup, moves, remediation, secret_store, sync, tasks
from ..deps import Reader, Slug, writer
from ..drive_client import DriveError, ReauthRequired
from ..remediation import JobError

router = APIRouter(prefix="/api")
LOG_COLUMNS = ("timestamp", "action", "status", "file_name", "file_path", "target_type", "target_email", "old_role", "new_role",
               "error_message", "file_id", "permission_id", "job_id")


class Plan(BaseModel):
    action: Literal["remove", "change_role", "copy", "leave", "copy_leave", "abandon", "add_me", "move", "gather", "file_group", "move_back", "rename", "rename_back", "restore_dates"]
    new_role: Literal["reader", "commenter"] | None = None
    link: bool = False
    emails: list[str] = Field(default=[], max_length=200)
    domain: str | None = None
    permission_id: str | None = None
    file_ids: list[str] | None = Field(default=None, max_length=5000)
    group: str | None = Field(default=None, max_length=40)
    owned_only: bool = False
    reach: bool = False
    skip_owners: list[str] = Field(default=[], max_length=200)
    to_folder: str | None = Field(default=None, max_length=200)
    to_new: str | None = Field(default=None, max_length=100)
    end_hidden: bool = False
    keep: dict[Annotated[str, Field(max_length=200)], Literal["reader", "writer"]] | None = Field(default=None, max_length=1000)
    any_date: bool = False
    guesses: bool = False
    undo_job: str | None = Field(default=None, max_length=40)
    names: dict[str, Annotated[str, Field(max_length=200)]] | None = Field(default=None, max_length=500)
    others_reason: Literal["personal", "family", "direct"] | None = None


class Confirm(BaseModel):
    total: int  # The number of items on the preview, so only what was shown can be confirmed.


@router.post("/jobs/plan", status_code=201)
def plan(body: Plan, slug: Slug, request: Request) -> dict[str, Any]:
    task = request.app.state.tasks.latest(slug)
    if task and task.status == "running" and task.kind.startswith("sync"):
        raise sync.Locked("A sync is running.")  # It holds the database to the end, and what it finds could change the preview.
    with writer(slug, locked=False) as conn:
        wanted = remediation.Request(**body.model_dump())
        looked = None
        if wanted.action in ("move", "file_group"):
            # Loose files that others can open. Every other move shows the same whatever Drive would say.
            ask = (wanted.file_ids or []) if wanted.action == "move" and wanted.end_hidden else moves.maybe_hidden(conn, wanted.file_ids or [])
            if wanted.end_hidden and len(ask) > remediation.LOOK_MOVES:
                raise JobError(f"Choose up to {remediation.LOOK_MOVES} files that other people can open at a time, because Drive is asked about each one first.")
            if ask and (wanted.end_hidden or wanted.action == "move" and len(ask) <= remediation.LOOK_MOVES):
                try:
                    looked = tasks.look(slug, [], ask)
                except (ReauthRequired, auth.AuthError, secret_store.SecretStoreError, DriveError, JobError) as exc:
                    if wanted.end_hidden:
                        if isinstance(exc, (ReauthRequired, auth.AuthError)):
                            raise JobError("Sign in to Google again first. Drive has to be asked who can open these files.") from exc
                        raise
                    # Without an answer they're left where they are, and the preview says so.
        job_id = remediation.plan(conn, wanted, looked)
        unsure = remediation.unsure_places(conn, job_id)
        if unsure:
            try:
                if tasks.look(slug, unsure):
                    job_id = remediation.plan(conn, wanted)
            except (DriveError, ReauthRequired, auth.AuthError, secret_store.SecretStoreError):
                pass  # Signed out or offline. The run itself looks at every place again.
        return remediation.describe(conn, remediation.get_job(conn, job_id))


@router.get("/jobs")
def jobs(conn: Reader) -> list[dict[str, Any]]:
    return [remediation.summary(row) for row in conn.execute(
        "SELECT * FROM jobs WHERE status != 'dry_run' ORDER BY created_at DESC LIMIT 200")]


@router.get("/jobs/{job_id}")
def job(job_id: str, conn: Reader) -> dict[str, Any]:
    return remediation.describe(conn, remediation.get_job(conn, job_id))


def _start(request: Request, slug: str, job_id: str) -> dict[str, str]:
    if not auth.allows_changes(slug):
        raise JobError("Allow changes for this account first.")
    if not backup.status(slug)["ready"]:
        raise JobError("Set up backups first.")
    return {"task_id": request.app.state.tasks.start_job(slug, job_id).id}


@router.post("/jobs/{job_id}/execute", status_code=202)
def execute(job_id: str, body: Confirm, slug: Slug, conn: Reader, request: Request) -> dict[str, str]:
    found = remediation.get_job(conn, job_id)
    if found["status"] != "dry_run":
        raise JobError("This has already been started. See History.")
    if body.total != found["actionable_items"] or not body.total:
        raise JobError("The preview doesn't match what would change. Open it again.")
    return _start(request, slug, job_id)


@router.post("/jobs/{job_id}/resume", status_code=202)
def resume(job_id: str, slug: Slug, conn: Reader, request: Request) -> dict[str, str]:
    if remediation.get_job(conn, job_id)["status"] != "paused":
        raise JobError("Only a paused change can be continued.")
    return _start(request, slug, job_id)


@router.post("/jobs/{job_id}/pause", status_code=204)
def pause(job_id: str, slug: Slug, request: Request) -> None:
    if not request.app.state.tasks.stop_job(slug, job_id, "paused"):
        raise JobError("This isn't running.")


@router.post("/jobs/{job_id}/cancel", status_code=204)
def cancel(job_id: str, slug: Slug, request: Request) -> None:
    if request.app.state.tasks.stop_job(slug, job_id, "cancelled"):
        return
    with writer(slug) as conn:
        if remediation.get_job(conn, job_id)["status"] != "paused":
            raise JobError("Only a running or paused change can be stopped.")
        remediation.set_status(conn, job_id, "cancelled")
        remediation.note_unconfirmed(conn, job_id)
        unsure = conn.execute("SELECT 1 FROM job_items WHERE job_id = ? AND status = 'started' AND action IN ('move_file', 'rename_folder')", (job_id,)).fetchone()
    if unsure:
        try:
            tasks.settle(slug)
        except (DriveError, auth.AuthError, secret_store.SecretStoreError, sync.SyncError):
            pass  # The next sync asks again.


def _cell(value: Any) -> Any:
    # A spreadsheet would run a file name that starts like a formula.
    return f"'{value}" if isinstance(value, str) and value.startswith(tuple("=+-@\t\r")) else value


@router.get("/audit-log")
def audit_log(conn: Reader, format: Literal["json", "csv"] = "json", job_id: str | None = None,
              limit: Annotated[int, Query(ge=1, le=1000)] = 100, offset: Annotated[int, Query(ge=0)] = 0) -> Any:
    where, values = ("WHERE job_id = ?", [job_id]) if job_id else ("", [])
    rows = f"SELECT {', '.join(LOG_COLUMNS)} FROM audit_log {where} ORDER BY id DESC"
    if format == "csv":
        text = io.StringIO()
        out = csv.writer(text)
        out.writerow(LOG_COLUMNS)
        out.writerows([_cell(value) for value in row] for row in conn.execute(rows, values))
        return Response("\ufeff" + text.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="drive-auditor-history.csv"'})
    total = conn.execute(f"SELECT COUNT(*) FROM audit_log {where}", values).fetchone()[0]
    return {"total": total, "items": [dict(row) for row in conn.execute(f"{rows} LIMIT ? OFFSET ?", (*values, limit, offset))]}
