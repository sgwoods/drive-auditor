"""Suggested groups for files in no folder. Google Drive is always a stand-in, and all data is made up."""

import json

import pytest
from googleapiclient.discovery import build

from app import batches, filing, photos, queries, remediation
from app.drive_client import FILE_FIELDS, DriveChanger, DriveError
from app.remediation import JobError, Request
from fake_drive import SharingDrive
from test_drive_contract import Google
from test_remediation import SAM, items, run, statuses
from test_sync import conn, full, home  # noqa: F401


PARIS, VERSAILLES, LYON = ({"latitude": one, "longitude": other} for one, other in ((48.8584, 2.2945), (48.8049, 2.1204), (45.7597, 4.8422)))


def photo(drive, number, minute="00", second=0, day="2018:06:02", grants=(), **extra):
    drive.add(f"p{number}", *grants, parent=None, name=f"IMG_{number}.jpg", mimeType="image/jpeg", size="5", createdTime=f"2018-06-09T12:{minute}:{second:02}.000Z",
              **({"imageMediaMetadata": {"time": f"{day} 10:00:00", "cameraMake": "Acme", "cameraModel": "One"}} if day else {}), **extra)


@pytest.fixture
def drive():
    """A batch of four photos from one day, two from another, a video among them, and two strays."""
    fake = SharingDrive()
    for number in (9, 10, 11):
        photo(fake, number, second=number)
    photo(fake, 12, second=17, grants=[SAM])
    fake.add("letter", parent=None, name="Letter", createdTime="2015-01-05T12:00:00.000Z")
    fake.add("shelf", parent=None, folder=True, createdTime="2018-06-09T12:00:10.000Z")
    fake.add("copy", name="IMG_10.jpg", size="5")
    return fake


@pytest.fixture
def synced(conn, drive):  # noqa: F811
    full(conn, client=drive)
    return conn


def brief(found):
    return [(group["day"], group["dated_by"], group["why"], [file["id"] for file in group["files"]]) for group in found["groups"]]


def test_files_that_arrived_together_are_split_by_the_day_they_were_taken(synced, drive):
    assert brief(batches.suggest(synced)) == [("2018-06-02", "taken", "together", ["p9", "p10", "p11", "p12"])]
    drive.add("clip", parent=None, name="IMG_13.mov", mimeType="video/quicktime", createdTime="2018-06-09T12:00:20.000Z")
    full(synced, client=drive)
    assert brief(batches.suggest(synced))[0][3] == ["p9", "p10", "p11", "p12", "clip"]  # The only day there is.
    for number in (20, 21, 22):
        photo(drive, number, second=25, day="2018:06:03")
    for number in (30, 31, 32):
        photo(drive, number, minute="30", day=None)
    for number, minute in ((40, "40"), (41, "45"), (42, "50")):
        photo(drive, number, minute=minute, day="2018:05:01")
    full(synced, client=drive)
    found = batches.suggest(synced)
    assert brief(found) == [
        ("2018-06-02", "taken", "together", ["p9", "p10", "p11", "p12"]), ("2018-05-01", "taken", "day", ["p40", "p41", "p42"]),
        ("2018-06-03", "taken", "together", ["p20", "p21", "p22"]), ("2018-06-09", "arrived", "together", ["p30", "p31", "p32"])]
    assert found["alone"] == 2 and not found["dates_missing"]  # The letter, and the video that could belong to either day.


@pytest.mark.parametrize(("taken", "day"), [("2018:06:02 10:00:00", "2018-06-02"), ("2018-06-02T10:00:00Z", "2018-06-02"), ("", None), (None, None),
                                            ("0000:00:00 00:00:00", None), ("1980:01:01 00:00:00", None), ("2030:01:01 00:00:00", None), ("2018:13:40 1", None)])
def test_a_date_that_cant_be_true_is_ignored(taken, day):
    assert photos.taken_day(taken, "2018-06-09T12:00:00.000Z") == day


