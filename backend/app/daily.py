"""One read-only sync a day for each account, while Drive Auditor is running."""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone

from . import auth, config, db, secret_store
from .tasks import EXPECTED, Busy, TaskRunner

log = logging.getLogger(__name__)
EVERY = timedelta(days=1)
RETRY = timedelta(hours=6)  # After a sync that failed, for example because the sign-in has ended or there is no internet.
LOOK = 600  # Seconds between looks at the clock. Short, because a Mac that sleeps stops counting.


class DailySync:
    def __init__(self, runner: TaskRunner) -> None:
        self._runner = runner
        self._tried: dict[str, datetime] = {}

    def start(self) -> None:
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self) -> None:
        wait = threading.Event()
        while not wait.wait(LOOK if self._tried else 60):
            try:
                self.check(datetime.now(timezone.utc))
            except Exception as exc:  # Never let one bad look end the daily sync, or the page.
                log.error("The daily sync couldn't be checked: %s", type(exc).__name__)

    def check(self, now: datetime) -> list[str]:
        """Start a sync for every account that is due, and return their names."""
        if not config.load_settings().daily_sync:
            return []
        started = []
        for meta in auth.list_profiles():
            slug = meta["slug"]
            try:
                if self._due(slug, now) and secret_store.get_token(slug):
                    self._runner.start_sync(slug, "incremental", automatic=True)
                    self._tried[slug] = now
                    started.append(slug)
            except Busy:
                continue  # It looks again in a few minutes.
            except EXPECTED:
                self._tried[slug] = now
        return started

    def _due(self, slug: str, now: datetime) -> bool:
        if slug in self._tried and now - self._tried[slug] < RETRY:
            return False
        if not config.db_path(slug).exists():
            return False
        conn = db.connect_readonly(config.db_path(slug))
        try:
            row = conn.execute("SELECT last_full_sync_at, last_incremental_sync_at FROM sync_state").fetchone()
        finally:
            conn.close()
        # The first sync is always the owner's own choice.
        return bool(row and row[0]) and now - datetime.fromisoformat(max(filter(None, row))) >= EVERY
