"""Keeps the date an item was last modified when its sharing changes. Google can set that date to the day of the change.

The date is read just before each change and saved with the run. It goes back only if the change itself altered it, by Google's clock.
A later date may be somebody's edit, so it always stays. Only remediation.py and moves.py use this.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from typing import Any

from . import copies
from .drive_client import DriveError

STOPS = {"rateLimitExceeded", "userRateLimitExceeded", "dailyLimitExceeded", "sharingRateLimitExceeded"}  # Google asks to wait.
UNREAD = "This change wasn't made, because the item's modified date couldn't be read first, so it couldn't be kept."

Window = tuple[str, str] | list[str] | None  # Between which times the change happened. Nothing when that isn't clear.


def _inside(date: str, window: Window) -> bool:
    return bool(window) and copies._moment(window[0]) <= copies._moment(date) <= copies._moment(window[1])  # type: ignore[index]


def put_back(client: Any, file_id: str, old: str, window: Window, reading: bool = False) -> tuple[str, str]:
    """How it ended (same, back, newer or failed), and what the owner should know. With `reading`, nothing in Drive is changed."""
    try:
        now = client.move_details(file_id).get("modifiedTime")
        if not now or copies._moment(now) == copies._moment(old):
            return "same", ""
        if not _inside(now, window):
            return "newer", f"Its modified date is newer than before this change, and that may be a real edit, so it was left alone. Before, it was {old[:10]}. "
        if not reading and copies._moment(client.keep_date(file_id, old)) == copies._moment(old):
            return "back", ""
    except DriveError:
        pass  # The change itself is done either way.
    return "failed", f"Its modified date in Drive may show the day of this change. It was {old[:10]}. "


class Unread(Exception):
    """The date couldn't be read, so a change could lose it."""


class Keeper:
    """The dates of one run's sharing changes."""

    def __init__(self, conn: sqlite3.Connection, client: Any, any_date: bool = False):
        self._conn, self._client = conn, client
        self._any_date = any_date  # The owner chose to change these although their dates may be lost.

    def before(self, item: sqlite3.Row) -> None:
        """Save the date an item has now. Without it there would be nothing to put back, so then the owner decides whether to go on."""
        try:
            old = self._client.move_details(item["file_id"]).get("modifiedTime")
        except DriveError as exc:
            if exc.status is None or exc.status == 429 or exc.reasons & STOPS:
                raise  # Offline, or asked to wait. The run pauses, and nothing has changed here.
            old = None
        if not old:
            if self._any_date:
                return
            raise Unread
        for past in self._conn.execute("SELECT modified, span FROM kept_dates WHERE file_id = ? AND state = 'failed' ORDER BY id DESC", (item["file_id"],)):
            if _inside(old, json.loads(past["span"] or "null")):  # An earlier change altered it and it couldn't be put back then.
                old = past["modified"]
                break
        self._conn.execute("INSERT INTO kept_dates (item_id, job_id, file_id, modified) VALUES (?, ?, ?, ?)"
                           " ON CONFLICT (item_id) DO UPDATE SET modified = excluded.modified, span = NULL, state = 'open'",
                           (item["id"], item["job_id"], item["file_id"], old))

    def changed(self, item: sqlite3.Row, window: Window) -> None:
        self._conn.execute("UPDATE kept_dates SET span = ? WHERE item_id = ?", (json.dumps(window), item["id"]))

    def after(self, item: sqlite3.Row) -> None:
        """Put the date back after a change that is already in the history, also one that was interrupted."""
        row = self._conn.execute("SELECT * FROM kept_dates WHERE item_id = ? AND state = 'open'", (item["id"],)).fetchone()
        if row:
            self._settle(row)

    def finish(self, job_id: str, sleep: Callable[[float], None]) -> None:
        """Google may alter a date a moment later, so look once more at the ones that were still the same."""
        rows = self._conn.execute("SELECT k.* FROM kept_dates k JOIN job_items i ON i.id = k.item_id WHERE k.job_id = ? AND k.state IN ('same', 'open') AND k.span IS NOT NULL"
                                  " AND i.status NOT IN ('pending', 'started')", (job_id,)).fetchall()
        if rows:
            sleep(5)
        for row in rows:
            self._settle(row, last=True)

    def _settle(self, row: sqlite3.Row, last: bool = False) -> None:
        state, note = put_back(self._client, row["file_id"], row["modified"], json.loads(row["span"] or "null"))
        self._conn.execute("UPDATE kept_dates SET state = ? WHERE id = ?", ("kept" if last and state == "same" else state, row["id"]))
        if note:
            self._conn.execute("UPDATE job_items SET error_message = TRIM(COALESCE(error_message, '') || ' ' || ?) WHERE id = ?", (note.strip(), row["item_id"]))