def test_a_card_shows_twins_and_who_else_can_open_a_file(synced):
    files = {file["id"]: file for file in batches.suggest(synced)["groups"][0]["files"]}
    assert files["p10"]["twin"] == "/IMG_10.jpg" and files["p9"]["twin"] is None
    assert files["p12"]["stays"] and [one["email"] for one in files["p12"]["people"]] == ["sam@partner.example"] and not files["p9"]["stays"]


def test_a_skipped_group_stays_skipped(synced, drive):
    batches.skip(synced, ["p9", "p10", "p11", "p12"], True, "now")
    full(synced, client=drive)
    found = batches.suggest(synced)
    assert (found["groups"], found["skipped"]) == ([], 4)
    assert len(brief(batches.suggest(synced, skipped=True))) == 1
    batches.skip(synced, ["p9", "p10", "p11", "p12"], False, "now")
    assert len(batches.suggest(synced)["groups"]) == 1


def test_words_come_from_the_collection_that_holds_most_of_a_group(synced):
    synced.execute("INSERT INTO collections (id, name, terms, people, created_at) VALUES (1, 'School trip', '[\"IMG\"]', '[]', 'now'), (2, 'One picture', '[\"IMG_9\"]', '[]', 'now'),"
                   " (3, 'Broken', '[\"group:gone\"]', '[]', 'now')")
    assert batches.suggest(synced)["groups"][0]["words"] == "School trip"


def file_group(synced, name="2018-06-02 School trip", ids=("p9", "p10", "p12")):
    return remediation.plan(synced, Request("file_group", file_ids=list(ids), to_new=name))


def test_a_group_goes_into_its_own_private_folder_inside_orphaned(synced, drive):
    job = file_group(synced)
    found = remediation.describe(synced, remediation.get_job(synced, job))
    assert [place["file_id"] for place in found["places"]] == ["p10", "p9"] and [(item["file_id"], item["reason"]) for item in found["skipped"]] == [("p12", "maybe_hidden")]
    assert found["target"]["group"] == "2018-06-02 School trip" and "kept" not in found["places"][0]["move"]
    run(synced, drive, job)
    assert drive.where(drive.items["p9"]["parent"]) == ["Orphaned", "2018-06-02 School trip"] and drive.items["p9"]["parent"] == drive.items["p10"]["parent"]
    assert drive.items["p9"]["description"] == "Original name: IMG_9.jpg\nAdded to Drive: 2018-06-09\nPhoto taken: 2018-06-02\nCamera: Acme One\nFiled in: 2018-06-02 School trip"
    kept = queries.file_detail(synced, "p9")["filed"]
    assert (kept["name"], kept["taken"], kept["camera"], kept["in_drive"]) == ("IMG_9.jpg", "2018-06-02", "Acme One", True)
    # A second group with the same name gets a folder of its own, in the same Orphaned.
    job = file_group(synced, ids=["p11"])
    run(synced, drive, job)
    assert drive.items["p11"]["parent"] != drive.items["p9"]["parent"] and [made["name"] for made in drive.made.values()].count("Orphaned") == 1
    with pytest.raises(JobError):
        file_group(synced, ids=["p9"])


def test_a_shared_orphaned_folder_stops_a_group(synced, drive):
    run(synced, drive, remediation.plan(synced, Request("gather")))
    photo(drive, 50)
    full(synced, client=drive)
    folder = next(made for made, entry in drive.made.items() if entry["name"] == "Orphaned")
    original = drive.current_access
    drive.current_access = lambda file_id: (True, True, [SAM]) if file_id != folder and file_id in drive.made else original(file_id)  # Passed down from Orphaned.
    job = file_group(synced, ids=["p50"])
    run(synced, drive, job)
    assert statuses(synced, job) == {"p50": "skipped"} and drive.items["p50"]["parent"] is None and "description" not in drive.items["p50"]


def test_a_description_is_never_replaced(synced, drive):
    drive.items["p9"]["description"] = "My own words"
    run(synced, drive, file_group(synced))
    assert drive.items["p9"]["description"] == "My own words" and not queries.file_detail(synced, "p9")["filed"]["in_drive"]


