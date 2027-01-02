"""Moving your own files. Google Drive is always a stand-in, and all data is made up."""

import json
from types import SimpleNamespace

import pytest

from app import moves, remediation, sync
from app.drive_client import DriveChanger, DriveError
from app.config import Settings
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


def cut_off(drive):
    """Drive makes the move, but its answer never arrives."""
    def crash(*change):
        drive.after = None
        raise DriveError("Drive could not be reached (TimeoutError).")
    drive.after = crash


def history(conn, job):  # noqa: F811
    return [row[0] for row in conn.execute("SELECT status FROM audit_log WHERE job_id = ? AND file_id = 'minutes' ORDER BY id", (job,))]


@pytest.mark.parametrize("reached", [True, False])
def test_a_move_that_was_cut_off_and_then_stopped_is_not_lost(synced, drive, reached):
    job = remediation.plan(synced, Request("move", file_ids=["minutes"], to_folder="home"))
    cut_off(drive)
    if not reached:
        drive.errors["move", "minutes"] = [DriveError("Drive could not be reached (TimeoutError).")]
    assert run(synced, drive, job) == "paused"
    remediation.set_status(synced, job, "cancelled")
    remediation.note_unconfirmed(synced, job)
    assert history(synced, job) == ["unconfirmed"]
    assert {item["file_id"]: item["reason"] for item in shown(synced, remediation.plan(synced, Request("move_back", undo_job=job)))["skipped"]} == {"minutes": "unconfirmed"}
    drive.errors["move_details", "minutes"] = [DriveError("offline")]
    remediation.settle(synced, drive, Settings())  # No answer yet, so nothing is claimed.
    assert history(synced, job) == ["unconfirmed"]
    remediation.settle(synced, drive, Settings())
    remediation.settle(synced, drive, Settings())
    assert history(synced, job) == ["unconfirmed", "succeeded" if reached else "skipped"]
    if reached:
        assert run(synced, drive, remediation.plan(synced, Request("move_back", undo_job=job))) == "completed"
    assert drive.items["minutes"]["parent"] == "lees"


def test_a_moved_file_that_cannot_be_read_again_is_left_for_the_next_sync(synced, drive, monkeypatch):
    mover = moves.Mover.__new__(moves.Mover)
    mover._conn, mover._copier = synced, SimpleNamespace(_show=lambda *args, **more: None)
    synced.execute("UPDATE sync_state SET needs_full_sync = 0")
    assert mover._moved("never-listed", {"loses": []}) == ("succeeded", None, {})
    assert synced.execute("SELECT needs_full_sync FROM sync_state").fetchone()[0] == 1


def test_stopping_a_continued_run_settles_the_move_too(synced, drive):
    job = remediation.plan(synced, Request("move", file_ids=["minutes"], to_folder="home"))
    cut_off(drive)
    run(synced, drive, job)
    assert run(synced, drive, job, stop=lambda: "cancelled") == "cancelled"
    assert history(synced, job) == ["unconfirmed", "succeeded"] and statuses(synced, job) == {"minutes": "succeeded"}


def test_nothing_goes_into_the_trash(synced, drive):
    drive.add("attic", folder=True)
    drive.add("box", parent="attic", folder=True)
    full(synced, client=drive)
    job = remediation.plan(synced, Request("move", file_ids=["album"], to_folder="box"))
    drive.items["attic"]["extra"]["trashed"] = True
    run(synced, drive, job)
    assert drive.changed == [] and "Drive's trash" in items(synced, job)["album"]["error_message"]
    out = remediation.plan(synced, Request("move", file_ids=["minutes"], to_folder="home"))
    run(synced, drive, out)
    back = remediation.plan(synced, Request("move_back", undo_job=out))
    drive.items["lees"]["extra"]["trashed"] = True
    run(synced, drive, back)
    assert drive.items["minutes"]["parent"] == "home" and "Drive's trash" in items(synced, back)["minutes"]["error_message"]


def test_more_access_than_the_preview_showed_stops_it(synced, drive):
    drive.direct["home"][ANYONE["id"]] = dict(ANYONE)
    full(synced, client=drive)
    for changed, who in ((KIM, "Kim@friend.example can do more"), (ANYONE, "Anyone with the link can do more")):
        job = remediation.plan(synced, Request("move", file_ids=["album"], to_folder="home"))
        drive.direct["home"][changed["id"]]["role"] = "writer"
        run(synced, drive, job)
        assert drive.changed == [] and who in items(synced, job)["album"]["error_message"]
        drive.direct["home"][changed["id"]]["role"] = "reader"
    job = remediation.plan(synced, Request("move", file_ids=["album"], to_folder="home"))
    del drive.direct["home"][ANYONE["id"]]  # Less than the preview showed is fine.
    run(synced, drive, job)
    assert drive.changed == [("move", "album", "home")]


def test_a_ticked_file_that_may_be_in_a_hidden_folder_stays(synced):
    found = shown(synced, remediation.plan(synced, Request("move", file_ids=["lost", "lost-shared"], to_folder="home")))
    assert [place["file_id"] for place in found["places"]] == ["lost"] and [(item["file_id"], item["reason"]) for item in found["skipped"]] == [("lost-shared", "maybe_hidden")]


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


