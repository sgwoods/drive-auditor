"""Long-running work: sync and sign-in. One at a time for each profile."""

from __future__ import annotations

import logging
import threading
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

from . import auth, config, db, secret_store, sync
from .drive_client import DriveClient, DriveError, ReauthRequired

log = logging.getLogger(__name__)
EXPECTED = (auth.AuthError, config.ConfigError, db.DatabaseError, DriveError, ReauthRequired,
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
    message: str = ""
    needs_sign_in: bool = False
    result: dict[str, Any] | None = None


def run_sync(slug: str, mode: str, progress: sync.Progress = lambda stage, count: None) -> sync.SyncResult:
    settings = config.load_settings()
    credentials = auth.load_credentials(slug)
    token_before = credentials.token
    client = DriveClient(credentials, settings.read_requests_per_second)
    conn = db.connect(config.db_path(slug))
    try:
        if mode == "full":
            return sync.full_sync(conn, client, settings, progress)
        return sync.incremental_sync(conn, client, settings)
    finally:
        conn.close()
        if credentials.token != token_before:
            auth.save_credentials(slug, credentials)


class TaskRunner:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tasks: dict[str, Task] = {}
        self._latest: dict[str, str] = {}

    def get(self, task_id: str) -> Task | None:
        return self._tasks.get(task_id)

    def latest(self, profile: str) -> Task | None:
        return self._tasks.get(self._latest.get(profile, ""))

    def start_sync(self, profile: str, mode: str) -> Task:
        def work(task: Task) -> dict[str, Any]:
            def progress(stage: str, count: int) -> None:
                task.stage, task.count = stage, count
            return asdict(run_sync(profile, mode, progress))
        return self._start(f"sync_{mode}", profile, work)

    def start_sign_in(self, profile: str, label: str | None) -> Task:
        return self._start("sign_in", profile, lambda task: {"email": auth.sign_in(profile, label)["email"]})

    def _start(self, kind: str, profile: str, work: Callable[[Task], dict[str, Any]]) -> Task:
        with self._lock:
            current = self.latest(profile)
            if current and current.status == "running":
                raise Busy("This account is already syncing or signing in.")
            if current:
                del self._tasks[current.id]
            task = Task(kind, profile)
            self._tasks[task.id] = task
            self._latest[profile] = task.id
        threading.Thread(target=self._run, args=(task, work), daemon=True).start()
        return task

    @staticmethod
    def _run(task: Task, work: Callable[[Task], dict[str, Any]]) -> None:
        try:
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
