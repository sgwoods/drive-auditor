"""Better names for folders with general ones. Google Drive is always a stand-in, and all data is made up."""

import pytest

from app import config, folder_names, remediation
from app.drive_client import DriveError
from app.remediation import JobError, Request
from fake_drive import SharingDrive
from test_remediation import LEE, SAM, items, run, statuses
from test_sync import conn, full, home  # noqa: F401


@pytest.fixture
def drive():
    fake = SharingDrive()

    def fill(folder, names, day="2018-06-02", taken=True):
        for number, name in enumerate(names):
            fake.add(f"{folder}-{number}", parent=folder, name=name, mimeType="image/jpeg", createdTime="2019-03-09T12:00:00.000Z",
                     **({"imageMediaMetadata": {"time": f"{day.replace('-', ':')} 10:00:00"}} if taken else {}))
    fake.add("phone", SAM, folder=True, name="iPhone Photos")
    fill("phone", ["IMG_1.jpg", "IMG_2.jpg", "IMG_3.jpg"])
    fake.add("video", folder=True, name="Video")
    fill("video", ["Canoe race 1.mov", "Canoe race 2.mov", "canoe race end.mov", "Other.mov"], taken=False)
    fake.add("lake", folder=True, name="Lake trip 2018")
    fake.add("clear", parent="lake", folder=True, name="Photos")
    fill("clear", ["a.jpg", "b.jpg", "c.jpg"])
    fake.add("misc", folder=True, name="Misc")
    for number in range(5):
        fake.add(f"misc-{number}", parent="misc", name=f"{number}.txt", createdTime=f"20{10 + number * 2}-01-05T12:00:00.000Z")
    fake.add("holder", folder=True, name="Uploads")
    fake.add("within", parent="holder", folder=True, name="Garden")
    fake.add("theirs", parent=None, owner=LEE, folder=True, name="Pictures")
    return fake


@pytest.fixture
def synced(conn, drive):  # noqa: F811
    full(conn, client=drive)
    return conn


@pytest.mark.parametrize(("name", "general"), [("Video", True), ("iPhone Photos and Video", True), ("New Folder (2)", True), ("Untitled folder", True), ("Camera Roll", True), ("Scanned documents", True),
                                               ("DCIM", True), ("Photos 2018", False), ("Garden photos", False), ("The old", False), ("2", False), ("Taxes", False)])
def test_which_names_are_general(name, general):
    assert folder_names.is_general(name) == general


def test_names_come_from_what_is_inside(synced):
    found = folder_names.suggest(synced)
    assert {item["id"]: item["suggestion"] for item in found["items"]} == {"phone": "2018-06-02 iPhone Photos", "video": "2019-03-09 Canoe race videos"}
    phone, video = found["items"]
    assert (phone["dated_by"], phone["shared_with"], video["dated_by"], video["shared_words"]) == ("taken", 1, "added", "Canoe race")
    assert found["unclear"] == 2  # One spread over years, and one that only holds folders.


def test_the_place_most_photos_were_taken_is_used(synced, drive):
    def at(*points):
        for number, point in enumerate(points):
            drive.items[f"phone-{number}"]["extra"]["imageMediaMetadata"]["location"] = point and {"latitude": point[0], "longitude": point[1]}
        full(synced, client=drive)
        return next(item for item in folder_names.suggest(synced)["items"] if item["id"] == "phone")
    found = at((48.8584, 2.2945), (48.86, 2.35), (48.85, 2.34))
    assert (found["suggestion"], found["place"], found["placed"]) == ("2018-06-02 Paris iPhone Photos", "Paris, Ile-de-France, France", 3)
    assert folder_names.suggest(synced)["places"] == {"photos": 10, "placed": 3, "unread": 0}
    assert at((48.8584, 2.2945), (48.86, 2.35), None)["suggestion"] == "2018-06-02 iPhone Photos"  # Too few say so.
    assert at((48.8584, 2.2945), (45.76, 4.84), (43.3, 5.37))["place"] == ""


def test_a_collection_gives_the_words(synced):
    synced.execute("INSERT INTO collections (id, name, terms, people, created_at) VALUES (1, 'Regatta', '[\"race\"]', '[]', 'now')")
    assert folder_names.suggest(synced)["items"][1]["suggestion"] == "2019-03-09 Regatta videos"


