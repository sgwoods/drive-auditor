"""Moving your own files. Google Drive is always a stand-in, and all data is made up."""

import json

import pytest

from app import remediation
from app.drive_client import DriveChanger, DriveError
from app.remediation import JobError, Request
from fake_drive import SharingDrive
from googleapiclient.discovery import build
from test_drive_contract import Google
from test_remediation import LEE, SAM, KIM, items, run, statuses
from test_sync import ANYONE, OWNER, conn, full, home  # noqa: F401


@pytest.fixture
def drive():
    """Lee's folder holds two files of mine, one in a subfolder, and one of Lee's."""
    fake = SharingDrive()
    fake.add("lees", SAM, parent=None, owner=LEE, folder=True, name="Lee's papers")
    fake.add("old", parent="lees", owner=LEE, folder=True, name="Old")
    fake.add("minutes", KIM, parent="lees", name="Minutes")
    fake.add("notes", parent="old", name="Notes")
    fake.add("theirs", parent="lees", owner=LEE)
    fake.add("home", KIM, folder=True, name="Home")
    fake.add("album", folder=True, name="Album")
    fake.add("photo", parent="album")
    fake.add("mixed", folder=True)
    fake.add("guest", parent="mixed", owner=LEE)
    fake.add("lost", parent=None, name="Lost", size="7")
    fake.add("twin", name="Lost", size="7")
    fake.add("lost-shared", SAM, parent=None)
    return fake


@pytest.fixture
def synced(conn, drive):  # noqa: F811
    full(conn, client=drive)
    return conn


def shown(conn, job_id):  # noqa: F811
    return remediation.describe(conn, remediation.get_job(conn, job_id))


def people(place, which):
    return [one["email"] for one in place["move"][which]]


def test_only_my_files_leave_someone_elses_folder(synced, drive):
    job = remediation.plan(synced, Request("move", file_ids=["lees"], to_new="Mine"))
    found = shown(synced, job)
    places = {place["file_id"]: place for place in found["places"]}
    assert set(places) == {"minutes", "notes"} and drive.changed == []
    assert people(places["minutes"], "loses") == [LEE, SAM["emailAddress"]] and people(places["minutes"], "keeps") == [KIM["emailAddress"]]
    assert places["notes"]["move"]["inside"] == "Old" and people(places["notes"], "gains") == []
    assert found["target"] == {"new": "Mine"}
    assert run(synced, drive, job) == "completed"
    assert statuses(synced, job) == {"minutes": "succeeded", "notes": "succeeded"}
    assert drive.where(drive.items["notes"]["parent"]) == ["Mine", "Old"] and drive.items["theirs"]["parent"] == "lees"
    assert dict(synced.execute("SELECT id, full_path FROM files WHERE id IN ('minutes', 'notes')").fetchall()) == {
        "minutes": "/Mine/Minutes", "notes": "/Mine/Old/Notes"}
    assert {row[0] for row in synced.execute("SELECT permission_id FROM permissions WHERE file_id = 'minutes'")} == {OWNER["id"], KIM["id"]}
    # And back again, with Lee and Sam shown as gaining access.
    back = remediation.plan(synced, Request("move_back", undo_job=job))
    places = {place["file_id"]: place for place in shown(synced, back)["places"]}
    assert people(places["minutes"], "gains") == [LEE, SAM["emailAddress"]] and people(places["minutes"], "loses") == []
    assert run(synced, drive, back) == "completed"
    assert drive.items["minutes"]["parent"] == "lees" and drive.items["notes"]["parent"] == "old"


def test_moving_into_a_folder_of_mine_shows_who_gains(synced, drive):
    job = remediation.plan(synced, Request("move", file_ids=["album", "photo", "mixed", "theirs", "home"], to_folder="home"))
    found = shown(synced, job)
    assert [place["file_id"] for place in found["places"]] == ["album"]  # The photo goes along with its folder.
    assert people(found["places"][0], "gains") == [KIM["emailAddress"]] and found["target"] == {"name": "Home"}
    assert {item["file_id"]: item["reason"] for item in found["skipped"]} == {"mixed": "holds_others", "theirs": "not_yours", "home": "inside_itself"}
    run(synced, drive, job)
    assert drive.changed == [("move", "album", "home")] and synced.execute("SELECT needs_full_sync FROM sync_state").fetchone()[0]