# Files in a folder that isn't shown

@pytest.fixture
def hidden(drive, conn):  # noqa: F811
    """Two files of mine in a folder of Lee's that Google doesn't show. Kim was also added to one of them."""
    drive.add("unseen", SAM, parent=None, owner=LEE, folder=True)
    drive.add("report", parent="unseen")
    drive.add("minutes", KIM, parent="unseen")
    drive.add("letter", KIM, parent=None)
    full(conn, client=drive)
    conn.execute("DELETE FROM file_parents WHERE file_id IN ('report', 'minutes')")
    conn.execute("DELETE FROM files WHERE id = 'unseen'")
    for name in ("report", "minutes"):  # From here on Drive doesn't name the folder either, but still passes its sharing on.
        real = drive.move_details
        drive.move_details = lambda file_id, name=name, real=real: {**real(file_id), **({"parents": []} if file_id == name and drive.items[name]["parent"] == "unseen" else {})}
    move = drive.move_item
    drive.move_item = lambda file_id, to, old: move(file_id, to, "unseen" if file_id in ("report", "minutes") else old)
    sync.rebuild_paths(conn, "root")
    sync.rebuild_sources(conn)
    return conn


def ending(conn, drive, *ids):  # noqa: F811
    looked = remediation.look_at_people(conn, drive, list(ids))
    job = remediation.plan(conn, Request("move", file_ids=list(ids), to_new="Mine", end_hidden=True), looked)
    return job, remediation.describe(conn, remediation.get_job(conn, job))


def test_moving_ends_access_from_an_unseen_folder(hidden, drive):
    job, shown = ending(hidden, drive, "report", "minutes", "letter")
    places = {place["file_id"]: place["move"] for place in shown["places"]}
    assert {one["email"] for one in places["report"]["loses"]} == {SAM["emailAddress"], LEE} and places["report"]["ending"]
    assert [one["email"] for one in places["minutes"]["keeps"]] == [KIM["emailAddress"]]
    assert shown["skipped"] == [] and not places["letter"]["loses"] and not places["letter"].get("ending")
    run(hidden, drive, job)
    assert [entry["role"] for entry in drive.access("report")] == ["owner"]
    assert "is gone" in items(hidden, job)["report"]["error_message"]


def test_access_that_survives_is_reported(hidden, drive):
    job, _ = ending(hidden, drive, "report")
    move = drive.move_item

    def sticky(file_id, to, old):
        move(file_id, to, old)
        drive.direct[file_id][SAM["id"]] = SAM
    drive.move_item = sticky
    run(hidden, drive, job)
    problems = remediation.describe(hidden, remediation.get_job(hidden, job))["problems"]
    assert [one["file_id"] for one in problems] == ["report"] and "can still open this" in problems[0]["message"]


def test_someone_the_preview_did_not_show_stops_it(hidden, drive):
    job, _ = ending(hidden, drive, "report")
    drive.direct["report"][KIM["id"]] = KIM
    run(hidden, drive, job)
    assert items(hidden, job)["report"]["status"] == "skipped" and drive.items["report"]["parent"] == "unseen" and drive.made == {}


def test_without_an_answer_there_is_no_preview(hidden, drive):
    drive.errors["read", "report"] = DriveError("Drive could not be reached.")
    with pytest.raises(JobError):
        ending(hidden, drive, "report")


def filing(conn, drive, *ids, **more):  # noqa: F811
    looked = remediation.look_at_people(conn, drive, moves.maybe_hidden(conn, list(ids)))
    job = remediation.plan(conn, Request("move", file_ids=list(ids), to_folder="home", **more), looked)
    return job, remediation.describe(conn, remediation.get_job(conn, job))


def test_a_shared_loose_file_moves_and_keeps_its_people(hidden, drive):
    drive.direct["home"] = {SAM["id"]: SAM}
    full(hidden, client=drive)
    job, shown = filing(hidden, drive, "letter")
    [place] = shown["places"]
    assert [[one["email"] for one in place["move"][which]] for which in ("loses", "gains", "keeps")] == [[], [SAM["emailAddress"]], [KIM["emailAddress"]]]
    run(hidden, drive, job)
    assert drive.items["letter"]["parent"] == "home" and KIM["id"] in drive.direct["letter"]
    assert "can still open it" in items(hidden, job)["letter"]["error_message"]


def test_a_loose_file_from_an_unseen_folder_still_stays(hidden, drive):
    _, shown = filing(hidden, drive, "report", "minutes", "letter")
    assert [place["file_id"] for place in shown["places"]] == ["letter"]
    assert {(one["file_id"], one["reason"]) for one in shown["skipped"]} == {("report", "maybe_hidden"), ("minutes", "maybe_hidden")}


def test_a_folder_that_lets_people_in_after_the_preview_stops_the_move(hidden, drive):
    job, _ = filing(hidden, drive, "letter")
    drive.items["letter"]["parent"] = "unseen"
    real = drive.move_details
    drive.move_details = lambda file_id: {**real(file_id), **({"parents": []} if file_id == "letter" else {})}
    del drive.direct["unseen"][SAM["id"]]
    drive.direct["unseen"][KIM["id"]] = KIM
    run(hidden, drive, job)
    assert drive.changed == [] and items(hidden, job)["letter"]["status"] == "skipped"


