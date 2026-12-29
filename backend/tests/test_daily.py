"""The daily sync: once a day, reading only, and quiet when it can't run."""

import os
from datetime import datetime, timedelta, timezone

from app import config, db, secret_store, tasks
from app.daily import DailySync
from app.drive_client import ReauthRequired
from app.locks import hold
from test_api import api, drive, finish  # noqa: F401
from test_sync import home, item, keychain  # noqa: F401

NOW = datetime.now(timezone.utc)


def wait(api):  # noqa: F811
    return finish(api, api.app.state.tasks.latest("me").id)


def test_it_syncs_once_a_day_and_only_reads_changes(api, drive):  # noqa: F811
    daily = DailySync(api.app.state.tasks)
    assert daily.check(NOW + timedelta(hours=23)) == []
    drive.changes = [{"changeType": "file", "fileId": "new", "file": item("new")}]
    assert daily.check(NOW + timedelta(hours=25)) == ["me"]
    task = wait(api)
    assert (task["kind"], task["status"], task["automatic"]) == ("sync_incremental", "completed", True)
    assert daily.check(NOW + timedelta(hours=1)) == []  # It has just synced.


def test_it_can_be_turned_off_and_never_makes_the_first_sync(api):  # noqa: F811
    daily, later = DailySync(api.app.state.tasks), NOW + timedelta(days=3)
    config.save_setting("daily_sync", False)
    assert daily.check(later) == []
    config.save_setting("daily_sync", True)
    conn = db.connect(config.db_path("me"))
    conn.execute("UPDATE sync_state SET last_full_sync_at = NULL")
    conn.close()
    assert daily.check(later) == []


def test_an_ended_sign_in_shows_and_is_not_tried_again_at_once(api, monkeypatch):  # noqa: F811
    def ended(*args):
        raise ReauthRequired("Sign in again.")
    monkeypatch.setattr(tasks, "run_sync", ended)
    daily, later = DailySync(api.app.state.tasks), NOW + timedelta(days=2)
    assert daily.check(later) == ["me"]
    wait(api)
    profile, = api.get("/api/profiles").json()
    assert (profile["auth_status"], profile["daily_problem"]) == ("sign_in_needed", None)
    assert daily.check(later + timedelta(hours=1)) == [] and daily.check(later + timedelta(hours=7)) == ["me"]
    wait(api)


def test_another_problem_is_shown_and_no_sign_in_means_no_try(api, monkeypatch):  # noqa: F811
    def offline(*args):
        raise tasks.DriveError("Drive couldn't be reached.")
    monkeypatch.setattr(tasks, "run_sync", offline)
    later = NOW + timedelta(days=2)
    assert DailySync(api.app.state.tasks).check(later) == ["me"]
    wait(api)
    assert api.get("/api/profiles").json()[0]["daily_problem"] == "Drive couldn't be reached."
    monkeypatch.setattr(secret_store, "get_token", lambda slug: None)
    assert DailySync(api.app.state.tasks).check(later) == []


def test_it_waits_for_other_work(api):  # noqa: F811
    daily, later, restarting = DailySync(api.app.state.tasks), NOW + timedelta(days=2), hold(shared=False)
    assert daily.check(later) == []
    os.close(restarting)
    assert daily.check(later) == ["me"]
    wait(api)