@pytest.mark.parametrize("request_", [
    Request("move", file_ids=["album"]), Request("move", file_ids=["album"], to_folder="home", to_new="Both"), Request("move", to_new="Mine"),
    Request("move", file_ids=["album"], to_folder="lees"), Request("move", file_ids=["album"], to_folder="old"), Request("move", file_ids=["album"], to_folder="photo"),
    Request("move", file_ids=["theirs-gone"], to_new="Mine"), Request("move_back"), Request("gather", file_ids=["album"]),
    Request("remove", link=True, file_ids=["album"], to_new="Mine")])
def test_unclear_moves_are_refused(synced, request_):
    with pytest.raises(JobError):
        remediation.plan(synced, request_)


def test_loose_files_are_gathered_into_one_private_folder(synced, drive):
    job = remediation.plan(synced, Request("gather"))
    found = shown(synced, job)
    assert [(place["file_id"], place["move"]["twin"]) for place in found["places"]] == [("lost", "/Lost")]
    assert [(item["file_id"], item["reason"]) for item in found["skipped"]] == [("lost-shared", "maybe_hidden")]
    run(synced, drive, job)
    folder = drive.items["lost"]["parent"]
    assert drive.where(folder) == ["Orphaned"]
    # The same folder is used next time, unless someone was given access to it.
    drive.add("later", parent=None)
    drive.made[folder]["grants"] = [SAM]
    full(synced, client=drive)
    job = remediation.plan(synced, Request("gather"))
    run(synced, drive, job)
    assert drive.items["later"]["parent"] is None and "sam@partner.example" in items(synced, job)["later"]["error_message"]


def test_drive_has_the_last_word(synced, drive):
    def attempt(change):
        job = remediation.plan(synced, Request("move", file_ids=["album"], to_folder="home"))
        before = json.dumps(drive.items, default=str)
        undo = change()
        run(synced, drive, job)
        assert ("move", "album", "home") not in drive.changed
        undo()
        assert json.dumps(drive.items, default=str) == before
        return items(synced, job)["album"]["error_message"]

    def put(target, key, value):
        def change():
            old = dict(target)
            target[key] = value
            return lambda: (target.clear(), target.update(old))
        return change

    album = drive.items["album"]
    assert "own this any more" in attempt(put(album, "owner", LEE))
    assert "moved since" in attempt(put(album, "parent", "mixed"))
    assert "doesn't let you" in attempt(put(album["extra"], "canMove", False))
    assert "Someone else has files" in attempt(put(drive.items["photo"], "owner", LEE))
    assert "anyone with the link" in attempt(put(drive.direct["home"], ANYONE["id"], ANYONE))


def test_an_interrupted_move_is_recognised(synced, drive):
    job = remediation.plan(synced, Request("move", file_ids=["minutes"], to_folder="home"))

    def crash(*change):
        drive.after = None
        raise DriveError("Drive could not be reached (TimeoutError).")
    drive.after = crash
    assert run(synced, drive, job) == "paused" and items(synced, job)["minutes"]["status"] == "started"
    assert run(synced, drive, job) == "completed"
    assert drive.changed == [("move", "minutes", "home")] and items(synced, job)["minutes"]["status"] == "succeeded"
    row = synced.execute("SELECT old_parent, new_parent FROM job_moves WHERE job_id = ?", (job,)).fetchone()
    assert tuple(row) == ("lees", "home")


def test_someone_added_directly_is_reported_when_they_stay(synced, drive):
    drive.direct["minutes"][SAM["id"]] = SAM  # Looks the same as the folder's own sharing.
    full(synced, client=drive)
    job = remediation.plan(synced, Request("move", file_ids=["minutes"], to_new="Mine"))
    run(synced, drive, job)
    assert "Still open to sam@partner.example" in items(synced, job)["minutes"]["error_message"]


def test_the_real_client_asks_google_to_move_one_item():
    class Moving(Google):
        def request(self, uri, method="GET", body=None, headers=None, **rest):
            if method == "PATCH":
                assert json.loads(body) == {}
            return super().request(uri, method, body, headers, **rest)
    google = Moving({"draft": {"id": "draft"}})
    client = DriveChanger(None, 1000, 1000, service=build("drive", "v3", http=google, cache_discovery=False))
    client.move_item("draft", "home", "lees")
    client.move_item("draft", "home", None)
    (method, first), (_, second) = google.asked
    assert method == "PATCH" and "addParents=home" in first and "removeParents=lees" in first and "removeParents" not in second