def test_when_drive_does_not_say_the_owner_is_warned_and_told_afterwards(hidden, drive):
    real = drive.access
    drive.access = lambda file_id: [{key: value for key, value in entry.items() if key != "permissionDetails"} for entry in real(file_id)]
    _, shown = filing(hidden, drive, "minutes", "letter")
    assert shown["places"] == [] and {one["reason"] for one in shown["skipped"]} == {"maybe_hidden"}
    job, shown = filing(hidden, drive, "minutes", "letter", end_hidden=True)
    assert all(place["move"]["unclear"] for place in shown["places"]) and len(shown["places"]) == 2
    run(hidden, drive, job)
    done = items(hidden, job)
    assert "sam@partner.example" in done["minutes"]["error_message"].lower() and "can't open this any more" in done["minutes"]["error_message"]
    assert "same people as before the move" in done["letter"]["error_message"]


def roles(place):
    return {one["email"]: (one.get("was"), one["role"]) for one in place["move"]["keeps"]}


@pytest.mark.parametrize("file_id", ["letter", "draft"])
def test_someone_who_can_do_more_in_the_new_folder_is_shown_so(hidden, drive, file_id):
    drive.add("draft", KIM, name="Draft")
    drive.direct["home"] = {KIM["id"]: {**KIM, "role": "writer"}}
    full(hidden, client=drive)
    _, shown = filing(hidden, drive, file_id)
    assert roles(shown["places"][0]) == {KIM["emailAddress"]: ("reader", "writer")}


def test_someone_who_keeps_less_than_the_unseen_folder_gave_is_shown_so(hidden, drive):
    drive.direct["minutes"][SAM["id"]] = {**SAM, "role": "reader"}  # The folder lets Sam edit.
    job, shown = ending(hidden, drive, "minutes")
    assert roles(shown["places"][0])[SAM["emailAddress"]] == ("writer", "reader")
    run(hidden, drive, job)
    assert items(hidden, job)["minutes"]["error_message"] == "Checked in Drive: the access you wanted to end is gone."


def without_details(drive):
    real = drive.access
    drive.access = lambda file_id: [{key: value for key, value in entry.items() if key != "permissionDetails"} for entry in real(file_id)]


def test_a_slow_drive_is_never_taken_for_everyone_keeping_access(hidden, drive):
    without_details(drive)
    job, _ = filing(hidden, drive, "minutes", end_hidden=True)
    move = drive.move_item

    def slow(file_id, to, old):
        drive.freeze(file_id, 99)
        return move(file_id, to, old)
    drive.move_item = slow
    run(hidden, drive, job)
    assert "Google may need a moment" in items(hidden, job)["minutes"]["error_message"]


def test_drive_is_asked_again_when_the_run_ends(hidden, drive):
    without_details(drive)
    job, _ = filing(hidden, drive, "minutes", end_hidden=True)
    move = drive.move_item

    def slow(file_id, to, old):
        drive.freeze(file_id, 99)
        return move(file_id, to, old)
    drive.move_item = slow
    remediation.execute(hidden, drive, job, Settings(), lambda: None, sleep=lambda seconds: drive.lag.clear())
    message = items(hidden, job)["minutes"]["error_message"]
    assert SAM["emailAddress"] in message and "can't open this any more" in message
    assert hidden.execute("SELECT error_message FROM audit_log WHERE job_id = ? AND file_id = 'minutes' ORDER BY id DESC", (job,)).fetchone()[0] == message


def test_someone_taken_off_since_the_preview_is_not_blamed_on_the_folder(hidden, drive):
    drive.direct["letter"][SAM["id"]] = SAM
    full(hidden, client=drive)
    job, _ = filing(hidden, drive, "letter")
    del drive.direct["letter"][SAM["id"]]
    run(hidden, drive, job)
    assert items(hidden, job)["letter"]["error_message"] == "Checked in Drive: everyone you meant to keep can still open it."


def test_the_only_person_taken_off_since_the_preview_is_not_mentioned(hidden, drive):
    job, _ = filing(hidden, drive, "letter")
    drive.direct["letter"].clear()
    run(hidden, drive, job)
    assert drive.items["letter"]["parent"] == "home" and not items(hidden, job)["letter"]["error_message"]


def test_the_last_look_leaves_older_runs_alone(hidden, drive):
    older, _ = filing(hidden, drive, "letter")
    run(hidden, drive, older)
    hidden.execute("UPDATE job_moves SET about = json_set(about, '$.check', json('true'), '$.look', json('true')) WHERE job_id = ?", (older,))  # As if it had been stopped before its end.
    again = remediation.plan(hidden, Request("move", file_ids=["letter"], to_folder="album"))
    run(hidden, drive, again)
    assert drive.items["letter"]["parent"] == "album"
    left = hidden.execute("SELECT json_extract(about, '$.check') FROM job_moves WHERE job_id = ?", (older,)).fetchone()[0]
    assert left == 1


