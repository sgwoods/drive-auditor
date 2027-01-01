"""Putting back modified dates that earlier sharing changes altered. All data is made up."""

import json

import pytest

from app import date_repair, remediation, sync
from app.drive_client import DriveError
from app.remediation import JobError, Request
from fake_drive import SharingDrive
from test_remediation import SAM, items, run, statuses
from test_sync import conn, full, home  # noqa: F401

CHANGE, ALTERED, EDITED, OLD = "2026-12-20T10:00:03+00:00", "2026-12-20T10:00:01.000Z", "2026-12-20T10:07:00.000Z", "2016-04-02T09:30:00.000Z"
DOC = {"mimeType": "application/vnd.google-apps.document"}
KNOWN = ["box", "photo", "scan"]


@pytest.fixture
def drive():
    fake = SharingDrive()
    fake.add("box", SAM, folder=True, mimeType="application/vnd.google-apps.folder")
    for file_id in ("photo", "scan", "edited", "guess"):
        fake.add(file_id, SAM, mimeType="image/jpeg")
    fake.add("doc", SAM, **DOC)
    fake.add("theirs", SAM, owner="lee@other.example", mimeType="image/jpeg")
    for file_id, entry in fake.items.items():
        entry["modified"] = EDITED if file_id == "edited" else ALTERED
        entry["extra"]["modifiedTime"] = entry["modified"]
    fake.items["doc"]["revision"] = "2023-08-20T12:00:00.000Z"
    return fake


@pytest.fixture
def harmed(conn, drive):  # noqa: F811
    full(conn, client=drive)
    conn.executemany("INSERT INTO audit_log (job_id, timestamp, action, file_id, status) VALUES ('j', ?, 'delete_permission', ?, 'succeeded')",
                     [(CHANGE, file_id) for file_id in drive.items])
    return conn


def saved(folder, **more):
    (folder / date_repair.SAVED).write_text(json.dumps({file_id: {"modified": OLD, "source": "x.dabackup"} for file_id in [*KNOWN, "edited", "theirs"]} | more))


@pytest.fixture
def looked(harmed, drive, tmp_path):
    saved(tmp_path)
    date_repair.look(harmed, drive, tmp_path)
    return harmed


def date(drive, file_id):
    return drive.items[file_id]["modified"]


def found(conn):  # noqa: F811
    return {item["id"]: (item["old"], item["source"]) for item in date_repair.altered(conn)}


def test_old_dates_come_from_backups_then_history_then_a_guess(looked):
    created = "2020-01-01T00:00:00.000Z"
    assert found(looked) == {**dict.fromkeys(KNOWN, (OLD, "backup")), "doc": ("2023-08-20T12:00:00.000Z", "history"), "guess": (created, "created")}
    seen = date_repair.overview(looked)
    assert (seen["others"], seen["unsynced"], seen["looked"]) == (1, 0, True)


def test_a_date_from_a_change_is_never_an_old_date(harmed, drive, tmp_path):
    harmed.execute("INSERT INTO audit_log (job_id, timestamp, action, file_id, status) VALUES ('i', '2026-12-18T08:00:00+00:00', 'delete_permission', 'photo', 'succeeded')")
    saved(tmp_path, photo={"modified": "2026-12-18T08:00:02.000Z", "source": "x"})
    drive.items["doc"]["revision"] = "2026-12-20T10:00:02.000Z"
    date_repair.look(harmed, drive, tmp_path)
    assert found(harmed)["photo"][1] == found(harmed)["doc"][1] == "created"