def test_descriptions_stop_if_they_change_a_files_date(synced, drive):
    drive.modified_after = "2026-12-20T10:00:00.000Z"
    job = file_group(synced)
    run(synced, drive, job)
    assert sum("description" in drive.items[file_id] for file_id in ("p9", "p10")) == 1  # The first one was the test.
    assert set(statuses(synced, job).values()) == {"succeeded", "skipped"}
    assert queries.file_detail(synced, "p9")["filed"] and queries.file_detail(synced, "p10")["filed"]
    assert any("won't add any more" in (row["error_message"] or "") for row in items(synced, job).values())


def test_a_file_is_filed_even_if_its_description_fails(synced, drive):
    drive.errors["describe", "p9"] = DriveError("Drive could not be reached.")
    job = file_group(synced)
    run(synced, drive, job)
    assert statuses(synced, job)["p9"] == "succeeded" and "saved on this Mac" in items(synced, job)["p9"]["error_message"]


def test_an_interrupted_group_still_keeps_the_details(synced, drive):
    move = drive.move_item

    def cut_off(*args):
        move(*args)
        drive.move_item = move
        raise DriveError("Drive could not be reached.")
    drive.move_item = cut_off
    job = file_group(synced, ids=["p9"])
    assert run(synced, drive, job) == "paused" and queries.file_detail(synced, "p9")["filed"] is None
    remediation.set_status(synced, job, "cancelled")
    described = dict(drive.items["p9"])
    remediation.settle(synced, drive, remediation.Settings())
    assert queries.file_detail(synced, "p9")["filed"]["name"] == "IMG_9.jpg" and drive.items["p9"] == described  # Stopping only reads.


def test_access_removed_earlier_is_kept_on_the_mac(synced, drive):
    run(synced, drive, remediation.plan(synced, Request("remove", emails=["sam@partner.example"], file_ids=["p12"])))
    full(synced, client=drive)
    run(synced, drive, file_group(synced, ids=["p12"]))
    assert [(one["who"], one["role"]) for one in queries.file_detail(synced, "p12")["filed"]["removed"]] == [("sam@partner.example", SAM["role"])]
    assert "sam@" not in drive.items["p12"]["description"]


@pytest.mark.parametrize("request_", [Request("file_group", file_ids=["p9"]), Request("file_group", to_new="Trip"), Request("file_group", file_ids=["p9"], to_new=" "),
                                      Request("file_group", file_ids=["p9"], to_new="Trip", to_folder="copy"), Request("file_group", file_ids=["copy"], to_new="Trip")])
def test_unclear_groups_are_refused(synced, request_):
    with pytest.raises(JobError):
        remediation.plan(synced, request_)


def test_dates_and_places_are_asked_for_and_a_gap_is_told(synced):
    assert "imageMediaMetadata(time,cameraMake,cameraModel,location," in FILE_FIELDS
    assert not batches.suggest(synced)["dates_missing"]
    synced.execute("UPDATE photo_details SET place_read = 0")  # As after an upgrade, before the next full sync.
    assert batches.suggest(synced)["dates_missing"]


def test_a_description_goes_with_the_date_the_file_already_had():
    sent = []

    class Patched(Google):
        def request(self, uri, method="GET", body=None, headers=None, **_):
            sent.append((method, json.loads(body)))
            return super().request(uri)
    when = "2018-07-01T10:00:00.000Z"
    client = DriveChanger(None, 1000, 1000, service=build("drive", "v3", http=Patched({"f": {"id": "f", "modifiedTime": when}}), cache_discovery=False))
    assert client.describe("f", "Text", when) == when
    assert sent == [("PATCH", {"description": "Text", "modifiedTime": when})]


@pytest.mark.parametrize("request_", [Request("file_group", file_ids=["p9"], to_new="Trip"), Request("gather")])
@pytest.mark.parametrize("hidden", [False, True])
def test_a_file_shared_since_the_last_sync_stays_put(synced, drive, request_, hidden):
    job = remediation.plan(synced, request_)
    if hidden:
        drive.errors["read", "p9"] = DriveError("no", 403, {"insufficientFilePermissions"})
    else:
        drive.direct["p9"][SAM["id"]] = SAM
    run(synced, drive, job)
    found = items(synced, job)["p9"]
    assert found["status"] == "skipped" and drive.items["p9"]["parent"] is None and "description" not in drive.items["p9"]
    assert ("doesn't show" if hidden else "Other people can open this now") in found["error_message"]