def test_only_what_moved_loses_its_tick(hidden, drive):
    job, shown = filing(hidden, drive, "letter", "report", "lost")
    assert shown["done_with"] == []
    drive.direct["lost"][KIM["id"]] = KIM  # Shared since, so it stays.
    run(hidden, drive, job)
    assert remediation.describe(hidden, remediation.get_job(hidden, job))["done_with"] == ["letter"]


def test_a_ticked_folder_keeps_its_tick_while_something_in_it_is_left(conn, drive):  # noqa: F811
    for name in ("one", "two"):
        drive.add(name, folder=True)
        drive.add(f"{name}-file", KIM, parent=name)
    full(conn, client=drive)
    job = remediation.plan(conn, Request("remove", emails=[KIM["emailAddress"]], file_ids=["one", "two"]))
    drive.errors["delete", "two-file"] = DriveError("refused", 403, {"insufficientFilePermissions"})
    run(conn, drive, job)
    assert remediation.describe(conn, remediation.get_job(conn, job))["done_with"] == ["one"]
    drive.errors.clear()
    again = remediation.plan(conn, Request("remove", emails=[KIM["emailAddress"]], file_ids=["one", "two"]))
    run(conn, drive, again)
    assert remediation.describe(conn, remediation.get_job(conn, again))["done_with"] == ["one", "two"]


# Keeping people whose access a move ends

def leaving(conn, drive, keep, *ids, to="album"):  # noqa: F811
    job = remediation.plan(conn, Request("move", file_ids=list(ids), to_folder=to, keep=keep))
    return job, remediation.describe(conn, remediation.get_job(conn, job))


@pytest.fixture
def shared(drive, conn):  # noqa: F811
    """A folder of mine that lets Sam edit and Kim view, with a file and a folder in it."""
    drive.add("club", SAM, KIM, folder=True, name="Club")
    drive.add("sheet", parent="club", name="Sheet")
    drive.add("trip", parent="club", folder=True, name="Trip")
    drive.add("plan", parent="trip", name="Plan")
    full(conn, client=drive)
    return conn


def given(drive, file_id):
    return {entry["emailAddress"]: entry["role"] for entry in drive.access(file_id) if entry["role"] != "owner"}


def test_nobody_is_kept_unless_chosen(shared, drive):
    job, shown = leaving(shared, drive, None, "sheet")
    assert {one["email"]: (one["role"], one["to"], one["items"]) for one in shown["losing"]} == {SAM["emailAddress"]: ("writer", None, 1), KIM["emailAddress"]: ("reader", None, 1)}
    run(shared, drive, job)
    assert given(drive, "sheet") == {} and not any(change[0] == "add_back" for change in drive.changed)


@pytest.mark.parametrize("file_id", ["sheet", "trip"])
def test_chosen_people_get_their_access_back_with_the_date_kept(shared, drive, file_id):
    drive.redated.add(file_id)
    before = drive.move_details(file_id)["modifiedTime"]
    job, shown = leaving(shared, drive, {SAM["id"]: "reader", KIM["id"]: "writer"}, file_id)
    move = shown["places"][0]["move"]
    assert move["loses"] == [] and roles(shown["places"][0]) == {SAM["emailAddress"]: ("writer", "reader"), KIM["emailAddress"]: (None, "reader")}  # Never more than they had.
    run(shared, drive, job)
    assert given(drive, file_id) == {SAM["emailAddress"]: "reader", KIM["emailAddress"]: "reader"}
    assert drive.move_details(file_id)["modifiedTime"] == before
    assert items(shared, job)[file_id]["error_message"] == "Checked in Drive: everyone you meant to keep can still open it."
    assert [tuple(row) for row in shared.execute("SELECT target_email, old_role, new_role, status FROM audit_log WHERE action = 'keep_access' ORDER BY target_email")] == [
        (KIM["emailAddress"], "reader", "reader", "succeeded"), (SAM["emailAddress"], "writer", "reader", "succeeded")]


def test_someone_the_new_folder_lets_in_with_less_can_stay_an_editor(shared, drive):
    drive.direct["album"][SAM["id"]] = {**SAM, "role": "reader"}
    full(shared, client=drive)
    job, shown = leaving(shared, drive, {SAM["id"]: "writer"}, "sheet")
    assert [one["to"] for one in shown["losing"] if one["email"] == SAM["emailAddress"]] == ["reader"] and roles(shown["places"][0]) == {SAM["emailAddress"]: (None, "writer")}
    run(shared, drive, job)
    assert given(drive, "sheet") == {SAM["emailAddress"]: "writer"}


def test_someone_who_lost_access_since_the_preview_does_not_get_it_back(shared, drive):
    job, _ = leaving(shared, drive, {SAM["id"]: "writer", KIM["id"]: "reader"}, "sheet")
    del drive.direct["club"][KIM["id"]]
    drive.direct["club"][SAM["id"]] = {**SAM, "role": "reader"}
    run(shared, drive, job)
    assert given(drive, "sheet") == {SAM["emailAddress"]: "reader"} and KIM["emailAddress"] not in (items(shared, job)["sheet"]["error_message"] or "")