def test_dates_go_back_and_nothing_else_is_touched(looked, drive):
    job = remediation.plan(looked, Request("restore_dates", file_ids=[*KNOWN, "doc", "edited", "guess", "theirs"]))
    shown = remediation.describe(looked, remediation.get_job(looked, job))
    assert {place["file_id"]: place["date"]["old"][:4] for place in shown["places"]} == {"box": "2016", "photo": "2016", "scan": "2016", "doc": "2023"}
    assert run(looked, drive, job) == "completed"
    assert date(drive, "photo") == date(drive, "box") == OLD and date(drive, "doc")[:4] == "2023"
    assert date(drive, "edited") == EDITED and date(drive, "guess") == date(drive, "theirs") == ALTERED
    assert not drive.changed and list(found(looked)) == ["guess"]
    with pytest.raises(JobError):
        remediation.plan(looked, Request("restore_dates", file_ids=KNOWN))


@pytest.mark.parametrize(("seen", "expected"), [("2016-04-02T09:30:20.000Z", (OLD, "backup")), ("2026-12-19T08:00:00.000Z", ("2026-12-19T08:00:00.000Z", "history"))])
def test_a_later_edit_in_googles_history_wins_over_a_backup(harmed, drive, tmp_path, seen, expected):
    saved(tmp_path, doc={"modified": OLD, "source": "x"})
    drive.items["doc"]["revision"] = seen
    date_repair.look(harmed, drive, tmp_path)
    assert found(harmed)["doc"] == expected


def test_guesses_are_a_separate_choice(looked, drive):
    with pytest.raises(JobError):
        remediation.plan(looked, Request("restore_dates", file_ids=["guess"]))
    job = remediation.plan(looked, Request("restore_dates", file_ids=["guess", "photo"], guesses=True))
    assert list(items(looked, job)) == ["guess"]
    run(looked, drive, job)
    assert date(drive, "guess") == "2020-01-01T00:00:00.000Z" and date(drive, "photo") == ALTERED


def test_an_edit_after_the_preview_stays(looked, drive):
    job = remediation.plan(looked, Request("restore_dates", file_ids=["photo"]))
    drive.items["photo"]["modified"] = EDITED
    run(looked, drive, job)
    assert date(drive, "photo") == EDITED and statuses(looked, job) == {"photo": "skipped"}


def test_it_stops_trying_a_kind_that_google_refuses(looked, drive):
    def ignored(file_id, modified):
        if file_id in ("photo", "scan"):
            drive.items[file_id]["modified"] = sync._now()
        else:
            SharingDrive.keep_date(drive, file_id, modified)
    drive.keep_date = ignored
    job = remediation.plan(looked, Request("restore_dates", file_ids=[*KNOWN, "doc"]))
    assert run(looked, drive, job) == "completed"
    assert statuses(looked, job) == {"box": "succeeded", "doc": "succeeded", "photo": "failed", "scan": "skipped"} and date(drive, "scan") == ALTERED
    looked.execute("UPDATE files SET modified_time = ? WHERE id = 'photo'", (date(drive, "photo"),))  # After the next sync it can still be found.
    assert found(looked)["photo"] == (OLD, "backup")


def test_a_lost_answer_is_checked_before_going_on(looked, drive):
    real = drive.keep_date

    def cut_off(*args):
        real(*args)
        drive.keep_date = real
        raise DriveError("Drive could not be reached.")
    drive.keep_date = cut_off
    job = remediation.plan(looked, Request("restore_dates", file_ids=KNOWN))
    assert run(looked, drive, job) == "paused"
    assert run(looked, drive, job) == "completed" and set(statuses(looked, job).values()) == {"succeeded"}


def test_items_inside_a_changed_folder_count_too(harmed, drive):
    drive.add("inside", parent="box", mimeType="image/jpeg", modifiedTime=ALTERED)
    full(harmed, client=drive)
    harmed.execute("INSERT INTO jobs (id, job_type, status, parameters_json, created_at) VALUES ('j', 'remove_user', 'completed', '{}', ?)", (CHANGE,))
    harmed.executemany("INSERT INTO job_items (job_id, file_id, file_name, permission_id, action, status, origin_id, executed_at) VALUES ('j', ?, 'x', 'p', ?, ?, 'box', ?)",
                       [("box", "delete_permission", "succeeded", CHANGE), ("inside", "check", "removed_via_parent", "2026-12-20T10:03:00+00:00")])
    assert "inside" in found(harmed)


