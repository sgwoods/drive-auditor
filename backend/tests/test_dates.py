"""Changing who can open something must not change when it was last modified. All data is made up."""

import json

import pytest

from app import dates, remediation
from app.config import Settings
from app.drive_client import DriveError
from app.remediation import Request
from fake_drive import SharingDrive
from test_remediation import KIM, SAM, items, run
from test_sync import ANYONE, conn, full, home  # noqa: F401

CHANGED, EDITED = "2026-12-20T10:00:00.000Z", "2026-12-20T10:07:00.000Z"


@pytest.fixture
def drive():
    fake = SharingDrive()
    fake.add("plan", SAM, KIM, ANYONE, name="Plan")
    fake.add("notes", SAM, name="Notes")
    fake.add("box", SAM, folder=True, name="Box")
    fake.redated = {"plan", "notes", "box"}
    return fake


@pytest.fixture
def synced(conn, drive):  # noqa: F811
    full(conn, client=drive)
    return conn


def date(drive, file_id):
    return drive.move_details(file_id)["modifiedTime"]


@pytest.mark.parametrize("request_", [Request("remove", emails=[SAM["emailAddress"]]), Request("remove", link=True, file_ids=["plan"]),
                                      Request("change_role", emails=[SAM["emailAddress"], KIM["emailAddress"]], new_role="reader")])
def test_a_sharing_change_keeps_every_date(synced, drive, request_):
    before = {file_id: date(drive, file_id) for file_id in drive.items}
    job = remediation.plan(synced, request_)
    assert run(synced, drive, job) == "completed" and drive.changed
    assert {file_id: date(drive, file_id) for file_id in drive.items} == before
    assert not any(item["error_message"] for item in items(synced, job).values())
    assert {row[0] for row in synced.execute("SELECT state FROM kept_dates")} == {"back"}


def test_a_real_edit_keeps_its_date(synced, drive):
    def edit(name, file_id, *_):
        if file_id == "notes":
            drive.items["notes"]["modified"] = EDITED
    drive.after = edit
    job = remediation.plan(synced, Request("remove", emails=[SAM["emailAddress"]]))
    run(synced, drive, job)
    assert date(drive, "notes") == EDITED and "left alone" in items(synced, job)["notes"]["error_message"]


@pytest.mark.parametrize(("later", "expected"), [(CHANGED, None), (EDITED, EDITED)])
def test_a_date_altered_a_moment_later_is_put_back_too(synced, drive, later, expected):
    drive.redated, old = set(), date(drive, "notes")

    def sleep(seconds):
        drive.items["notes"]["modified"] = later
    job = remediation.plan(synced, Request("remove", emails=[SAM["emailAddress"]], file_ids=["notes"]))
    remediation.execute(synced, drive, job, Settings(), lambda: None, sleep=sleep)
    assert date(drive, "notes") == (expected or old)


def test_a_lost_answer_leaves_the_date_and_says_what_it_was(synced, drive):
    real, old = drive.delete_permission, date(drive, "notes")

    def cut_off(*args):
        real(*args)
        drive.delete_permission = real
        raise DriveError("Drive could not be reached.")
    drive.delete_permission = cut_off
    job = remediation.plan(synced, Request("remove", emails=[SAM["emailAddress"]], file_ids=["notes"]))
    assert run(synced, drive, job) == "paused"
    assert run(synced, drive, job) == "completed"
    assert date(drive, "notes") == CHANGED and old[:10] in items(synced, job)["notes"]["error_message"]


def test_a_date_that_couldnt_be_put_back_is_still_known_next_time(synced, drive):
    old = date(drive, "plan")
    drive.errors["keep_date", "plan"] = DriveError("no", 403)
    job = remediation.plan(synced, Request("remove", emails=[SAM["emailAddress"]], file_ids=["plan"]))
    run(synced, drive, job)
    done = items(synced, job)["plan"]
    assert done["status"] == "succeeded" and old[:10] in done["error_message"] and date(drive, "plan") == CHANGED
    del drive.errors["keep_date", "plan"]
    run(synced, drive, remediation.plan(synced, Request("remove", link=True, file_ids=["plan"])))
    assert date(drive, "plan") == old


def test_nothing_changes_if_the_date_cant_be_read_first(synced, drive):
    drive.errors["move_details", "notes"] = DriveError("Drive could not be reached.")
    job = remediation.plan(synced, Request("remove", emails=[SAM["emailAddress"]], file_ids=["notes"]))
    assert run(synced, drive, job) == "paused" and not drive.changed


def test_only_a_date_from_the_change_itself_goes_back(drive):
    drive.items["notes"]["modified"] = CHANGED
    assert dates.put_back(drive, "notes", "2018-07-01T10:00:00.000Z", json.loads("null"))[0] == "newer"
    assert dates.put_back(drive, "notes", "2018-07-01T10:00:00.000Z", ["2026-12-20T09:59:58+00:00", "2026-12-20T10:00:03+00:00"], reading=True)[0] == "failed"
    assert date(drive, "notes") == CHANGED


@pytest.mark.parametrize("status", [403, 500])
def test_an_unreadable_date_leaves_the_choice_to_the_owner(synced, drive, status):
    drive.errors["move_details", "notes"] = DriveError("no", status)
    job = remediation.plan(synced, Request("remove", emails=[SAM["emailAddress"]]))
    assert run(synced, drive, job) == "completed"
    done = items(synced, job)
    assert done["notes"]["status"] == "failed" and "wasn't made" in done["notes"]["error_message"] and done["plan"]["status"] == "succeeded"
    assert SAM["id"] in drive.direct["notes"]
    offered = remediation.describe(synced, remediation.get_job(synced, job))["undated"]
    assert offered == {"action": "remove", "emails": [SAM["emailAddress"]], "file_ids": ["notes"], "any_date": True}
    again = remediation.plan(synced, Request(**offered))
    assert run(synced, drive, again) == "completed" and SAM["id"] not in drive.direct["notes"]
    assert items(synced, again)["notes"]["status"] == "succeeded"


def test_the_change_is_in_the_history_before_its_date_goes_back(synced, drive):
    def broken(*_):
        raise RuntimeError("anything at all")
    drive.keep_date = broken
    job = remediation.plan(synced, Request("remove", emails=[SAM["emailAddress"]], file_ids=["notes"]))
    with pytest.raises(RuntimeError):
        run(synced, drive, job)
    assert items(synced, job)["notes"]["status"] == "succeeded"
    assert synced.execute("SELECT status FROM audit_log WHERE file_id = 'notes'").fetchone()[0] == "succeeded"