def test_someone_who_cannot_be_added_back_quietly_is_named(shared, drive):
    job, _ = leaving(shared, drive, {KIM["id"]: "reader"}, "sheet")
    drive.errors["add_back", "sheet"] = DriveError("refused", 400, {"invalidSharingRequest"})
    run(shared, drive, job)
    found = remediation.describe(shared, remediation.get_job(shared, job))
    assert "kim@friend.example couldn't be added back. Google won't add this address without sending an email" in found["problems"][0]["message"]
    assert drive.items["sheet"]["parent"] == "album"


def test_a_run_cut_off_between_moving_and_adding_back_goes_on(shared, drive):
    job, _ = leaving(shared, drive, {SAM["id"]: "writer", KIM["id"]: "reader"}, "sheet")
    drive.errors["add_back", "sheet"] = DriveError("Drive could not be reached.")
    assert run(shared, drive, job) == "paused" and given(drive, "sheet") == {}
    drive.errors.clear()
    assert run(shared, drive, job) == "completed"
    assert given(drive, "sheet") == {SAM["emailAddress"]: "writer", KIM["emailAddress"]: "reader"}


def test_stopping_before_people_are_added_back_says_so(shared, drive):
    job, _ = leaving(shared, drive, {KIM["id"]: "reader"}, "sheet")
    drive.errors["add_back", "sheet"] = DriveError("Drive could not be reached.")
    run(shared, drive, job)
    drive.errors.clear()
    remediation.execute(shared, drive, job, Settings(), lambda: "cancelled", sleep=lambda seconds: None)
    assert given(drive, "sheet") == {} and "stopped before they were added back" in items(shared, job)["sheet"]["error_message"]


def notes(conn, job, file_id="sheet"):  # noqa: F811
    return items(conn, job)[file_id]["error_message"] or ""


def adds(drive):
    return [change for change in drive.changed if change[0] == "add_back"]


def test_access_with_an_end_date_is_never_made_permanent(shared, drive):
    drive.direct["club"][KIM["id"]] = {**KIM, "expirationTime": "2027-03-01T00:00:00.000Z"}
    full(shared, client=drive)
    job, shown = leaving(shared, drive, {KIM["id"]: "reader"}, "sheet")
    assert [(one["expires"], one["temporary"]) for one in shown["losing"] if one["id"] == KIM["id"]] == [("2027-03-01T00:00:00.000Z", 1)]
    assert KIM["id"] in {one["id"] for one in shown["places"][0]["move"]["loses"]}
    run(shared, drive, job)
    assert adds(drive) == []


def test_an_end_date_set_after_the_preview_counts(shared, drive):
    job, _ = leaving(shared, drive, {KIM["id"]: "reader"}, "sheet")
    drive.direct["club"][KIM["id"]] = {**KIM, "expirationTime": "2027-03-01T00:00:00.000Z"}
    run(shared, drive, job)
    assert adds(drive) == [] and "had an end date" in notes(shared, job)


@pytest.mark.parametrize("change", ["elsewhere", "gone", "trashed"])
@pytest.mark.parametrize("stopped", [False, True])
def test_a_run_cut_off_before_adding_back_names_who_was_left_out(shared, drive, change, stopped):
    job, _ = leaving(shared, drive, {SAM["id"]: "writer", KIM["id"]: "reader"}, "sheet")
    drive.errors["add_back", "sheet"] = DriveError("Drive could not be reached.")
    assert run(shared, drive, job) == "paused"
    drive.errors.clear()
    if change == "elsewhere":
        drive.items["sheet"]["parent"] = "trip"
    elif change == "gone":
        del drive.items["sheet"]
    else:
        drive.items["sheet"].update(parent="trip", trashed=True)
    remediation.execute(shared, drive, job, Settings(), lambda: "cancelled" if stopped else None, sleep=lambda seconds: None)
    said = notes(shared, job)
    assert "moved it first" in said and SAM["emailAddress"] in said and KIM["emailAddress"] in said and adds(drive) == []


def test_someone_added_to_the_file_itself_since_the_preview_is_not_lowered(shared, drive):
    job, _ = leaving(shared, drive, {KIM["id"]: "reader"}, "sheet")
    drive.direct["sheet"][KIM["id"]] = {**KIM, "role": "writer"}
    run(shared, drive, job)
    assert given(drive, "sheet") == {KIM["emailAddress"]: "writer"} and adds(drive) == []


def test_someone_lowered_by_hand_during_a_pause_stays_lower(shared, drive):
    job, _ = leaving(shared, drive, {SAM["id"]: "writer"}, "sheet")
    real = drive.add_back

    def lost(*args):
        real(*args)
        raise DriveError("Drive could not be reached.")
    drive.add_back = lost
    assert run(shared, drive, job) == "paused" and given(drive, "sheet") == {SAM["emailAddress"]: "writer"}
    drive.add_back = real
    drive.direct["sheet"][SAM["id"]] = {**SAM, "role": "reader"}
    run(shared, drive, job)
    assert given(drive, "sheet") == {SAM["emailAddress"]: "reader"} and len(adds(drive)) == 1 and "(can view) kept the lower access" in notes(shared, job)