def test_a_damaged_file_of_dates_is_refused(harmed, drive, tmp_path):
    (tmp_path / date_repair.SAVED).write_text('{"photo": {"modified": "soon"}}')
    with pytest.raises(sync.SyncError):
        date_repair.look(harmed, drive, tmp_path)


def test_a_document_without_a_history_says_so(harmed, drive, tmp_path):
    saved(tmp_path, doc={"modified": OLD, "source": "x"})
    drive.errors["last_revision", "doc"] = DriveError("no", 403)
    date_repair.look(harmed, drive, tmp_path)
    assert {item["id"]: item["no_history"] for item in date_repair.altered(harmed)} == {**dict.fromkeys([*KNOWN, "guess"], False), "doc": True}
    job = remediation.plan(harmed, Request("restore_dates", file_ids=["doc", "photo"]))
    shown = remediation.describe(harmed, remediation.get_job(harmed, job))["places"]
    assert {place["file_id"]: place["date"]["no_history"] for place in shown} == {"doc": True, "photo": False}


def test_an_edit_just_before_an_interrupted_run_goes_on_is_never_taken_for_the_change(conn, drive):  # noqa: F811
    drive.items["photo"]["modified"] = drive.items["photo"]["extra"]["modifiedTime"] = OLD
    full(conn, client=drive)
    real = drive.delete_permission

    def lost(*args):
        real(*args)
        drive.delete_permission = real
        raise DriveError("Drive could not be reached.")
    drive.delete_permission = lost
    job = remediation.plan(conn, Request("remove", emails=[SAM["emailAddress"]], file_ids=["photo"]))
    run(conn, drive, job)
    drive.items["photo"]["modified"] = drive.items["photo"]["extra"]["modifiedTime"] = sync._now()  # A real edit, seconds before the run goes on.
    run(conn, drive, job)
    full(conn, client=drive)
    assert [(item["id"], item["source"]) for item in date_repair.altered(conn)] == [("photo", "unclear")]
    with pytest.raises(JobError):
        remediation.plan(conn, Request("restore_dates", file_ids=["photo"]))


@pytest.mark.parametrize("ended", ["tried again", "confirmed", "stopped", "edited after"])
def test_dates_from_an_interrupted_change_are_listed_for_the_owner(conn, drive, ended):  # noqa: F811
    """A lost answer leaves two dates and no way to tell which is right."""
    drive.items["photo"]["modified"] = drive.items["photo"]["extra"]["modifiedTime"] = OLD
    full(conn, client=drive)
    real = drive.delete_permission

    def lost(*args):
        drive.delete_permission = real
        if ended != "tried again":
            real(*args)
        raise DriveError("Drive could not be reached.")
    drive.delete_permission = lost
    job = remediation.plan(conn, Request("remove", emails=[SAM["emailAddress"]], file_ids=["photo"]))
    assert run(conn, drive, job) == "paused"
    drive.items["photo"]["modified"] = ALTERED
    if ended == "stopped":
        remediation.set_status(conn, job, "cancelled")
        remediation.note_unconfirmed(conn, job)
    else:
        assert run(conn, drive, job) == "completed"
    drive.items["photo"]["extra"]["modifiedTime"] = drive.items["photo"]["modified"] = "2099-01-01T00:00:00.000Z" if ended == "edited after" else ALTERED
    full(conn, client=drive)
    listed = {item["id"]: (item["old"], item["source"], item["later"]) for item in date_repair.altered(conn)}
    if ended == "edited after":
        assert not listed
        return
    assert listed == {"photo": (OLD, "unclear", ALTERED if ended == "tried again" else None)}
    with pytest.raises(JobError):
        remediation.plan(conn, Request("restore_dates", file_ids=["photo"]))
    run(conn, drive, remediation.plan(conn, Request("restore_dates", file_ids=["photo"], guesses=True)))
    assert date(drive, "photo") == OLD and not date_repair.altered(conn)