def test_dates_are_as_short_as_they_can_be(synced, drive):
    def after(*days):
        for number, day in enumerate(days):
            drive.items[f"phone-{number}"]["extra"]["imageMediaMetadata"] = {"time": day}
        full(synced, client=drive)
        return [item["suggestion"] for item in folder_names.suggest(synced)["items"] if item["id"] == "phone"]
    assert after("2018:06:01", "2018:06:09", "2018:06:20") == ["2018-06 iPhone Photos"]
    assert after("2018:02:01", "2018:06:09", "2018:06:20") == ["2018 iPhone Photos"]
    assert after("2016:02:01", "2018:06:09", "2018:06:20") == ["2016 to 2018 iPhone Photos"]
    assert after("2009:02:01", "2018:06:09", "2018:06:20") == []


def test_a_skipped_folder_stays_skipped(synced, drive):
    folder_names.skip(synced, ["phone"], True, "now")
    full(synced, client=drive)
    found = folder_names.suggest(synced)
    assert [item["id"] for item in found["items"]] == ["video"] and found["skipped"] == 1
    assert [item["id"] for item in folder_names.suggest(synced, skipped=True)["items"]] == ["phone"]
    folder_names.skip(synced, ["phone"], False, "now")
    assert len(folder_names.suggest(synced)["items"]) == 2


def rename(synced, **names):
    return remediation.plan(synced, Request("rename", names=names))


def test_renaming_and_changing_the_names_back(synced, drive):
    job = rename(synced, phone=" 2018-06-02 Lake photos ", video="Video", theirs="Mine now")
    found = remediation.describe(synced, remediation.get_job(synced, job))
    assert [(place["rename"]["old"], place["rename"]["new"], [one["email"] for one in place["people"]]) for place in found["places"]] == [("iPhone Photos", "2018-06-02 Lake photos", ["sam@partner.example"])]
    assert {item["file_id"]: item["reason"] for item in found["skipped"]} == {"video": "same_name", "theirs": "not_yours_name"}
    assert drive.changed == []
    run(synced, drive, job)
    assert drive.changed == [("rename", "phone", "2018-06-02 Lake photos")]
    assert synced.execute("SELECT full_path FROM files WHERE id = 'phone-0'").fetchone()[0] == "/2018-06-02 Lake photos/IMG_1.jpg"
    assert synced.execute("SELECT COUNT(*) FROM audit_log WHERE action = 'rename_folder' AND file_name = 'iPhone Photos'").fetchone()[0] == 1
    assert remediation.describe(synced, remediation.get_job(synced, job))["places"][0]["rename"]["old"] == "iPhone Photos"
    back = remediation.plan(synced, Request("rename_back", undo_job=job))
    run(synced, drive, back)
    assert drive.items["phone"]["extra"]["name"] == "iPhone Photos"
    again = remediation.plan(synced, Request("rename_back", undo_job=job))
    assert items(synced, again)["phone"]["skip_reason"] == "renamed_since"


def test_drive_has_the_last_word(synced, drive):
    job = rename(synced, phone="Lake", video="Canoe", misc="Papers")
    drive.items["phone"]["extra"]["name"] = "My own name"
    drive.items["video"]["extra"]["canRename"] = False
    del drive.items["misc"]
    run(synced, drive, job)
    assert set(statuses(synced, job).values()) == {"skipped"} and drive.changed == []


def test_an_interrupted_rename_is_not_repeated(synced, drive):
    real = drive.rename

    def cut_off(*args):
        real(*args)
        drive.rename = real
        raise DriveError("Drive could not be reached.")
    drive.rename = cut_off
    job = rename(synced, phone="Lake")
    assert run(synced, drive, job) == "paused"
    run(synced, drive, job)
    assert statuses(synced, job) == {"phone": "succeeded"} and len(drive.changed) == 1


@pytest.mark.parametrize("request_", [Request("rename"), Request("rename", names={"phone": " "}), Request("rename", names={"phone": "A"}, file_ids=["video"]), Request("rename", names={"phone-0": "A"}),
                                      Request("rename_back"), Request("remove", link=True, file_ids=["phone"], names={"phone": "A"})])
def test_unclear_requests_are_refused(synced, request_):
    with pytest.raises(JobError):
        remediation.plan(synced, request_)


@pytest.mark.parametrize("reached", [True, False])
def test_a_rename_that_was_cut_off_and_then_stopped_is_not_lost(synced, drive, reached):
    real = drive.rename

    def cut_off(*args):
        if reached:
            real(*args)
        raise DriveError("Drive could not be reached.")
    drive.rename = cut_off
    job = rename(synced, phone="Lake")
    run(synced, drive, job)
    remediation.set_status(synced, job, "cancelled")
    remediation.settle(synced, drive, config.Settings())
    assert statuses(synced, job) == {"phone": "succeeded" if reached else "skipped"}
    if reached:
        drive.rename = real
        back = remediation.plan(synced, Request("rename_back", undo_job=job))
        assert items(synced, back)["phone"]["status"] == "pending"