def test_a_slow_drive_does_not_leave_someone_out(shared, drive):
    job, _ = leaving(shared, drive, {KIM["id"]: "reader"}, "sheet")
    move = drive.move_item

    def slow(file_id, *args):
        stale = drive.access(file_id)
        answer = move(file_id, *args)
        drive.stale[file_id], drive.lag[file_id] = stale, 1
        return answer
    drive.move_item = slow
    run(shared, drive, job)
    assert given(drive, "sheet") == {KIM["emailAddress"]: "reader"} and len(adds(drive)) == 1
    assert notes(shared, job).endswith("Checked in Drive: the access you wanted to end is gone.")


ROLES = (None, "reader", "commenter", "writer")


@pytest.mark.parametrize("told", [True, False], ids=["told", "untold"])  # Whether Drive says where access comes from.
@pytest.mark.parametrize("cut", ["whole", "unsent", "lost"])  # Every first request gets no answer, before or after it worked.
def test_everyone_ends_up_as_the_preview_said(conn, drive, cut, told):  # noqa: F811
    """Every mix of access on the file itself, from the old folder and from the new one, for both choices."""
    rank = {role: number for number, role in enumerate(ROLES)}
    grant = lambda role: [{**KIM, "role": role}] if role else []  # noqa: E731
    for old in ROLES[1:]:
        drive.add(f"from-{old}", *grant(old), folder=True)
    for new in ROLES:
        drive.add(f"to-{new}", *grant(new), folder=True)
    mixes = [(own, old, new, keep) for own in ROLES for old in ROLES[1:] for new in ROLES for keep in (None, "reader", "writer")]
    for own, old, new, keep in mixes:
        drive.add(f"{own}-{old}-{new}-{keep}", *grant(own), parent=f"from-{old}")
    if not told:
        without_details(drive)
    full(conn, client=drive)
    real, tried = drive.add_back, set()

    def add_back(file_id, *args):
        if cut == "whole" or file_id in tried:
            return real(file_id, *args)
        tried.add(file_id)
        if cut == "lost":
            real(file_id, *args)
        raise DriveError("Drive could not be reached.")
    drive.add_back = add_back
    for new in ROLES:
        for keep in (None, "reader", "writer"):
            here = [f"{own}-{old}-{new}-{keep}" for own in ROLES for old in ROLES[1:]]
            job, shown = leaving(conn, drive, {KIM["id"]: keep} if keep else None, *here, to=f"to-{new}")
            offered = {place["file_id"]: any(one.get("kept") for one in place["move"]["keeps"]) for place in shown["places"]}
            for _ in range(len(here) + 1):
                if run(conn, drive, job) == "completed":
                    break
            done = items(conn, job)
            for name in here:
                own, old, _, _ = name.split("-")
                had = max(own if own != "None" else None, old, key=rank.get)
                want = max(own if own != "None" else None, new, min(keep, had, key=rank.get) if offered[name] else None, key=rank.get)
                assert given(drive, name).get(KIM["emailAddress"]) == want, name
                assert done[name]["status"] == "succeeded" and "after this run began" not in (done[name]["error_message"] or ""), name


@pytest.mark.parametrize("status", [403, 404])
@pytest.mark.parametrize("always", [False, True])
def test_people_are_named_if_drive_wont_say_who_can_open_it_after_the_move(shared, drive, status, always):
    job, _ = leaving(shared, drive, {KIM["id"]: "reader"}, "sheet")
    move = drive.move_item

    def moved(file_id, *args):
        answer = move(file_id, *args)
        drive.errors["read", file_id] = DriveError("No.", status) if always else [DriveError("No.", status)]
        return answer
    drive.move_item = moved
    run(shared, drive, job)
    assert items(shared, job)["sheet"]["status"] == "succeeded" and drive.items["sheet"]["parent"] == "album"
    if always:
        assert adds(drive) == [] and "It moved" in notes(shared, job) and f"{KIM['emailAddress']} couldn't be added back" in notes(shared, job)
    else:
        assert given(drive, "sheet") == {KIM["emailAddress"]: "reader"}


def test_lower_access_nobody_can_explain_is_left_and_told(shared, drive):
    """A slow Drive hides what the move left Sam with, and never says where access comes from."""
    drive.direct["sheet"][SAM["id"]] = {**SAM, "role": "reader"}
    without_details(drive)
    full(shared, client=drive)
    job, _ = leaving(shared, drive, {SAM["id"]: "writer"}, "sheet")
    move = drive.move_item

    def slow(file_id, *args):
        drive.freeze(file_id, 1)
        return move(file_id, *args)
    drive.move_item = slow
    run(shared, drive, job)
    assert adds(drive) == [] and f"{SAM['emailAddress']} (can view) can do less now than you chose" in notes(shared, job)


def test_a_moved_file_has_a_path_before_the_run_ends(shared, drive):
    job, _ = leaving(shared, drive, None, "sheet", "plan")
    seen = []
    remediation.execute(shared, drive, job, Settings(), lambda: seen.append([row[0] for row in shared.execute("SELECT id FROM files WHERE full_path IS NULL")]), sleep=lambda seconds: None)
    assert seen and not any(seen) and shared.execute("SELECT full_path FROM files WHERE id = 'sheet'").fetchone()[0].endswith("/Sheet")


