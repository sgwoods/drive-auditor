"""Long-running work: sync and sign-in. One at a time for each profile."""

from __future__ import annotations

import logging
import os
import threading
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

from . import auth, backup, config, date_repair, db, dropbox_check, moves, remediation, secret_store, sync
from .locks import hold
from .drive_client import DriveChanger, DriveClient, DriveError, ReauthRequired
from .dropbox_client import DropboxError

log = logging.getLogger(__name__)
EXPECTED = (auth.AuthError, backup.BackupError, config.ConfigError, db.DatabaseError, DriveError, DropboxError, ReauthRequired, remediation.JobError,
            secret_store.SecretStoreError, sync.SyncError)


class Busy(Exception):
    """This profile already has work running."""


@dataclass
class Task:
    kind: str
    profile: str
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    status: str = "running"  # running | completed | failed
    stage: str = ""
    count: int = 0
    total: int = 0
    job_id: str | None = None
    stop: str | None = None  # paused | cancelled, once the owner asks
    message: str = ""
    needs_sign_in: bool = False
    automatic: bool = False  # Started by the daily sync, not by the owner.
    result: dict[str, Any] | None = None


def describe(task: Task | None) -> str:
    """What is keeping an account busy, and how far it has got."""
    if task is None or task.status != "running":
        return "Drive Auditor is finishing something else in this account."
    if task.kind == "sign_in":
        return "A sign-in is waiting for you in another browser tab."
    if task.kind == "job":
        return f"A change to Drive is running, with {task.count:,} of {task.total:,} done." if task.total else "A change to Drive is starting."
    if task.kind == "dates":
        return "Drive Auditor is looking for old modified dates."
    what = "The daily sync, which starts by itself, is running" if task.automatic else "A full sync is running" if task.kind == "sync_full" else "A sync is running"
    return f"{what}, with {task.count:,} {task.stage or 'files read'} so far." if task.count else f"{what}."


def run_sync(slug: str, mode: str, progress: sync.Progress = lambda stage, count: None) -> sync.SyncResult:
    settings = config.load_settings()
    credentials = auth.load_credentials(slug)
    token_before = credentials.token
    client = DriveClient(credentials, settings.read_requests_per_second)
    conn = db.connect(config.db_path(slug))
    try:
        result = (sync.full_sync if mode == "full" else sync.incremental_sync)(conn, client, settings, progress)
        try:
            remediation.settle(conn, client, settings)
        except Exception as exc:  # The sync is done and saved. The next one asks again.
            log.warning("Couldn't check how a stopped move ended (%s).", type(exc).__name__)
        return result
    finally:
        conn.close()
        if credentials.token != token_before:
            auth.save_credentials(slug, credentials)


def run_job(slug: str, job_id: str, task: Task) -> dict[str, Any]:
    """Back up, then carry out a confirmed job. If the backup fails, nothing in Drive is changed."""
    settings = config.load_settings()
    credentials = auth.load_credentials(slug, changes=True)
    token_before = credentials.token
    client = DriveChanger(credentials, settings.read_requests_per_second, settings.write_requests_per_second)
    conn = db.connect(config.db_path(slug))

    def progress(done: int, total: int) -> None:
        task.count, task.total = done, total
    try:
        task.stage = "Backing up first"
        backup.snapshot(slug, f"pre_{job_id}")
        backup.create(slug)
        if task.stop:
            remediation.set_status(conn, job_id, task.stop)
            return {"status": task.stop}
        remediation.set_status(conn, job_id, "running")
        task.stage = "Changing Drive"
        try:
            return {"status": remediation.execute(conn, client, job_id, settings, lambda: task.stop, progress)}
        except BaseException:
            # Whatever went wrong, and however early, the owner can continue or cancel it.
            if remediation.get_job(conn, job_id)["status"] == "running":
                remediation.set_status(conn, job_id, "paused", "This stopped early. Items already changed are in the history.")
            raise
    finally:
        conn.close()
        if credentials.token != token_before:
            auth.save_credentials(slug, credentials)


def refresh_file(slug: str, file_id: str) -> None:
    """Read one item from Drive again and save it. Reads only."""
    settings = config.load_settings()
    credentials = auth.load_credentials(slug)
    token_before = credentials.token
    conn = db.connect(config.db_path(slug))
    try:
        sync.refresh_one(conn, DriveClient(credentials, settings.read_requests_per_second), settings, file_id)
    finally:
        conn.close()
        if credentials.token != token_before:
            auth.save_credentials(slug, credentials)


def look_for_dates(slug: str, progress: Callable[[int, int], None]) -> None:
    """Find the modified dates that items had before a change altered them. Reads only."""
    settings = config.load_settings()
    credentials = auth.load_credentials(slug)
    token_before = credentials.token
    conn = db.connect(config.db_path(slug))
    try:
        date_repair.look(conn, DriveClient(credentials, settings.read_requests_per_second), config.profile_dir(slug), progress)
    finally:
        conn.close()
        if credentials.token != token_before:
            auth.save_credentials(slug, credentials)