def test_a_file_shared_during_the_move_gets_no_description(synced, drive):
    move = drive.move_item

    def share(file_id, to, old):
        move(file_id, to, old)
        drive.direct[file_id][SAM["id"]] = SAM
    drive.move_item = share
    job = file_group(synced, ids=["p9"])
    run(synced, drive, job)
    assert "description" not in drive.items["p9"] and "saved only on this Mac" in items(synced, job)["p9"]["error_message"]


@pytest.mark.parametrize("reads", [True, False])
def test_a_lost_answer_still_compares_the_date(synced, drive, reads):
    drive.modified_after = "2026-12-20T10:00:00.000Z"
    real, described = drive.describe, drive.described

    def cut_off(*args):
        real(*args)
        if not reads:
            drive.described = lambda file_id: (_ for _ in ()).throw(DriveError("Drive could not be reached."))
        raise DriveError("Drive could not be reached.")
    drive.describe = cut_off
    run(synced, drive, file_group(synced))
    assert sum("description" in drive.items[file_id] for file_id in ("p9", "p10")) == 1
    assert synced.execute("SELECT no_descriptions FROM sync_state").fetchone()[0] == reads
    assert described


def test_people_and_addresses_stay_out_of_descriptions():
    kept = {"name": "For kim@friend.example, June.jpg", "created": None, "taken": "2018-06-02", "camera": None, "group": "2018-06-02 Kim Example party"}
    assert filing.description(kept, {"kim example"}) == "Photo taken: 2018-06-02"


@pytest.mark.parametrize("name", ["2018-06-02 Paris", "ile-de-france 2018", "France trip"])
def test_a_description_leaves_out_the_place(synced, drive, name):
    for number in (9, 10, 11):
        drive.items[f"p{number}"]["extra"]["imageMediaMetadata"]["location"] = PARIS
    full(synced, client=drive)
    group = batches.suggest(synced)["groups"][0]
    assert group["place"] == {"name": "Paris", "full": "Paris, Ile-de-France, France"} and group["placed"] == 3
    job = remediation.plan(synced, Request("file_group", file_ids=["p9", "p10", "p11"], to_new=name))
    run(synced, drive, job)
    assert drive.items["p9"]["description"] == "Original name: IMG_9.jpg\nAdded to Drive: 2018-06-09\nPhoto taken: 2018-06-02\nCamera: Acme One"


def test_one_day_in_two_towns_far_apart_is_two_groups(conn, drive):  # noqa: F811
    for number in range(40, 48):
        photo(drive, number, minute="30", second=number)
        drive.items[f"p{number}"]["extra"]["imageMediaMetadata"]["location"] = None if number == 47 else PARIS if number < 44 else VERSAILLES if number == 44 else LYON
    photo(drive, 48, minute="30", second=48)
    drive.items["p48"]["extra"]["imageMediaMetadata"]["location"] = LYON
    full(conn, client=drive)
    found = [(group["place"] and group["place"]["name"], [file["id"] for file in group["files"]]) for group in batches.suggest(conn)["groups"] if group["files"][0]["id"] != "p9"]
    assert found == [("Paris", ["p40", "p41", "p42", "p43", "p44", "p47"]), ("Lyon", ["p45", "p46", "p48"])]


def test_a_very_large_group_is_offered_in_parts(synced, monkeypatch):
    monkeypatch.setattr(batches, "MOST", 3)
    assert [len(group["files"]) for group in batches.suggest(synced)["groups"]] == [3, 1]


def test_a_group_that_stays_put_leaves_no_empty_folder(synced, drive):
    drive.direct["p9"][SAM["id"]] = SAM
    run(synced, drive, file_group(synced, ids=["p9"]))
    assert drive.made == {}