def test_people_from_an_unseen_folder_can_be_kept(hidden, drive):
    looked = remediation.look_at_people(hidden, drive, ["report"])
    job = remediation.plan(hidden, Request("move", file_ids=["report"], to_new="Mine", end_hidden=True, keep={SAM["id"]: "reader"}), looked)
    run(hidden, drive, job)
    assert given(drive, "report") == {SAM["emailAddress"]: "reader"} and "is gone" in items(hidden, job)["report"]["error_message"]


def test_keeping_is_only_for_moves_and_only_up_to_editing(shared):
    for request in (Request("remove", emails=["kim@friend.example"], keep={"p": "reader"}), Request("move", file_ids=["sheet"], to_new="X", keep={"p": "owner"})):
        with pytest.raises(JobError):
            remediation.plan(shared, request)


# The changed date

@pytest.mark.parametrize("refused", [False, True])
def test_a_move_keeps_the_changed_date(synced, drive, refused):
    drive.redated = {"lost"}
    drive.items["lost"]["extra"]["mimeType"] = "application/vnd.google-apps.document"
    if refused:
        drive.errors["keep_date", "lost"] = DriveError("no", 403, {"x"})
    job = remediation.plan(synced, Request("gather"))
    run(synced, drive, job)
    found = items(synced, job)["lost"]
    assert found["status"] == "succeeded" and (drive.items["lost"]["modified"][:4] == "2026") == refused
    assert (found["error_message"] or "").count("It was 2018-07-01") == refused


DOC = "application/vnd.google-apps.document"
EDITED = "2026-12-20T10:07:00.000Z"


def test_an_edit_during_the_run_keeps_its_date(synced, drive):
    drive.add("second", parent=None, name="Second", mimeType=DOC)
    full(synced, client=drive)
    drive.items["lost"]["extra"]["mimeType"] = DOC
    drive.redated = {"lost", "second"}
    job = remediation.plan(synced, Request("gather"))

    def sleep(seconds):  # Before the second look, somebody edits one. Google dates the other one late, but for the move.
        drive.items["lost"]["modified"], drive.items["second"]["modified"] = EDITED, "2026-12-20T10:00:02.000Z"
    remediation.execute(synced, drive, job, Settings(), lambda: None, sleep=sleep)
    assert drive.items["lost"]["modified"] == EDITED and drive.items["second"]["modified"][:4] == "2018"
    assert "left alone" in items(synced, job)["lost"]["error_message"] and not items(synced, job)["second"]["error_message"]


def test_an_edit_while_paused_keeps_its_date(synced, drive):
    drive.redated, real = {"lost"}, drive.move_item

    def cut_off(*args):
        real(*args)
        drive.move_item = real
        raise DriveError("Drive could not be reached.")
    drive.move_item = cut_off
    job = remediation.plan(synced, Request("gather"))
    assert run(synced, drive, job) == "paused"
    drive.items["lost"]["modified"] = EDITED
    run(synced, drive, job)
    assert drive.items["lost"]["modified"] == EDITED and "it was 2018-07-01" in items(synced, job)["lost"]["error_message"]


def test_a_paused_run_looks_again_when_it_continues(synced, drive):
    drive.add("second", parent=None, name="Second")
    full(synced, client=drive)
    drive.items["lost"]["extra"]["mimeType"] = DOC
    drive.errors["move", "second"] = [DriveError("Drive could not be reached.")]
    job = remediation.plan(synced, Request("gather"))
    assert run(synced, drive, job) == "paused"
    drive.items["lost"]["modified"] = "2026-12-20T10:00:01.000Z"  # Google changed it a moment after the move.
    run(synced, drive, job)
    assert drive.items["lost"]["modified"][:4] == "2018"


@pytest.mark.parametrize("date", ["Sun, 20 Dec 2026 10:00:00 GMT", None])
def test_the_time_of_a_move_is_googles(date):
    class Asked:
        method, uri = "PATCH", "https://drive.example/files/draft"

        def add_response_callback(self, callback):
            self.callback = callback

        def execute(self):
            self.callback({"date": date} if date else {})
            return {"id": "x"}
    service = SimpleNamespace(files=lambda: SimpleNamespace(update=lambda **about: Asked()))
    window = DriveChanger(None, service=service).move_item("x", "to", None)
    assert window is None if date is None else window[0] < "2026-12-20T10:00:00" < window[1] < "2026-12-20T10:00:05"


def synced_name(conn, file_id):
    return conn.execute("SELECT name FROM files WHERE id = ?", (file_id,)).fetchone()[0]