def look(slug: str, places: list[tuple[str, str]], everyone_on: list[str] | None = None) -> bool | moves.Looked:
    """For a preview, ask Drive whether access really starts at these places, or about everyone on some files. Reads only."""
    settings = config.load_settings()
    credentials = auth.load_credentials(slug)
    token_before = credentials.token
    conn = db.connect(config.db_path(slug))
    try:
        client = DriveClient(credentials, settings.read_requests_per_second)
        if everyone_on is not None:
            return remediation.look_at_people(conn, client, everyone_on)
        return remediation.look(conn, client, places)
    finally:
        conn.close()
        if credentials.token != token_before:
            auth.save_credentials(slug, credentials)


def settle(slug: str) -> None:
    """Ask Drive how a move or rename ended that was interrupted and then stopped. Reads only."""
    settings = config.load_settings()
    credentials = auth.load_credentials(slug)
    token_before = credentials.token
    conn = db.connect(config.db_path(slug))
    try:
        remediation.settle(conn, DriveClient(credentials, settings.read_requests_per_second), settings)
    finally:
        conn.close()
        if credentials.token != token_before:
            auth.save_credentials(slug, credentials)


class TaskRunner:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._working: dict[str, threading.Lock] = {}  # Held for each profile while its database follows Drive.
        self._tasks: dict[str, Task] = {}
        self._latest: dict[str, str] = {}

    def get(self, task_id: str) -> Task | None:
        return self._tasks.get(task_id)

    def latest(self, profile: str) -> Task | None:
        return self._tasks.get(self._latest.get(profile, ""))

    def start_sync(self, profile: str, mode: str, automatic: bool = False) -> Task:
        def work(task: Task) -> dict[str, Any]:
            def progress(stage: str, count: int) -> None:
                task.stage, task.count = stage, count
            return asdict(run_sync(profile, mode, progress))
        return self._start(f"sync_{mode}", profile, work, automatic=automatic)

    def refresh_file(self, profile: str, file_id: str) -> None:
        """Quick enough to wait for. Other work that starts meanwhile waits its turn."""
        with self._lock:
            current = self.latest(profile)
            if current and current.status == "running":
                raise Busy("This account is busy with a sync, a sign-in or a change. Try again when it ends.")
            working = self._working.setdefault(profile, threading.Lock())
        lock = hold(shared=True)
        if lock is None:
            raise Busy("Drive Auditor is about to restart. Try again in a moment.")
        try:
            with working:
                refresh_file(profile, file_id)
        finally:
            os.close(lock)

    def start_sign_in(self, profile: str, label: str | None, changes: bool | None = None) -> Task:
        return self._start("sign_in", profile, lambda task: {"email": auth.sign_in(profile, label, changes)["email"]})

    def start_dates(self, profile: str) -> Task:
        def work(task: Task) -> dict[str, Any]:
            def progress(done: int, total: int) -> None:
                task.stage, task.count, task.total = "files asked about", done, total
            look_for_dates(profile, progress)
            return {}
        return self._start("dates", profile, work)

    def start_dropbox(self, account: str, every_item: bool) -> Task:
        def work(task: Task) -> dict[str, Any]:
            def progress(stage: str, count: int, total: int) -> None:
                task.stage, task.count, task.total = stage, count, total
            return dropbox_check.run(account, every_item, progress, lambda: task.stop is not None)
        return self._start("dropbox", f"dropbox/{account}", work)

    def start_job(self, profile: str, job_id: str) -> Task:
        return self._start("job", profile, lambda task: run_job(profile, job_id, task), job_id)

    def stop_job(self, profile: str, job_id: str, how: str) -> bool:
        """Ask a running job to stop after the item it is on. False when it isn't running."""
        task = self.latest(profile)
        if not task or task.job_id != job_id or task.status != "running":
            return False
        task.stop = how
        return True

    def _start(self, kind: str, profile: str, work: Callable[[Task], dict[str, Any]],
               job_id: str | None = None, automatic: bool = False) -> Task:
        with self._lock:
            current = self.latest(profile)
            if current and current.status == "running":
                raise Busy("This account is already busy with a sync, a sign-in or a change. Try again when it ends.")
            lock = hold(shared=True)
            if lock is None:
                raise Busy("Drive Auditor is about to restart. Try again in a moment.")
            if current:
                del self._tasks[current.id]
            task = Task(kind, profile, job_id=job_id, automatic=automatic)
            self._tasks[task.id] = task
            self._latest[profile] = task.id
            working = self._working.setdefault(profile, threading.Lock())
        threading.Thread(target=self._run, args=(task, work, lock, working), daemon=True).start()
        return task

    @staticmethod
    def _run(task: Task, work: Callable[[Task], dict[str, Any]], lock: int, working: threading.Lock) -> None:
        try:
            with working:
                task.result = work(task)
            task.status = "completed"
        except EXPECTED as exc:
            task.message = str(exc)
            task.needs_sign_in = isinstance(exc, ReauthRequired)
            task.status = "failed"
        except Exception as exc:  # A thread must always end with a visible status.
            log.error("Unexpected %s in %s", type(exc).__name__, task.kind)
            task.message = f"Something unexpected went wrong ({type(exc).__name__})."
            task.status = "failed"
        finally:
            os.close(lock)