def test_a_group_can_take_files_out_of_an_unseen_folder(hidden, drive):
    full_ids = ["report", "minutes", "letter"]
    remediation.look_at_people(hidden, drive, full_ids)
    held = remediation.describe(hidden, remediation.get_job(hidden, remediation.plan(hidden, Request("file_group", file_ids=full_ids, to_new="2018-07-01 Club"))))
    assert held["total"] == 0 and {one["reason"] for one in held["skipped"]} == {"maybe_hidden"}
    job = remediation.plan(hidden, Request("file_group", file_ids=[*full_ids, "lost"], to_new="2018-07-01 Club", end_hidden=True))
    shown = remediation.describe(hidden, remediation.get_job(hidden, job))
    moving = {place["file_id"]: place["move"] for place in shown["places"]}
    assert moving["report"]["ending"] and not moving["lost"].get("ending") and {one["email"] for one in moving["report"]["loses"]} == {SAM["emailAddress"], LEE}
    assert [(one["file_id"], one["reason"]) for one in shown["skipped"]] == [("letter", "added_directly")]
    run(hidden, drive, job)
    done = items(hidden, job)
    assert [entry["role"] for entry in drive.access("report")] == ["owner"] and "is gone" in done["report"]["error_message"]
    place = drive.items["report"]["parent"]
    assert synced_name(hidden, place) == "2018-07-01 Club" and {drive.items[one]["parent"] for one in ("minutes", "lost")} == {place}


def test_a_group_leaves_a_file_shared_since_its_preview(hidden, drive):
    remediation.look_at_people(hidden, drive, ["report"])
    job = remediation.plan(hidden, Request("file_group", file_ids=["report"], to_new="Club", end_hidden=True))
    drive.direct["report"][KIM["id"]] = KIM
    run(hidden, drive, job)
    assert drive.items["report"]["parent"] == "unseen" and items(hidden, job)["report"]["status"] == "skipped"


@pytest.fixture
def computer(drive, conn):  # noqa: F811
    """A folder like the ones Google Drive keeps for a computer's backup."""
    drive.add("mac", parent=None, folder=True, name="My Computer")
    drive.add("photos", parent="mac", folder=True, name="Photos")
    drive.add("snap", parent="photos", name="Snap")
    full(conn, client=drive)
    return conn


@pytest.mark.parametrize("request_", [Request("gather"), Request("move", file_ids=["mac", "photos", "snap"], to_new="Mine"), Request("move", file_ids=["mac", "photos", "snap"], to_new="Mine", end_hidden=True),
                                      Request("rename", names={"mac": "Other", "photos": "Trip"})])
def test_folders_outside_my_drive_are_never_moved_or_renamed(computer, drive, request_):
    job = remediation.plan(computer, request_)
    shown = remediation.describe(computer, remediation.get_job(computer, job))
    touched = {place["file_id"] for place in shown["places"]}
    assert not touched & {"mac", "photos", "snap"} and {one["reason"] for one in shown["skipped"]} >= {"outside_my_drive"}
    with pytest.raises(JobError):
        remediation.plan(computer, Request("move", file_ids=["lost"], to_folder="photos"))


def test_an_older_preview_cant_move_a_computers_folder(computer, drive, monkeypatch):
    monkeypatch.setattr(moves, "outside", lambda row: False)
    job = remediation.plan(computer, Request("gather"))
    monkeypatch.undo()
    run(computer, drive, job)
    assert drive.items["mac"]["parent"] is None and "outside My Drive" in items(computer, job)["mac"]["error_message"]
    assert items(computer, job)["lost"]["status"] == "succeeded"


def test_a_move_tried_again_keeps_the_first_date_in_history(synced, drive):
    job = remediation.plan(synced, Request("move", file_ids=["photo"], to_folder="home"))
    real, old = drive.move_item, drive.move_details("photo")["modifiedTime"]

    def lost(*args):
        drive.move_item = real
        raise DriveError("Drive could not be reached.")
    drive.move_item = lost
    assert run(synced, drive, job) == "paused"
    drive.items["photo"]["modified"] = "2026-12-19T10:00:00.000Z"
    assert run(synced, drive, job) == "completed"
    message = items(synced, job)["photo"]["error_message"]
    assert old[:10] in message and "2026-12-19" in message and drive.items["photo"]["modified"] == "2026-12-19T10:00:00.000Z"


@pytest.mark.parametrize("request_", [Request("rename", names={"album": "Trip"}), Request("move", file_ids=["photo"], to_folder="home"), Request("move", file_ids=["twin"], to_folder="album")])
def test_a_folder_that_went_into_a_computers_folder_after_the_preview_stays(computer, drive, request_):
    job = remediation.plan(computer, request_)
    drive.items["album"]["parent"] = "photos"
    run(computer, drive, job)
    assert not drive.changed and "outside My Drive" in next(iter(items(computer, job).values()))["error_message"]


def test_nothing_goes_back_inside_a_computers_folder(computer, drive):
    renamed = remediation.plan(computer, Request("rename", names={"album": "Trip"}))
    run(computer, drive, renamed)
    moved = remediation.plan(computer, Request("move", file_ids=["photo"], to_folder="home"))
    run(computer, drive, moved)
    drive.items["album"]["parent"] = "mac"  # Both its name and what was in it are now part of the backup.
    full(computer, client=drive)
    before = len(drive.changed)
    for action, job in (("rename_back", renamed), ("move_back", moved)):
        back = remediation.plan(computer, Request(action, undo_job=job))
        assert [one["reason"] for one in shown(computer, back)["skipped"]] == ["outside_my_drive"]
    assert len(drive.changed) == before
