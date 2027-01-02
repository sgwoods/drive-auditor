"""Phase 3 tests: planning, changing sharing, backups and the page key. Google and the Keychain are replaced throughout."""

import stat
import time

import httplib2
import pytest
from fastapi.testclient import TestClient
from googleapiclient.discovery import build

from app import auth, backup, cli, config, db, deps, main, queries, remediation, secret_store, sync, tasks
from app.access import COOKIE, Access
from app.drive_client import DriveChanger, DriveError
from app.remediation import JobError, Request
from fake_drive import SharingDrive
from test_api import connected
from test_sync import ANYONE, ME, NOW, FakeCredentials, conn, full, home, keychain, user  # noqa: F401

LINK_EDIT = {**ANYONE, "role": "writer"}
SAM = user("sam@partner.example", "writer")
KIM = user("kim@friend.example")
LEE = "lee@other.example"
MYSELF = {**user(ME, "writer"), "id": "p-me-too"}
LOCKED = {"capabilities": {"canShare": False}}


@pytest.fixture
def drive():
    fake = SharingDrive()
    fake.add("trip", ANYONE, SAM, folder=True)
    fake.add("photos", parent="trip", folder=True)
    fake.add("beach", parent="photos")
    fake.add("ticket", LINK_EDIT, parent="trip")   # Also shared by itself, for editing.
    fake.add("map", ANYONE, parent="trip")         # Shared by itself, but looks the same as the folder's link.
    fake.add("lees", parent="trip", owner=LEE)     # Someone else's file inside the folder.
    fake.add("letter", KIM, SAM)
    fake.add("shared", ANYONE, SAM, parent=None, owner=LEE, folder=True, **LOCKED)
    fake.add("mine-inside", parent="shared")
    fake.add("open-theirs", ANYONE, SAM, MYSELF, parent=None, owner=LEE)  # Lee lets editors manage sharing.
    return fake


@pytest.fixture
def synced(conn, drive):  # noqa: F811
    full(conn, client=drive)
    return conn


def items(conn, job_id):  # noqa: F811
    return {row["file_id"]: row for row in conn.execute("SELECT * FROM job_items WHERE job_id = ?", (job_id,))}


def run(conn, drive, job_id, stop=lambda: None):  # noqa: F811
    return remediation.execute(conn, drive, job_id, config.Settings(), stop, sleep=lambda seconds: None)


def statuses(conn, job_id):  # noqa: F811
    return {file_id: row["status"] for file_id, row in items(conn, job_id).items()}


def link_off(*file_ids):
    return Request("remove", link=True, file_ids=list(file_ids))


def has(drive, file_id, permission):
    return permission["id"] in {entry["id"] for entry in drive.access(file_id)}


# Planning

def test_a_plan_changes_nothing_and_covers_what_follows(synced, drive):
    job_id = remediation.plan(synced, link_off("trip"))
    found = items(synced, job_id)
    assert {file_id: row["action"] for file_id, row in found.items()} == {
        "trip": "delete_permission", "photos": "check", "beach": "check", "map": "check", "lees": "check",
        "ticket": "delete_permission"}
    assert drive.changed == []
    shown = remediation.describe(synced, remediation.get_job(synced, job_id))
    assert (shown["status"], shown["total"], shown["place_count"]) == ("dry_run", 6, 2)
    assert [(place["file_id"], place["below"]) for place in shown["places"]] == [("trip", 4), ("ticket", 0)]
    assert [place["reach"] for place in shown["places"]] == ["chosen", "inside"]


def test_choosing_an_item_goes_up_to_where_the_sharing_starts(synced):
    found = items(synced, remediation.plan(synced, link_off("beach")))
    assert found["trip"]["action"] == "delete_permission"
    job = synced.execute("SELECT * FROM jobs").fetchone()
    assert [place["reach"] for place in remediation.describe(synced, job)["places"]] == ["above"]
    assert "ticket" not in found  # Its own separate link was not chosen and does not follow from the folder.


def test_what_google_wont_let_you_change_is_left_alone_with_a_reason(synced):
    job_id = remediation.plan(synced, Request("remove", emails=["SAM@partner.example"]))
    found = items(synced, job_id)
    assert (found["shared"]["action"], found["shared"]["skip_reason"], found["shared"]["status"]) == ("skip", "not_allowed", "skipped")
    assert found["mine-inside"]["skip_reason"] == "not_allowed"
    assert found["letter"]["action"] == "delete_permission"
    job = remediation.get_job(synced, job_id)
    assert (job["total_items"], job["skipped_items"], job["actionable_items"]) == (len(found), 3, len(found) - 3)
    assert found["open-theirs"]["skip_reason"] == "others"  # Google allows it, but it's Lee's.


def test_lowering_access_leaves_out_people_who_are_already_there(synced):
    found = items(synced, remediation.plan(synced, Request("change_role", new_role="reader", link=True, file_ids=["trip"])))
    assert set(found) == {"ticket"} and found["ticket"]["action"] == "update_permission"
    with pytest.raises(JobError, match="nothing to change"):
        remediation.plan(synced, Request("change_role", new_role="reader", emails=[KIM["emailAddress"]]))


@pytest.mark.parametrize("request_", [
    Request("remove"), Request("remove", link=True), Request("remove", emails=["a@b.example"], domain="b.example"),
    Request("remove", link=True, file_ids=[]), Request("change_role", emails=["a@b.example"]),
    Request("remove", new_role="reader", emails=["a@b.example"]), Request("erase", emails=["a@b.example"]),
    Request("change_role", new_role="owner", emails=["a@b.example"]), Request("remove", permission_id="p"),
])
def test_unclear_requests_are_refused(synced, request_):
    with pytest.raises(JobError):
        remediation.plan(synced, request_)


def test_owners_are_never_part_of_a_plan(synced):
    found = items(synced, remediation.plan(synced, Request("remove", emails=[ME])))
    assert {file_id: row["action"] for file_id, row in found.items()} == {"open-theirs": "skip"}
    found = items(synced, remediation.plan(synced, Request("remove", domain="partner.example")))
    assert all(row["old_role"] != "owner" for row in found.values())


def keep(conn, *file_ids):  # noqa: F811
    conn.executemany("INSERT INTO kept_public (file_id, created_at) VALUES (?, '')", [(file_id,) for file_id in file_ids])


def test_removing_someone_from_only_what_you_own(synced, drive):
    job_id = remediation.plan(synced, Request("remove", emails=["sam@partner.example"], owned_only=True))
    found = items(synced, job_id)
    assert found["trip"]["action"] == found["letter"]["action"] == "delete_permission"
    assert "open-theirs" not in found and "shared" not in found
    assert found["mine-inside"]["skip_reason"] == "others_folder"  # Yours, but the access comes from Lee's folder.
    assert found["lees"]["action"] == "check"  # Lee's file loses what your folder gave.
    run(synced, drive, job_id)
    assert not has(drive, "letter", SAM) and has(drive, "open-theirs", SAM)


def test_what_is_public_on_purpose_is_left_alone(synced, drive):
    keep(synced, "ticket")
    job_id = remediation.plan(synced, link_off("trip", "letter"))
    found = items(synced, job_id)
    assert (found["ticket"]["action"], found["ticket"]["skip_reason"]) == ("skip", "kept")
    assert found["trip"]["action"] == "delete_permission"  # The ticket has its own link, so it doesn't need the folder's.
    run(synced, drive, job_id)
    assert has(drive, "ticket", LINK_EDIT) and not has(drive, "beach", ANYONE)


def test_a_folder_keeps_its_link_while_something_inside_needs_it(synced):
    keep(synced, "beach")
    found = items(synced, remediation.plan(synced, link_off("trip")))
    assert {file_id: row["skip_reason"] for file_id, row in found.items()} == {
        **dict.fromkeys(("trip", "photos", "beach", "map", "lees"), "holds_kept"), "ticket": None}
    # Marks are about links. People can still be removed.
    assert items(synced, remediation.plan(synced, Request("remove", emails=["sam@partner.example"])))["trip"]["action"] == "delete_permission"


def test_a_marked_folder_covers_everything_inside(synced):
    keep(synced, "trip")
    found = items(synced, remediation.plan(synced, link_off("trip")))
    assert {row["skip_reason"] for row in found.values()} == {"kept"} and "ticket" in found


# Changing

def test_link_sharing_ends_everywhere_it_was_shown_to(synced, drive):
    job_id = remediation.plan(synced, link_off("trip"))
    assert run(synced, drive, job_id) == "completed"
    assert statuses(synced, job_id) == {
        "trip": "succeeded", "photos": "removed_via_parent", "beach": "removed_via_parent", "lees": "removed_via_parent",
        "ticket": "succeeded", "map": "succeeded"}
    assert drive.changed[0] == ("delete", "trip", "anyoneWithLink")
    for file_id in ("trip", "photos", "beach", "ticket", "map", "lees"):
        assert not has(drive, file_id, ANYONE)
    assert has(drive, "beach", SAM) and has(drive, "shared", ANYONE)
    left = {row[0] for row in synced.execute("SELECT file_id FROM permissions WHERE type = 'anyone'")}
    assert left == {"shared", "mine-inside", "open-theirs"}
    log = synced.execute("SELECT file_id, old_role, status FROM audit_log ORDER BY id").fetchall()
    assert len(log) == 6 and tuple(log[0]) == ("trip", "reader", "succeeded")
    assert synced.execute("SELECT succeeded_items FROM jobs").fetchone()[0] == 6


def test_scores_and_sharing_follow_the_change(synced, drive):
    before = synced.execute("SELECT risk_score, shared FROM files WHERE id = 'letter'").fetchone()
    for person in (SAM, KIM):
        run(synced, drive, remediation.plan(synced, Request("remove", emails=[person["emailAddress"]], file_ids=["letter"])))
    after = synced.execute("SELECT risk_score, shared FROM files WHERE id = 'letter'").fetchone()
    assert (before["risk_score"], before["shared"]) == (20, 1) and (after["risk_score"], after["shared"]) == (0, 0)


def test_lowering_a_person_applies_below(synced, drive):
    job_id = remediation.plan(synced, Request("change_role", new_role="reader", emails=[SAM["emailAddress"]]))
    assert run(synced, drive, job_id) == "completed"
    assert set(drive.changed) == {("reader", "trip", SAM["id"]), ("reader", "letter", SAM["id"])}
    assert statuses(synced, job_id)["beach"] == "changed_via_parent"
    roles = dict(synced.execute("SELECT file_id, role FROM permissions WHERE permission_id = ?", (SAM["id"],)).fetchall())
    assert roles["beach"] == "reader" and roles["shared"] == "writer"


def test_drive_is_read_again_before_each_change(synced, drive):
    job_id = remediation.plan(synced, Request("remove", emails=[SAM["emailAddress"]], file_ids=["letter"]))
    del drive.direct["letter"][SAM["id"]]
    run(synced, drive, job_id)
    assert drive.changed == [] and statuses(synced, job_id) == {"letter": "skipped"}


def for_reason(reason, *file_ids):
    return Request("remove", link=True, file_ids=list(file_ids), others_reason=reason)


def test_sharing_on_other_peoples_things_stays_unless_the_owner_says_why(synced, drive):
    shown = remediation.describe(synced, remediation.get_job(synced, remediation.plan(synced, link_off("open-theirs", "ticket"))))
    assert (shown["total"], [(entry["file_id"], entry["reason"]) for entry in shown["skipped"]]) == (6, [("open-theirs", "others")])
    for wrong in (for_reason("because", "open-theirs"), Request("remove", emails=[SAM["emailAddress"]], others_reason="family")):
        with pytest.raises(JobError):
            remediation.plan(synced, wrong)
    # Given away between the preview and the change.
    drive.direct["letter"]["p-me-too"] = dict(MYSELF)
    job_id = remediation.plan(synced, Request("remove", emails=[SAM["emailAddress"]], file_ids=["letter"]))
    drive.items["letter"]["owner"] = LEE
    run(synced, drive, job_id)
    assert drive.changed == [] and "owns this now" in items(synced, job_id)["letter"]["error_message"]


def test_sharing_on_other_peoples_files_changes_for_a_reason_where_google_allows_it(synced, drive):
    drive.add("lees-own-link", ANYONE, MYSELF, parent="trip", owner=LEE)
    full(synced, client=drive)
    job_id = remediation.plan(synced, for_reason("family", "trip", "open-theirs", "shared"))
    shown = remediation.describe(synced, remediation.get_job(synced, job_id))
    assert shown["others"] == [{"owner": LEE, "count": 3}]
    places = {place["file_id"]: place for place in shown["places"]}
    assert (places["open-theirs"]["owner"], places["open-theirs"]["owned_by_me"]) == (LEE, 0)
    assert (places["trip"]["below"], places["trip"]["below_others"]) == (5, 2)
    assert [(entry["name"], entry["owner"], entry["reason"], entry["count"]) for entry in shown["skipped"]] == [
        ("shared", LEE, "not_allowed", 2)]
    assert run(synced, drive, job_id) == "completed"
    assert not has(drive, "open-theirs", ANYONE) and not has(drive, "lees-own-link", ANYONE) and has(drive, "shared", ANYONE)


def test_your_own_way_in_is_never_removed(synced, drive):
    drive.add("only-by-link", LINK_EDIT, parent=None, owner=LEE)
    full(synced, client=drive)
    found = items(synced, remediation.plan(synced, link_off("only-by-link")))
    assert found["only-by-link"]["skip_reason"] == "own_access"
    found = items(synced, remediation.plan(synced, Request("remove", permission_id="p-me-too", file_ids=["open-theirs"])))
    assert found["open-theirs"]["skip_reason"] == "own_address"
    job_id = remediation.plan(synced, for_reason("personal", "open-theirs"))
    del drive.direct["open-theirs"]["p-me-too"]  # Lee took it away after the preview.
    run(synced, drive, job_id)
    assert drive.changed == [] and statuses(synced, job_id) == {"open-theirs": "skipped"}


def test_an_item_google_wont_show_is_not_called_a_failure(synced, drive):
    job_id = remediation.plan(synced, link_off("trip"))
    drive.errors["read", "lees"] = DriveError("refused", 403, {"insufficientFilePermissions"})
    assert run(synced, drive, job_id) == "completed"
    assert statuses(synced, job_id)["lees"] == "skipped" and remediation.get_job(synced, job_id)["failed_items"] == 0


def test_an_item_that_changed_hands_is_left_alone(synced, drive):
    job_id = remediation.plan(synced, Request("remove", emails=[SAM["emailAddress"]], file_ids=["letter"]))
    drive.items["letter"].update(owner=LEE, extra=LOCKED)
    run(synced, drive, job_id)
    assert drive.changed == [] and statuses(synced, job_id) == {"letter": "skipped"}
    assert synced.execute("SELECT COUNT(*) FROM permissions WHERE file_id = 'letter' AND permission_id = ?", (SAM["id"],)).fetchone()[0]


def test_a_missing_item_is_not_recorded_as_fixed(synced, drive):
    job_id = remediation.plan(synced, link_off("trip"))
    del drive.items["map"]
    run(synced, drive, job_id)
    assert statuses(synced, job_id)["map"] == "skipped"


def test_not_found_on_a_change_is_checked_before_it_counts(synced, drive):
    job_id = remediation.plan(synced, link_off("ticket"))
    drive.errors["delete", "ticket"] = DriveError("not found", 404)
    run(synced, drive, job_id)
    assert statuses(synced, job_id)["ticket"] == "failed" and has(drive, "ticket", ANYONE)
    assert synced.execute("SELECT COUNT(*) FROM permissions WHERE file_id = 'ticket' AND type = 'anyone'").fetchone()[0] == 1


def test_it_waits_for_drive_to_catch_up(synced, drive):
    job_id = remediation.plan(synced, link_off("trip"))
    drive.freeze("beach", 2)
    assert run(synced, drive, job_id) == "completed"
    assert statuses(synced, job_id)["beach"] == "removed_via_parent"


def test_access_that_never_goes_away_is_reported(synced, drive):
    job_id = remediation.plan(synced, link_off("trip"))
    drive.freeze("beach", 99)
    assert run(synced, drive, job_id) == "completed"
    shown = remediation.describe(synced, remediation.get_job(synced, job_id))
    assert shown["failed"] == 1 and shown["problems"][0]["file_id"] == "beach"


def test_one_refusal_does_not_stop_the_rest(synced, drive):
    job_id = remediation.plan(synced, link_off("trip"))
    drive.errors["delete", "ticket"] = DriveError("refused", 403, {"insufficientFilePermissions"})
    assert run(synced, drive, job_id) == "completed"
    assert statuses(synced, job_id)["ticket"] == "failed" and statuses(synced, job_id)["map"] == "succeeded"


@pytest.mark.parametrize("error", [DriveError("offline"), DriveError("slow", 403, {"sharingRateLimitExceeded"}), DriveError("down", 503)])
def test_trouble_reaching_google_pauses_and_can_continue(synced, drive, error):
    job_id = remediation.plan(synced, link_off("trip"))
    drive.errors["delete", "ticket"] = [error]
    assert run(synced, drive, job_id) == "paused"
    job = remediation.get_job(synced, job_id)
    assert job["status"] == "paused" and job["message"]
    assert run(synced, drive, job_id) == "completed"
    assert len(drive.changed) == len(set(drive.changed)) == 3
    assert remediation.get_job(synced, job_id)["succeeded_items"] == 6


def test_pause_and_cancel_stop_between_items(synced, drive):
    job_id = remediation.plan(synced, link_off("trip"))
    assert run(synced, drive, job_id, lambda: "paused" if drive.changed else None) == "paused"
    assert len(drive.changed) == 1
    assert run(synced, drive, job_id, lambda: "cancelled") == "cancelled"
    assert len(drive.changed) == 1 and remediation.get_job(synced, job_id)["completed_at"]


def test_a_crash_after_drive_changed_is_found_out(synced, drive):
    job_id = remediation.plan(synced, link_off("trip"))
    remediation.set_status(synced, job_id, "running")

    def crash(*change):
        raise KeyboardInterrupt
    drive.after = crash
    with pytest.raises(KeyboardInterrupt):
        run(synced, drive, job_id)
    drive.after = None
    assert remediation.get_job(synced, job_id)["status"] == "paused"
    synced.execute("UPDATE jobs SET status = 'running'")  # As it would be if the Mac had lost power.
    assert statuses(synced, job_id)["trip"] == "started"
    remediation.recover(synced, config.Settings())
    assert remediation.get_job(synced, job_id)["status"] == "paused"
    assert run(synced, drive, job_id) == "completed"
    assert statuses(synced, job_id)["trip"] == "succeeded"
    assert drive.changed.count(("delete", "trip", "anyoneWithLink")) == 1
    assert synced.execute("SELECT COUNT(*) FROM audit_log WHERE file_id = 'trip'").fetchone()[0] == 1


def test_the_changer_sends_only_the_change(monkeypatch):
    sent = []

    class Call:
        method, uri = "PATCH", "https://drive.example/permissions/p"

        def __init__(self, name, **kwargs):
            sent.append((name, kwargs))

        def add_response_callback(self, callback):
            pass

        def execute(self):
            return {"ownedByMe": True, "capabilities": {"canShare": True}, "permissions": [ANYONE]}

    class Service:
        def permissions(self):
            return type("P", (), {"delete": lambda s, **k: Call("delete", **k), "update": lambda s, **k: Call("update", **k)})()

        def files(self):
            return type("F", (), {"get": lambda s, **k: Call("get", **k)})()
    client = DriveChanger(None, 1000, 1000, service=Service())
    assert client.current_access("a") == (True, True, [ANYONE])
    client.delete_permission("a", "p")
    client.update_role("a", "p", "reader")
    assert "alt" not in sent[0][1] and "ownedByMe" in sent[0][1]["fields"]
    assert sent[1] == ("delete", {"fileId": "a", "permissionId": "p", "supportsAllDrives": True})
    assert sent[2][1]["body"] == {"role": "reader"}


def test_copies_are_asked_for_once_and_carry_comments():
    sent = []

    class Http:
        def request(self, uri, method="GET", body=None, **rest):
            sent.append((method, uri, body))
            return httplib2.Response({"status": 500}), b"{}"
    client = DriveChanger(None, 1000, 1000, service=build("drive", "v3", http=Http(), cache_discovery=False))
    with pytest.raises(DriveError):
        client.copy_file("a", "Plan", "folder", {"driveAuditorCopyOf": "a"})
    with pytest.raises(DriveError):
        client.create_folder("Archive", None, {"driveAuditorFolder": "archive"})
    assert [method for method, _, _ in sent] == ["POST", "POST"]  # No answer may still mean it worked.
    assert "copyComments=true" in sent[0][1] and "ignoreDefaultVisibility=true" in sent[0][1]
    assert '"parents": ["folder"]' in sent[0][2] and "permissions" not in sent[0][2]


# Own copies

def copy(**choice):
    return Request("copy", **choice)


def test_copies_go_in_one_archive_with_their_folders(synced, drive):
    drive.add("notes", parent="trip", owner=LEE, name="Notes")
    full(synced, client=drive)
    job_id = remediation.plan(synced, copy(emails=[LEE.upper()]))
    shown = remediation.describe(synced, remediation.get_job(synced, job_id))
    assert {place["file_id"] for place in shown["places"]} == {"lees", "notes", "open-theirs"}
    assert (shown["action"], shown["who"], shown["already"], drive.made) == ("copy", [LEE], 0, {})
    assert run(synced, drive, job_id) == "completed"
    owner = "Lee Example (lee@other.example)"
    copies = {row["original_id"]: row["copy_id"] for row in synced.execute("SELECT * FROM copies")}
    assert drive.where(copies["notes"]) == ["Drive Auditor archive", owner, "trip", "Notes"]
    assert drive.where(copies["open-theirs"]) == ["Drive Auditor archive", owner, "open-theirs"]
    assert sum(made.startswith("folder") for made in drive.made) == 3
    assert [change[0] for change in drive.changed] == ["copy"] * 3  # Nobody's sharing changed.
    log = synced.execute("SELECT * FROM audit_log WHERE file_id = 'notes'").fetchone()
    assert log["action"] == "copy_file" and copies["notes"] in log["error_message"]
    with pytest.raises(JobError, match="already have a copy"):
        remediation.plan(synced, copy(emails=[LEE]))


def test_a_copy_that_is_gone_can_be_made_again(synced, drive):
    run(synced, drive, remediation.plan(synced, copy(file_ids=["lees"])))
    synced.execute("UPDATE copies SET copied_at = '2020-01-01T00:00:00+00:00'")
    full(synced, client=drive)  # This sync doesn't find the copy.
    assert set(items(synced, remediation.plan(synced, copy(file_ids=["lees"])))) == {"lees"}


def test_a_new_copy_shows_without_a_sync(synced, drive):
    before = synced.execute("SELECT COUNT(*) FROM files").fetchone()[0]
    run(synced, drive, remediation.plan(synced, copy(file_ids=["lees"])))
    made, path, mine = synced.execute("SELECT f.id, f.full_path, f.owned_by_me FROM files f JOIN copies c ON c.copy_id = f.id").fetchone()
    assert path == "/" + "/".join(drive.where(made)) and mine
    assert synced.execute("SELECT COUNT(*) FROM files").fetchone()[0] == before + 4  # The archive, Lee's folder, trip and the copy.
    listed = {item["id"]: item for item in queries._with_access(synced, synced.execute("SELECT * FROM files").fetchall())}
    original, own = listed["lees"], listed[made]
    assert (original["copy_id"], original["copy_of"], own["copy_id"], own["copy_of"]) == (made, None, None, LEE)
    detail = queries.file_detail(synced, "lees")
    assert (detail["copy_path"], detail["copy_folder_id"]) == (path, drive.made[made]["parent"])
    place, = remediation.describe(synced, synced.execute("SELECT * FROM jobs").fetchone())["places"]
    assert (place["copy_path"], place["copy_folder_id"]) == (path, drive.made[made]["parent"])
    assert queries.own_copies(synced)["items"][0]["copy_path"] == path


def test_a_copy_counts_even_if_it_cant_be_shown_yet(synced, drive):
    drive.errors["show", "copy-3"] = DriveError("unreachable")
    job_id = remediation.plan(synced, copy(file_ids=["lees"]))
    assert run(synced, drive, job_id) == "completed" and statuses(synced, job_id) == {"lees": "succeeded"}
    assert queries.file_detail(synced, "lees")["copy_id"] == "copy-3" and queries.file_detail(synced, "lees")["copy_path"] is None


def test_copying_a_folder_takes_only_other_peoples_files(synced):
    assert set(items(synced, remediation.plan(synced, copy(file_ids=["trip"])))) == {"lees"}
    with pytest.raises(JobError, match="nothing to copy"):
        remediation.plan(synced, copy(file_ids=["letter"]))


def test_a_copy_without_an_answer_is_not_made_twice(synced, drive):
    drive.unsure = 1
    job_id = remediation.plan(synced, copy(emails=[LEE]))
    assert run(synced, drive, job_id) == "paused"
    assert run(synced, drive, job_id) == "completed"
    assert sorted(change[1] for change in drive.changed) == ["lees", "open-theirs"]
    assert set(statuses(synced, job_id).values()) == {"succeeded"}


def test_files_that_cant_be_copied_are_reported(synced, drive):
    drive.items["lees"]["extra"]["canCopy"] = False
    drive.errors["details", "open-theirs"] = DriveError("gone", 404)
    job_id = remediation.plan(synced, copy(emails=[LEE]))
    assert run(synced, drive, job_id) == "completed" and drive.made == {}
    assert statuses(synced, job_id) == {"lees": "skipped", "open-theirs": "skipped"}


def test_full_storage_pauses(synced, drive):
    drive.errors["copy", "lees"] = [DriveError("full", 403, {"storageQuotaExceeded"})]
    job_id = remediation.plan(synced, copy(file_ids=["lees"]))
    assert run(synced, drive, job_id) == "paused"
    assert "storage is full" in remediation.get_job(synced, job_id)["message"]
    assert run(synced, drive, job_id) == "completed"



def leave(*file_ids):
    return Request("leave", file_ids=list(file_ids))


@pytest.fixture
def copied(synced, drive):
    """Kim's report, shared with this account by name, with a copy already made."""
    drive.add("report", MYSELF, parent=None, owner=LEE, **LOCKED)
    full(synced, client=drive)
    run(synced, drive, remediation.plan(synced, copy(file_ids=["report"])))
    drive.changed.clear()
    return synced.execute("SELECT copy_id FROM copies WHERE original_id = 'report'").fetchone()[0]


def test_only_a_copied_file_of_someone_else_can_be_left(copied, synced, drive):
    job_id = remediation.plan(synced, leave("report", "open-theirs", "shared", "letter"))
    shown = remediation.describe(synced, remediation.get_job(synced, job_id))
    assert [place["file_id"] for place in shown["places"]] == ["report"] and shown["places"][0]["copy_id"] == copied
    assert {item["file_id"]: item["reason"] for item in shown["skipped"]} == {
        "open-theirs": "no_copy", "shared": "not_a_file", "letter": "yours"}
    assert run(synced, drive, job_id) == "completed"
    assert drive.changed == [("delete", "report", "p-me-too")]
    kept = synced.execute("SELECT * FROM copies WHERE original_id = 'report'").fetchone()
    assert kept["left_at"] and kept["owner_email"] == LEE and kept["path"] and kept["copy_id"] == copied
    log = synced.execute("SELECT action, status FROM audit_log WHERE file_id = 'report' ORDER BY id DESC").fetchone()
    assert tuple(log) == ("leave_file", "succeeded")


@pytest.mark.parametrize("trouble, says", [
    (lambda d, c: d.made[c].update(trashed=True), "couldn't be found"),
    (lambda d, c: d.made.pop(c), "couldn't be found"),
    (lambda d, c: d.made[c].update(notes={"driveAuditorCopyOf": "other"}), "couldn't be found"),
    (lambda d, c: d.made[c].update(extra={"ownedByMe": False}), "couldn't be found"),
    (lambda d, c: d.items["report"]["extra"].update(modifiedTime="2026-12-21T10:00:00.000Z"), "changed since"),
    (lambda d, c: (d.items["report"]["extra"].update(md5Checksum="a"), d.made[c].update(extra={"md5Checksum": "b"})), "changed since"),
    (lambda d, c: d.items["report"].update(owner=None), "own this now"),
    (lambda d, c: d.direct["report"].clear(), "aren't named"),
    (lambda d, c: d.errors.update({("delete", "report"): DriveError("no", 403, {"insufficientFilePermissions"})}), "doesn't let you leave"),
])
def test_nothing_is_left_unless_drive_confirms_the_copy(copied, synced, drive, trouble, says):
    job_id = remediation.plan(synced, leave("report"))
    trouble(drive, copied)
    run(synced, drive, job_id)
    row = items(synced, job_id)["report"]
    assert row["status"] == "skipped" and says in row["error_message"] and drive.changed == []
    assert synced.execute("SELECT left_at FROM copies").fetchone()[0] is None


def test_leaving_works_when_google_hides_the_sharing(copied, synced, drive):
    drive.items["report"]["extra"].update(hidden=True, md5Checksum="a", modifiedTime="2026-12-21T10:00:00.000Z")
    drive.made[copied]["extra"] = {"md5Checksum": "a"}  # The same contents, whenever it was last touched.
    drive.items["report"]["extra"]["capabilities"] = {"canShare": True}
    run(synced, drive, remediation.plan(synced, leave("report")))
    assert drive.changed == [("delete", "report", "p-me-too")]


def test_leaving_is_confirmed_after_an_interruption(copied, synced, drive):
    job_id = remediation.plan(synced, leave("report"))

    def crash(*change):
        drive.items.pop("report")
        raise KeyboardInterrupt
    drive.after = crash
    with pytest.raises(KeyboardInterrupt):
        run(synced, drive, job_id)
    drive.after = None
    assert run(synced, drive, job_id) == "completed"
    assert items(synced, job_id)["report"]["error_message"].startswith("Confirmed")
    assert synced.execute("SELECT left_at FROM copies").fetchone()[0]


def copy_leave(*file_ids):
    return Request("copy_leave", file_ids=list(file_ids))


SHORTCUT = "application/vnd.google-apps.shortcut"


@pytest.fixture
def album(synced, drive):
    """Lee's folder, shared with this account by name, with a folder, a shortcut and one of this account's own files inside."""
    drive.add("album", MYSELF, parent=None, owner=LEE, folder=True, name="Album", **LOCKED)
    drive.add("older", parent="album", owner=LEE, folder=True, name="Older")
    drive.add("one", parent="album", owner=LEE, name="One")
    drive.add("two", parent="older", owner=LEE, name="Two")
    drive.add("pointer", parent="older", owner=LEE, name="Pointer", mimeType=SHORTCUT)
    drive.add("my-own", parent="album", name="My own")
    full(synced, client=drive)
    return synced


def test_a_folder_is_copied_whole_before_it_is_left(album, drive):
    job_id = remediation.plan(album, copy_leave("album"))
    shown = remediation.describe(album, remediation.get_job(album, job_id))
    assert (shown["type"], shown["total"], shown["copy_count"], shown["mine_inside"], shown["already"]) == ("copy_leave", 3, 2, 1, 0)
    assert shown["places"][0]["file_id"] == "album" and shown["places"][0]["leaving"]
    assert [(entry["file_id"], entry["reason"]) for entry in shown["skipped"]] == [("pointer", "shortcut")]
    assert run(album, drive, job_id) == "completed"
    assert sorted(change[1] for change in drive.changed[:2]) == ["one", "two"] and drive.changed[2:] == [("delete", "album", "p-me-too")]
    assert album.execute("SELECT needs_full_sync FROM sync_state").fetchone()[0]
    assert not album.execute("SELECT COUNT(*) FROM permissions WHERE permission_id = 'p-me-too' AND file_id IN ('album', 'one', 'two', 'older')").fetchone()[0]
    copies = dict(album.execute("SELECT original_id, copy_id FROM copies").fetchall())
    assert drive.where(copies["two"])[-3:] == ["Album", "Older", "Two"]


@pytest.mark.parametrize("trouble", [
    lambda d: d.add("new", parent="older", owner=LEE, name="Added since the sync"),
    lambda d: d.items["two"]["extra"].update(canCopy=False),
    lambda d: d.items["one"]["extra"].update(modifiedTime="2026-12-29T10:00:00.000Z"),
])
def test_a_folder_stays_until_every_file_in_it_is_saved(album, drive, trouble):
    job_id = remediation.plan(album, copy_leave("album"))
    trouble(drive)
    assert run(album, drive, job_id) == "completed"
    row = items(album, job_id)["album"]
    assert row["status"] == "skipped" and "no up-to-date copy" in row["error_message"]
    assert "p-me-too" in drive.direct["album"] and not album.execute("SELECT needs_full_sync FROM sync_state").fetchone()[0]


def test_files_that_block_copying_keep_the_folder(album, drive):
    drive.direct["album"]["p-me-too"]["role"] = "reader"
    drive.items["two"]["extra"]["copyRequiresWriterPermission"] = True
    full(album, client=drive)
    found = items(album, remediation.plan(album, copy_leave("album")))
    assert {key: row["skip_reason"] for key, row in found.items()} == {"one": None, "two": "no_copying", "pointer": "shortcut", "album": "not_all_copied"}


def test_leaving_is_explained_where_it_isnt_possible(album, drive):
    drive.add("by-link", LINK_EDIT, parent=None, owner=LEE)
    full(album, client=drive)
    for action in ("copy_leave", "abandon"):
        found = items(album, remediation.plan(album, Request(action, file_ids=["one", "by-link", "letter"])))
        assert {key: row["skip_reason"] for key, row in found.items()} == {"one": "through_folder", "by-link": "not_named", "letter": "yours"}
        with pytest.raises(JobError):
            remediation.plan(album, Request(action, emails=[LEE], file_ids=["one"]))


def test_removing_yourself_without_a_copy_only_covers_what_was_chosen(album, drive):
    drive.add("report", MYSELF, parent=None, owner=LEE, name="Report")
    full(album, client=drive)
    job_id = remediation.plan(album, Request("abandon", file_ids=["album"]))
    shown = remediation.describe(album, remediation.get_job(album, job_id))
    assert (shown["total"], shown["copy_count"], shown["inside"], shown["mine_inside"]) == (1, 0, 3, 1)
    assert run(album, drive, job_id) == "completed"
    assert drive.changed == [("delete", "album", "p-me-too")] and drive.made == {} and "p-me-too" in drive.direct["report"]
    log = album.execute("SELECT action, status, error_message FROM audit_log WHERE file_id = 'album'").fetchone()
    assert tuple(log) == ("abandon_file", "succeeded", f"Owned by {LEE}: https://drive.google.com/open?id=album")


def test_the_list_of_copies_remembers_what_was_left(api, drive):
    drive.add("report", MYSELF, parent=None, owner=LEE, name="Yearly report")
    ready(api)
    tasks.run_sync("me", "full")

    def do(**body):
        shown = api.post("/api/jobs/plan", json=body).json()
        finish(api, api.post(f"/api/jobs/{shown['id']}/execute", json={"total": shown["total"]}))

    def only(**params):
        found = api.get("/api/own-copies", params=params).json()
        return found["items"][0] if found["total"] == 1 else found["total"]
    assert only() == 0
    do(action="copy", file_ids=["report"])
    assert only(search="YEARLY lee@")["can_leave"] and only(state="left") == 0
    assert api.get("/api/files/report").json()["copy_id"] == only()["copy_id"]
    do(action="leave", file_ids=["report"])
    row = only(state="left")
    assert row["left_at"] and not row["can_leave"] and row["owner"] == LEE and only(state="kept") == 0
    drive.items.pop("report")
    with deps.writer("me") as conn:  # As if the next sync came a day later.
        conn.execute("UPDATE copies SET copied_at = '2026-12-01T00:00:00Z', left_at = '2026-12-02T00:00:00Z'")
    tasks.run_sync("me", "full")
    assert only(state="left")["name"] == "Yearly report" and not only()["original_there"]
    assert not only()["copy_there"]  # The stand-in doesn't list what this tool made, so the copy looks deleted.
    drive.add("report", MYSELF, parent=None, owner=LEE, name="Yearly report")
    tasks.run_sync("me", "full")
    assert only(state="left") == 0  # Shared again.


@pytest.mark.parametrize("request_", [copy(), copy(emails=[LEE], file_ids=["lees"]), copy(link=True, file_ids=["lees"]),
                                      Request("remove", group="Family")])
def test_unclear_copies_are_refused(synced, request_):
    with pytest.raises(JobError):
        remediation.plan(synced, request_)


# Backups

@pytest.fixture
def saved(synced, keychain, tmp_path):  # noqa: F811
    config.ensure_home()
    config.write_private_json(config.meta_path("test"), {"slug": "test", "email": ME, "label": "Test", "created_at": "x"})
    folder = tmp_path / "elsewhere"
    folder.mkdir()
    config.save_setting("backup_folder", str(folder))
    secret_store.set_backup_code(backup.new_code())
    return folder


def test_a_backup_is_encrypted_private_and_restores(saved, synced, drive, keychain):  # noqa: F811
    run(synced, drive, remediation.plan(synced, link_off("trip")))
    path = backup.create("test")
    assert path.parent == saved and stat.S_IMODE(path.stat().st_mode) == 0o600
    assert ME.encode() not in path.read_bytes() and b"SQLite" not in path.read_bytes()
    code = secret_store.get_backup_code()
    found = backup.inspect(path, code.lower().replace("-", " "))
    assert (found["files"], found["changes"]) == (10, 6)

    synced.execute("DELETE FROM files")
    synced.execute("DELETE FROM audit_log")
    backup.restore(path, code)
    assert synced.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 10
    assert synced.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == 6
    assert synced.execute("SELECT needs_full_sync FROM sync_state").fetchone()[0] == 1
    assert list((config.profile_dir("test") / "snapshots").glob("*before_restore.db"))
    assert config.permission_problems() == []


def test_a_backup_restores_on_an_empty_mac(saved, synced, monkeypatch, tmp_path):
    path, code = backup.create("test"), secret_store.get_backup_code()
    monkeypatch.setenv("DRIVE_AUDITOR_HOME", str(tmp_path / "new-mac"))
    backup.restore(path, code)
    assert auth.get_profile("test")["email"] == ME
    with db.connect_readonly(config.db_path("test")) as copy:
        assert copy.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 10
    assert config.permission_problems() == []


def test_wrong_codes_damage_and_other_accounts_are_refused(saved, synced):
    path, code = backup.create("test"), secret_store.get_backup_code()
    for wrong in (backup.new_code(), code[:-5], ""):
        with pytest.raises(backup.BackupError):
            backup.restore(path, wrong)
    blob = bytearray(path.read_bytes())
    blob[-40] ^= 1
    bad = path.with_name("bad.dabackup")
    bad.write_bytes(blob)
    with pytest.raises(backup.BackupError, match="damaged"):
        backup.restore(bad, code)
    config.write_private_json(config.meta_path("test"), {"slug": "test", "email": "someone@else.example"})
    with pytest.raises(backup.BackupError, match="another account"):
        backup.restore(path, code)
    assert synced.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 10


def test_a_damaged_database_is_set_aside_on_restore(saved, synced):
    path, code = backup.create("test"), secret_store.get_backup_code()
    synced.close()
    for part in config.profile_dir("test").glob("drive.db*"):
        part.write_bytes(b"not a database" * 400)
    backup.restore(path, code)
    with db.connect_readonly(config.db_path("test")) as copy:
        assert copy.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 10
    assert list((config.profile_dir("test") / "snapshots").glob("*_damaged.db"))


def test_backup_folders(saved, home, tmp_path):  # noqa: F811
    with pytest.raises(backup.BackupError):
        backup.check_folder(home / "inside")
    with pytest.raises(backup.BackupError):
        backup.check_folder(tmp_path / "missing" / "folder")
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    with pytest.raises(backup.BackupError):
        backup.check_folder(tmp_path / "repo" / "b")
    saved.rename(tmp_path / "unplugged")
    with pytest.raises(backup.BackupError, match="isn't available"):
        backup.create("test")


def test_only_old_backups_of_this_account_are_removed(saved, monkeypatch):
    monkeypatch.setattr(backup, "KEEP_BACKUPS", 2)
    other = saved / "drive-auditor-test-two-20200101T000000Z.dabackup"
    other.write_text("keep")
    (saved / "notes.txt").write_text("keep")
    made = [backup.create("test") for _ in range(3)]
    assert sorted(path.name for path in saved.iterdir()) == sorted([other.name, "notes.txt", made[1].name, made[2].name])


def test_the_last_backup_of_each_day_is_kept_as_well(saved, monkeypatch):
    from datetime import datetime, timedelta, timezone
    monkeypatch.setattr(backup, "KEEP_BACKUPS", 2)
    noon = datetime.now().astimezone().replace(hour=12, minute=0, second=0, microsecond=0)

    def old(days, hour):
        at = (noon - timedelta(days=days)).replace(hour=hour).astimezone(timezone.utc)
        path = saved / f"drive-auditor-test-{at.strftime('%Y%m%dT%H%M%S%fZ')}.dabackup"
        path.write_bytes(b"x" * 100)
        return path

    morning, evening, before, ancient = old(3, 8), old(3, 20), old(9, 8), old(backup.KEEP_DAYS + 5, 8)
    today = [backup.create("test") for _ in range(4)]
    assert set(saved.iterdir()) == {evening, before, *today[2:]}
    assert not morning.exists() and not ancient.exists()
    monkeypatch.setattr(backup, "KEEP_BYTES", sum(path.stat().st_size for path in today[2:]) + 1100)
    before.write_bytes(b"x" * 5000)
    newest = backup.create("test")  # Not enough room for the oldest one any more.
    assert set(saved.iterdir()) == {evening, today[3], newest}


def test_backup_commands(synced, keychain, monkeypatch, tmp_path, capsys):  # noqa: F811
    config.write_private_json(config.meta_path("test"), {"slug": "test", "email": ME, "label": "T", "created_at": "x"})
    monkeypatch.setattr(backup, "new_code", lambda: "-".join(["ABCD"] * 7 + ["WXYZ"]))
    monkeypatch.setattr("builtins.input", lambda text: "nope")
    monkeypatch.setenv("HOME", str(tmp_path))
    assert cli.main(["backup", "setup"]) == 1 and "iCloud Drive isn't turned on" in capsys.readouterr().err
    (tmp_path / "Library/Mobile Documents/com~apple~CloudDocs").mkdir(parents=True)
    folder = str(tmp_path / "safe")
    assert cli.main(["backup", "setup", folder]) == 1 and secret_store.get_backup_code() is None
    monkeypatch.setattr("builtins.input", lambda text: "wxyz")
    assert cli.main(["backup", "setup", folder]) == 0 and "own disk" in capsys.readouterr().out
    assert cli.main(["backup", "setup"]) == 0  # The same code goes on working in a new place.
    assert "own disk" not in capsys.readouterr().out
    assert backup.newest("test").parent.name == "Drive Auditor Backups"
    assert cli.main(["backup", "check"]) == 0 and "restores correctly" in capsys.readouterr().out
    monkeypatch.setattr("builtins.input", lambda text: "no")
    path = str(backup.newest("test"))
    assert cli.main(["backup", "restore", path]) == 1
    monkeypatch.setattr("builtins.input", lambda text: "yes")
    monkeypatch.setattr(cli.getpass, "getpass", lambda text: "ABCD" * 7 + "WXYZ")
    assert cli.main(["backup", "restore", path, "--type-code"]) == 0


# The page

def test_the_page_needs_its_key(home, keychain):  # noqa: F811
    links = []
    access = Access(links.append)
    client = TestClient(main.create_app(access), base_url="http://127.0.0.1:8765", follow_redirects=False)
    assert client.get("/api/profiles").status_code == 401
    assert client.get("/open", params={"key": "guess"}).status_code == 403
    first = access.link_key
    opened = client.get("/open", params={"key": first})
    assert opened.status_code == 303 and opened.headers["location"] == "/"
    cookie = opened.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert client.get("/api/profiles").status_code == 200
    other = TestClient(main.create_app(access), base_url="http://127.0.0.1:8765")
    assert other.get("/open", params={"key": first}).status_code == 403  # Each link works once.
    assert links == [access.link_key] and links[0] != first
    other.cookies.set(COOKIE, "guess")
    assert other.get("/api/profiles").status_code == 401


@pytest.fixture
def api(home, keychain, drive, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(deps, "_prepared", set())
    monkeypatch.setattr(auth, "_run_browser_flow", FakeCredentials)
    monkeypatch.setattr(auth, "DriveClient", lambda credentials: drive)
    monkeypatch.setattr(auth.Credentials, "from_authorized_user_info", lambda info: FakeCredentials(info["scopes"][0]))
    monkeypatch.setattr(tasks, "DriveClient", lambda credentials, rate: drive)
    monkeypatch.setattr(tasks, "DriveChanger", lambda credentials, rate, changes: drive)
    auth.sign_in("me")
    tasks.run_sync("me", "full")
    with connected("me") as client:
        client.folder = tmp_path / "safe"
        yield client


def ready(client):
    client.folder.mkdir()
    config.save_setting("backup_folder", str(client.folder))
    secret_store.set_backup_code(backup.new_code())
    auth.sign_in("me", changes=True)


def finish(client, started):
    assert started.status_code == 202, started.text
    task = client.app.state.tasks.get(started.json()["task_id"])
    for _ in range(500):
        if task.status != "running":
            return task
        time.sleep(0.01)
    raise AssertionError("still running")


def test_changes_need_a_wider_sign_in_and_a_backup_first(api, drive):
    shown = api.post("/api/jobs/plan", json={"action": "remove", "link": True, "file_ids": ["trip"]}).json()
    path, confirm = f"/api/jobs/{shown['id']}/execute", {"total": shown["total"]}
    assert "Allow changes" in api.post(path, json=confirm).json()["detail"]
    auth.sign_in("me", changes=True)
    assert "backups" in api.post(path, json=confirm).json()["detail"]
    profile = api.get("/api/profiles").json()[0]
    assert (profile["can_change"], profile["backup"]["ready"]) == (True, False)
    assert drive.changed == []


def test_confirming_backs_up_changes_and_records(api, drive):
    ready(api)
    shown = api.post("/api/jobs/plan", json={"action": "remove", "link": True, "file_ids": ["trip"]}).json()
    assert api.post(f"/api/jobs/{shown['id']}/execute", json={"total": 1}).status_code == 409
    assert api.get("/api/jobs").json() == [] and drive.changed == []
    task = finish(api, api.post(f"/api/jobs/{shown['id']}/execute", json={"total": shown["total"]}))
    assert (task.status, task.result, task.count) == ("completed", {"status": "completed"}, 6)
    assert len(list(api.folder.iterdir())) == 1
    assert list((config.profile_dir("me") / "snapshots").glob(f"*pre_{shown['id']}.db"))
    history = api.get("/api/jobs").json()
    assert [(job["type"], job["status"], job["succeeded"]) for job in history] == [("revoke_anyone", "completed", 6)]
    assert api.post(f"/api/jobs/{shown['id']}/execute", json={"total": shown["total"]}).status_code == 409
    log = api.get("/api/audit-log").json()
    assert log["total"] == 6 and log["items"][-1]["file_id"] == "trip"


def test_nothing_changes_when_the_backup_fails(api, drive):
    ready(api)
    api.folder.rmdir()
    shown = api.post("/api/jobs/plan", json={"action": "remove", "link": True, "file_ids": ["trip"]}).json()
    task = finish(api, api.post(f"/api/jobs/{shown['id']}/execute", json={"total": shown["total"]}))
    assert task.status == "failed" and "isn't available" in task.message
    assert drive.changed == [] and api.get(f"/api/jobs/{shown['id']}").json()["status"] == "dry_run"


@pytest.mark.parametrize("online", [True, False])
def test_stopping_a_move_that_was_cut_off_asks_drive_how_it_ended(api, drive, online):
    ready(api)

    def crash(*change):
        drive.after = None
        raise DriveError("Drive could not be reached (TimeoutError).")
    shown = api.post("/api/jobs/plan", json={"action": "move", "file_ids": ["letter"], "to_new": "Mine"}).json()
    drive.after = crash
    finish(api, api.post(f"/api/jobs/{shown['id']}/execute", json={"total": 1}))
    if not online:
        drive.errors["move_details", "letter"] = [DriveError("offline")]
    assert api.post(f"/api/jobs/{shown['id']}/cancel").status_code == 204
    log = [row["status"] for row in api.get("/api/audit-log", params={"job_id": shown["id"]}).json()["items"]]
    assert log == (["succeeded", "unconfirmed"] if online else ["unconfirmed"])
    tasks.run_sync("me", "incremental")  # A sync asks again.
    assert [row["status"] for row in api.get("/api/audit-log", params={"job_id": shown["id"]}).json()["items"]] == ["succeeded", "unconfirmed"]
    back = api.post("/api/jobs/plan", json={"action": "move_back", "undo_job": shown["id"]}).json()
    assert back["total"] == 1 and finish(api, api.post(f"/api/jobs/{back['id']}/execute", json={"total": 1})).status == "completed"
    assert drive.items["letter"]["parent"] == "root"


def test_pause_resume_and_cancel(api, drive):
    ready(api)
    runner = api.app.state.tasks
    shown = api.post("/api/jobs/plan", json={"action": "remove", "link": True, "file_ids": ["trip"]}).json()
    drive.after = lambda *change: runner.stop_job("me", shown["id"], "paused")
    task = finish(api, api.post(f"/api/jobs/{shown['id']}/execute", json={"total": shown["total"]}))
    assert task.result == {"status": "paused"} and len(drive.changed) == 1
    assert api.get("/api/profiles").json()[0]["paused_job"] == shown["id"]
    assert api.post(f"/api/jobs/{shown['id']}/pause").status_code == 409
    finish(api, api.post(f"/api/jobs/{shown['id']}/resume"))
    assert len(drive.changed) == 2
    assert api.post(f"/api/jobs/{shown['id']}/cancel").status_code == 204
    assert api.get("/api/jobs").json()[0]["status"] == "cancelled"
    assert api.post(f"/api/jobs/{shown['id']}/resume").status_code == 409


def test_the_page_can_only_lower_access(api):
    for body in ({"action": "change_role", "new_role": "writer", "emails": ["kim@friend.example"]},
                 {"action": "remove", "link": True}, {"action": "remove"}):
        assert api.post("/api/jobs/plan", json=body).status_code in (409, 422)


def test_the_history_exports_safely(api, drive):
    ready(api)
    drive.add("sum", ANYONE, name="=HYPERLINK(1)")
    tasks.run_sync("me", "full")
    shown = api.post("/api/jobs/plan", json={"action": "remove", "link": True, "file_ids": ["sum"]}).json()
    finish(api, api.post(f"/api/jobs/{shown['id']}/execute", json={"total": 1}))
    export = api.get("/api/audit-log", params={"format": "csv"})
    assert "attachment" in export.headers["content-disposition"] and "'=HYPERLINK(1)" in export.text


def test_renewing_a_sign_in_keeps_what_was_allowed(api):
    auth.sign_in("me", changes=True)
    auth.sign_in("me")
    assert auth.allows_changes("me")
    auth.sign_in("me", changes=False)
    assert not auth.allows_changes("me")


def test_old_accounts_follow_what_is_copied_and_removed(api, drive):
    ready(api)
    group = api.post("/api/groups", json={"name": "Old"}).json()["id"]
    api.put(f"/api/groups/{group}/members", json={"match_type": "email", "value": LEE})
    assert api.post("/api/old-accounts", json={"group": "Old", "emails": ["sam@partner.example"]}).json() == {"added": 2}
    assert api.post("/api/old-accounts", json={"emails": [ME]}).status_code == 409
    assert api.post("/api/old-accounts", json={}).status_code == 422

    def row(email):
        return next(row for row in api.get("/api/old-accounts").json() if row["email"] == email)
    assert (row(LEE)["owned"], row(LEE)["copied"]) == (2, 0)
    sam = row("sam@partner.example")
    assert sam["can_open"] > sam["stuck"] == 3

    def do(**body):
        shown = api.post("/api/jobs/plan", json=body).json()
        assert finish(api, api.post(f"/api/jobs/{shown['id']}/execute", json={"total": shown["total"]})).status == "completed"
        return api.get(f"/api/jobs/{shown['id']}").json()
    done = do(action="copy", group="Old")
    assert all(place["copy_id"] for place in done["places"]) and row(LEE)["copied"] == 2
    do(action="remove", emails=["sam@partner.example"])
    assert row("sam@partner.example")["can_open"] == 3  # Lee's, whose sharing is left alone.

    params = {"email": LEE}
    assert api.patch("/api/old-accounts", params=params, json={"closed": True}).status_code == 204
    assert row(LEE)["closed_at"]
    api.patch("/api/old-accounts", params=params, json={"note": "Ask", "closed": False})
    assert (row(LEE)["closed_at"], row(LEE)["note"]) == (None, "Ask")
    assert api.delete("/api/old-accounts", params=params).status_code == 204
    assert api.delete("/api/old-accounts", params=params).status_code == 404


def test_public_folders_and_marks(api, drive):
    def folders(**params):
        return {row["id"]: (row["starts_here"], row["own_links"], row["public_files"], row["editable"])
                for row in api.get("/api/public-folders", params=params).json()["items"]}
    # Photos is only public because of the trip folder, so it's fixed there and isn't listed.
    everything = {"trip": (True, 1, 4, 1), "shared": (True, 0, 1, 0)}
    assert folders() == everything
    assert set(folders(owned_only=True)) == {"trip"}

    def mark(kept, *ids):
        return api.post("/api/public-on-purpose", json={"ids": ids, "kept": kept}).status_code

    def links(**params):
        return {row["source_id"] for row in api.get("/api/links", params=params).json()["items"]}
    before = links()
    assert mark(True, "gone") == 404 and mark(True, "ticket") == 204
    assert folders()["trip"] == (True, 0, 3, 0)
    assert links(kept=True) == {"ticket"} and links(kept=False) == before - {"ticket"}
    assert mark(True, "trip") == 204 and "trip" not in folders()
    assert [api.get(f"/api/files/{file_id}").json()["kept"] for file_id in ("trip", "beach", "letter")] == ["self", "above", None]
    assert api.get("/api/files", params={"search": "is:on-purpose"}).json()["total"] == 6
    assert mark(False, "trip", "ticket") == 204 and folders() == everything


def full_sync(api):
    started = api.post("/api/sync/full").json()["sync_id"]
    for _ in range(200):
        task = api.app.state.tasks.get(started)
        if task.status != "running":
            return task
        time.sleep(0.02)
    raise AssertionError("The sync never finished.")


def test_people_stay_findable_after_they_are_removed(api, drive):
    ready(api)
    kim = KIM["emailAddress"]
    drive.direct["letter"][KIM["id"]]["displayName"] = "Kim Poe"
    drive.add("note", user("kim@work.example"))
    next(iter(drive.direct["note"].values()))["displayName"] = "kim"
    assert full_sync(api).status == "completed"
    assert api.post("/api/people/links", json={"email": "kim@work.example", "other": kim}).status_code == 204

    def listed(path="/api/people", search="kim"):
        return api.get(path, params={"search": search}).json()["items"]
    assert [(row["value"], row["name"]) for row in listed()] == [("kim@work.example", "Kim Poe")]  # Not the bare "kim".
    assert listed("/api/people/past") == []

    shown = api.post("/api/jobs/plan", json={"action": "remove", "emails": [kim, "kim@work.example"], "owned_only": True}).json()
    assert shown["owned_only"] and shown["total"] == 2
    assert finish(api, api.post(f"/api/jobs/{shown['id']}/execute", json={"total": 2})).status == "completed"
    assert full_sync(api).status == "completed"
    assert listed() == []
    past = listed("/api/people/past", "poe")
    assert [(row["name"], row["removed"], row["still"], row["addresses"]) for row in past] == [("Kim Poe", 2, 0, ["kim@work.example", kim])]
    access = api.get("/api/people/past-access", params={"email": kim}).json()
    assert access["total"] == 2 and {(row["file_id"], row["email"], row["role"], row["has_again"]) for row in access["items"]} == {
        ("letter", kim, "reader", False), ("note", "kim@work.example", "reader", False)}

    name = {"email": kim, "name": " Kimberley  Poe "}
    assert api.put("/api/people/name", json=name).status_code == 204
    assert listed("/api/people/past")[0]["name"] == "Kimberley Poe"
    api.put("/api/people/name", json={**name, "name": ""})
    assert listed("/api/people/past")[0]["name"] == "Kim Poe"


def test_one_address_can_be_out_of_use(api, drive):
    ready(api)
    assert api.post("/api/people/links", json={"email": "sam@partner.example", "other": KIM["emailAddress"]}).status_code == 204
    before = api.get("/api/files", params={"search": "is:old-account"}).json()["total"]
    assert api.post("/api/old-accounts", json={"emails": ["sam@partner.example"], "exact": True}).json() == {"added": 1}
    person = api.get("/api/people", params={"search": "sam@"}).json()["items"][0]
    assert len(person["addresses"]) == 2 and person["old_addresses"] == ["sam@partner.example"]
    letter = api.get("/api/files/letter").json()["permissions"]
    assert {p["email"]: p["old"] for p in letter if p["role"] != "owner"} == {KIM["emailAddress"]: False, "sam@partner.example": True}
    assert before == 0 < api.get("/api/files", params={"search": "is:old-account"}).json()["total"]
    assert any(row["old"] for row in api.get("/api/shares", params={"email": "sam@partner.example"}).json()["items"])
    assert api.get("/api/old-accounts").json()[0]["personal"] is False
    at = api.get("/api/old-accounts/at/other.example").json()
    assert [(row["email"], row["listed"]) for row in at] == [(LEE, False)]
    assert api.get("/api/old-accounts/at/partner.example").json()[0]["listed"]


def test_a_copy_shows_its_original_and_notices_can_be_cleared(api, drive):
    drive.add("report", MYSELF, parent=None, owner=LEE, name="Yearly report", modifiedTime="2020-01-01T00:00:00.000Z")
    ready(api)
    tasks.run_sync("me", "full")
    shown = api.post("/api/jobs/plan", json={"action": "copy", "file_ids": ["report"]}).json()
    finish(api, api.post(f"/api/jobs/{shown['id']}/execute", json={"total": shown["total"]}))

    def original():
        copy, = api.get("/api/own-copies").json()["items"]
        return api.get(f"/api/files/{copy['copy_id']}").json()["original"], copy["changed"]

    first, changed = original()
    assert (first["id"], first["name"], first["owner"], first["state"], changed) == ("report", "Yearly report", LEE, "same", False)
    assert api.get("/api/files/report").json()["original"] is None
    drive.add(api.get("/api/own-copies").json()["items"][0]["copy_id"], name="Yearly report")  # The next sync finds the copy.
    drive.items["report"]["extra"]["modifiedTime"] = "2099-01-01T00:00:00.000Z"
    assert tasks.run_sync("me", "full").notices == 1
    assert original()[0]["state"] == "changed" and original()[1]
    del drive.items["report"]
    tasks.run_sync("me", "full")
    assert original()[0]["state"] == "gone"
    listed = api.get("/api/notices").json()
    assert {(n["kind"], n["there"], bool(n["copy_id"])) for n in listed["items"]} == {("lost", False, True), ("original", False, True)}
    assert api.delete("/api/notices?up_to=2000-01-01").status_code == 204 and api.get("/api/notices").json()["total"] == 2
    assert api.delete(f"/api/notices?up_to={listed['items'][0]['found_at'].replace('+', '%2B')}").status_code == 204
    assert api.get("/api/notices").json()["total"] == 0


def test_copying_everything_a_person_or_domain_can_open(synced, drive):
    pat = {"id": "p-pat", "type": "user", "role": "reader", "emailAddress": "pat@school.example"}
    drive.add("album", pat, parent=None, owner="docs@school.example", folder=True, name="Album")
    for name in ("one", "two"):
        drive.add(name, parent="album", owner="docs@school.example", name=name)
    drive.add("pats", parent=None, owner="pat@school.example", name="Pat's own")
    drive.add("mine", pat, name="Mine")
    drive.add("unrelated", parent=None, owner="docs@club.example", name="Unrelated")
    full(synced, client=drive)
    for choice, expected in (({"emails": ["PAT@school.example"]}, {"one", "two", "pats"}), ({"domain": "school.example"}, {"one", "two", "pats"})):
        assert set(items(synced, remediation.plan(synced, copy(reach=True, **choice)))) == expected
    assert set(items(synced, remediation.plan(synced, copy(emails=["pat@school.example"])))) == {"pats"}
    for wrong in (copy(domain="school.example"), copy(reach=True), copy(reach=True, file_ids=["one"]),
                  copy(reach=True, emails=["a@b.example"], domain="b.example"),
                  Request("remove", emails=["pat@school.example"], reach=True)):
        with pytest.raises(JobError, match="Choose"):
            remediation.plan(synced, wrong)


def test_many_ticked_items_can_be_planned_together(api, drive):
    for number in range(1200):
        drive.add(f"n{number}", MYSELF, parent=None, owner=LEE, name=f"File {number}")
    ready(api)
    tasks.run_sync("me", "full")
    shown = api.post("/api/jobs/plan", json={"action": "copy", "file_ids": [f"n{number}" for number in range(1200)]})
    assert shown.status_code == 201 and shown.json()["total"] == 1200
    assert api.post("/api/jobs/plan", json={"action": "copy", "file_ids": ["x"] * 5001}).status_code == 422


def test_copying_leaves_out_what_the_persons_other_addresses_own(synced, drive):
    old, new = "pat@school.example", "pat@home.example"
    drive.add("album", user(old), parent=None, owner="docs@school.example", folder=True, name="Album")
    drive.add("schools", parent="album", owner="docs@school.example", name="School's")
    drive.add("still-hers", parent="album", owner=new, name="Still Pat's")
    drive.add("olds", parent=None, owner=old, name="Old one")
    full(synced, client=drive)
    synced.executemany("INSERT INTO linked_addresses (email, main) VALUES (?, ?)", [(old, new), (new, new)])

    def chosen(**choice):
        return set(items(synced, remediation.plan(synced, copy(**choice))))
    assert chosen(reach=True, emails=[old]) == chosen(reach=True, domain="school.example") == {"schools", "olds"}
    assert chosen(reach=True, emails=[old, new], skip_owners=[new]) == {"schools", "olds"}
    assert chosen(reach=True, emails=[old, new]) == {"schools", "olds", "still-hers"}  # Picked, so it's included.
    assert chosen(file_ids=["album"], skip_owners=[new]) == {"schools"}
    assert chosen(file_ids=["album", "still-hers"], skip_owners=[new]) == {"schools", "still-hers"}
    with pytest.raises(JobError, match="Choose"):
        remediation.plan(synced, Request("remove", emails=[old], skip_owners=[new]))


ALIAS = {**user("me@other-name.example", "writer"), "id": "p-me-too"}  # Another address of the same Google account.


def test_every_address_of_this_account_is_recognised_and_kept(synced, drive):
    before = remediation.plan(synced, Request("remove", emails=[SAM["emailAddress"]]))
    drive.add("theirs", ALIAS, SAM, parent=None, owner=LEE, name="Theirs")
    drive.add("their-folder", ALIAS, SAM, parent=None, owner=LEE, folder=True, name="Folder")
    drive.add("deep", parent="their-folder", owner=LEE, name="Deep")
    full(synced, client=drive)
    assert before
    assert synced.execute("SELECT label, level FROM trusted_identities WHERE value = 'me@other-name.example'").fetchone()[:] == ("self", "trusted")
    alias = ALIAS["emailAddress"]
    everything = [Request("remove", emails=[alias]), Request("remove", domain="other-name.example"),
                  Request("change_role", new_role="reader", emails=[alias]), Request("remove", emails=[alias], file_ids=["theirs", "their-folder", "deep"]),
                  Request("remove", permission_id="p-me-too", file_ids=["theirs"])]
    for request in everything:
        found = items(synced, remediation.plan(synced, request))
        assert found and {row["skip_reason"] for row in found.values()} == {"own_address"}, request
    job_id = remediation.plan(synced, Request("remove", emails=[SAM["emailAddress"]], file_ids=["theirs", "their-folder"], others_reason="direct"))
    run(synced, drive, job_id)
    assert not has(drive, "theirs", SAM) and has(drive, "theirs", ALIAS) and has(drive, "deep", ALIAS)


def test_the_account_is_checked_again_in_drive_before_each_change(synced, drive):
    drive.add("theirs", ALIAS, SAM, parent=None, owner=LEE, name="Theirs")
    full(synced, client=drive)
    # As an older version left it: the alias looks like anyone else's address.
    synced.execute("DELETE FROM trusted_identities WHERE value = ?", (ALIAS["emailAddress"],))
    synced.execute("UPDATE sync_state SET my_permission_id = 'p-unknown'")
    job_id = remediation.plan(synced, Request("remove", emails=[ALIAS["emailAddress"]]))
    assert items(synced, job_id)["theirs"]["action"] == "skip"  # Nobody on the file is known to be the owner.
    synced.execute("UPDATE job_items SET status = 'pending', action = 'delete_permission', skip_reason = NULL WHERE job_id = ?", (job_id,))
    run(synced, drive, job_id)
    assert drive.changed == [] and statuses(synced, job_id) == {"theirs": "skipped"}


def test_nobody_is_removed_when_any_of_them_could_be_the_owner(synced, drive):
    unknown = {**user("someone@unknown.example", "writer")}
    drive.add("unclear", unknown, SAM, parent=None, owner=LEE, name="Unclear")
    drive.add("by-link", LINK_EDIT, SAM, parent=None, owner=LEE, name="By link")
    full(synced, client=drive)
    found = items(synced, remediation.plan(synced, Request("remove", emails=[SAM["emailAddress"]])))
    assert (found["unclear"]["skip_reason"], found["by-link"]["skip_reason"]) == ("own_unclear", "others")


def test_an_upgrade_learns_the_account_without_asking_google(api, drive):
    from app import db, own
    drive.direct["letter"]["p-me"] = {**user("me@other-name.example"), "id": "p-me"}
    drive.add("theirs", {**ALIAS, "id": "p-me"}, parent=None, owner=LEE, name="Theirs")
    tasks.run_sync("me", "full")
    conn = db.connect(config.db_path("me"))
    conn.execute("DELETE FROM trusted_identities WHERE value = 'me@other-name.example'")
    conn.execute("UPDATE sync_state SET my_permission_id = NULL")
    deps._prepared.clear()
    mine = api.get("/api/people/mine").json()
    assert mine == [{"email": "me@example.com", "fixed": True}, {"email": "me@other-name.example", "fixed": True}]
    assert own.load(conn).permission_id == "p-me"
    assert api.delete("/api/people/mine", params={"email": "me@other-name.example"}).status_code == 409
    conn.close()


def test_naming_an_address_of_another_account_as_your_own(api, drive):
    work, sam = "me@work.example", SAM["emailAddress"]
    drive.add("notes", user(work), name="Notes")
    drive.add("only-other", user(work), LINK_EDIT, parent=None, owner=LEE, name="Only other")
    tasks.run_sync("me", "full")
    assert api.post("/api/people/links", json={"email": sam, "other": work}).status_code == 204
    assert api.post("/api/people/mine", json={"email": work}).status_code == 204
    people = {row["value"]: row["addresses"] for row in api.get("/api/people").json()["items"]}
    assert work not in people and people[sam] == [sam]  # Not part of someone else any more.
    planned = api.post("/api/jobs/plan", json={"action": "remove", "emails": [work]}).json()
    assert planned["total"] == 0 and {entry["reason"] for entry in planned["skipped"]} == {"own_address"}
    assert {p["email"]: p["mine"] for p in api.get("/api/files/notes").json()["permissions"]} == {ME: True, work: True}
    # It isn't this account's way in, so the link that is stays on.
    planned = api.post("/api/jobs/plan", json={"action": "remove", "link": True, "file_ids": ["only-other"]}).json()
    assert planned["skipped"][0]["reason"] == "own_access"
    assert api.delete("/api/people/mine", params={"email": work}).status_code == 204
    assert api.post("/api/old-accounts", json={"emails": [work], "exact": True}).status_code == 201
    assert api.post("/api/people/mine", json={"email": work}).status_code == 409


def add_me(*file_ids):
    return Request("add_me", file_ids=list(file_ids))


def test_adding_yourself_is_the_only_access_this_tool_gives(synced, drive):
    other = {**user("me.too@else.example", "writer"), "id": "p-other-account"}  # Also the owner's, but another account.
    drive.add("by-link", LINK_EDIT, SAM, other, parent=None, owner=LEE)
    drive.add("folder", LINK_EDIT, parent=None, owner=LEE, folder=True)
    drive.add("view-only", ANYONE, SAM, parent=None, owner=LEE)  # Google says it can be shared, but nothing shows how.
    full(synced, client=drive)
    synced.execute("INSERT INTO trusted_identities (match_type, value, label, level, created_at) VALUES ('email', 'me.too@else.example', 'self', 'trusted', '')")
    job_id = remediation.plan(synced, add_me("by-link", "folder", "view-only", "open-theirs", "letter", "shared"))
    found = items(synced, job_id)
    assert {file_id: found[file_id]["skip_reason"] for file_id in found} == {
        "by-link": None, "folder": None, "view-only": "own_unclear", "open-theirs": "already_named", "letter": "yours", "shared": "not_allowed"}
    assert run(synced, drive, job_id) == "completed"
    assert sorted(drive.changed) == [("add_me", "by-link"), ("add_me", "folder")]
    assert synced.execute("SELECT needs_full_sync FROM sync_state").fetchone()[0]  # What's inside the folder follows.
    log = synced.execute("SELECT action, target_email, old_role, new_role, status FROM audit_log WHERE file_id = 'by-link'").fetchone()
    assert tuple(log) == ("add_me", ME, "writer", "writer", "succeeded")
    # The link can now be turned off without losing the way in.
    run(synced, drive, remediation.plan(synced, for_reason("personal", "by-link")))
    assert set(drive.direct["by-link"]) == {SAM["id"], "p-other-account", "p-me-too"}

    for wrong in (Request("add_me"), Request("add_me", emails=["x@y.example"], file_ids=["by-link"]), Request("add_me", new_role="reader", file_ids=["by-link"])):
        with pytest.raises(JobError):
            remediation.plan(synced, wrong)


def test_adding_yourself_checks_drive_first(synced, drive):
    for name in ("named", "locked", "crash", "refused"):
        drive.add(name, LINK_EDIT, parent=None, owner=LEE)
    full(synced, client=drive)
    job_id = remediation.plan(synced, add_me("named", "locked", "crash", "refused"))
    drive.direct["named"]["p-me-too"] = MYSELF
    drive.direct["crash"]["p-me-too"] = MYSELF
    drive.items["locked"]["extra"] = LOCKED
    drive.errors["add_me", "refused"] = DriveError("no", 403, {"cannotShare"})
    synced.execute("UPDATE job_items SET status = 'started' WHERE file_id = 'crash'")
    run(synced, drive, job_id)
    assert drive.changed == []
    assert statuses(synced, job_id) == {"named": "skipped", "locked": "skipped", "crash": "succeeded", "refused": "failed"}


# Who else is on it

def test_a_preview_shows_the_owner_and_who_keeps_access(synced, drive):
    def shown(request):
        return {place["file_id"]: place for place in remediation.describe(synced, remediation.get_job(synced, remediation.plan(synced, request)))["places"]}

    def on(place, part="people"):
        return [(one["email"] or one["type"], one["role"]) for one in place[part]]

    drive.direct["beach"][KIM["id"]] = dict(KIM)
    full(synced, client=drive)
    trip = shown(link_off("trip"))["trip"]
    assert trip["owned_by_me"] and trip["people_known"] and on(trip) == [("sam@partner.example", "writer")]
    assert on(trip, "people_inside") == [("kim@friend.example", "reader")] and trip["people_inside"][0]["items"] == 1
    assert trip["owners_inside"] == [{"owner": LEE, "mine": False, "count": 1}]
    letter = shown(Request("remove", emails=["sam@partner.example"], file_ids=["letter", "trip"]))
    assert on(letter["letter"]) == [("kim@friend.example", "reader")]
    assert on(letter["trip"]) == [("anyone", "reader")]  # The link stays, and that matters.
    theirs = shown(Request("remove", link=True, file_ids=["open-theirs"], others_reason="personal"))["open-theirs"]
    assert theirs["owner"] == LEE and [(one["me"], one["role"]) for one in theirs["people"]] == [(True, "writer"), (False, "writer")]


def test_a_hidden_list_is_not_shown_as_nobody(synced):
    job_id = remediation.plan(synced, Request("remove", emails=["kim@friend.example"], file_ids=["letter"]))
    synced.execute("UPDATE files SET permissions_known = 0 WHERE id = 'letter'")
    assert not remediation.describe(synced, remediation.get_job(synced, job_id))["places"][0]["people_known"]


def test_a_finished_change_does_not_show_todays_sharing_as_its_own(synced, drive):
    job_id = remediation.plan(synced, Request("remove", emails=["kim@friend.example"], file_ids=["letter"]))
    run(synced, drive, job_id)
    place, = remediation.describe(synced, remediation.get_job(synced, job_id))["places"]
    assert "people" not in place


# Access given by a folder that someone else owns

PAT = "pat@agency.example"


@pytest.fixture
def pats(drive, conn):  # noqa: F811
    """My files in Pat's folder, which Pat shared with Sam and Kim."""
    drive.add("pats-folder", SAM, KIM, MYSELF, parent=None, owner=PAT, folder=True, name="Agency papers")
    for name in ("plan-a", "plan-b"):
        drive.add(name, parent="pats-folder")
    drive.add("plan-c", {**KIM, "role": "writer"}, parent="pats-folder")  # Kim can view the folder, and edit this one.
    drive.add("pats-letter", user(PAT, "writer"))
    full(conn, client=drive)
    return conn


def preview(conn, **about):  # noqa: F811
    shown = remediation.describe(conn, remediation.get_job(conn, remediation.plan(conn, remediation.Request("remove", **about))))
    return shown, [place["file_id"] for place in shown["places"]], [(one["file_id"], one["count"], one["owner"]) for one in shown["skipped"] if one["reason"] == "held_above"]


def test_a_folder_owner_is_left_out_of_a_removal_inside_their_folder(pats, drive):
    shown, places, kept = preview(pats, emails=[PAT])
    assert (places, kept) == (["pats-letter"], [("pats-folder", 3, PAT)])
    run(pats, drive, shown["id"])
    done = remediation.describe(pats, remediation.get_job(pats, shown["id"]))
    assert (done["succeeded"], done["failed"], done["problems"]) == (1, 0, [])


def test_less_access_from_a_folder_above_is_said_before(pats):
    shown, places, kept = preview(pats, emails=["kim@friend.example"], owned_only=True)
    place = next(place for place in shown["places"] if place["file_id"] == "plan-c")
    assert place["remains"] == {"name": "Agency papers", "owner": PAT, "role": "reader"} and kept == []
    lowered = remediation.plan(pats, remediation.Request("change_role", new_role="reader", emails=["kim@friend.example"], owned_only=True))
    assert all(place["remains"] is None for place in remediation.describe(pats, remediation.get_job(pats, lowered))["places"])


def test_google_saying_it_comes_from_above_is_enough(pats):
    """When the folder's own list is hidden, only the file shows that the access isn't its own."""
    pats.execute("DELETE FROM permissions WHERE file_id = 'pats-folder'")
    pats.execute("UPDATE permissions SET source_file_id = file_id, inherited = 1 WHERE file_id IN ('plan-a', 'plan-b') AND permission_id = ?", (SAM["id"],))
    _, places, kept = preview(pats, emails=["sam@partner.example"], file_ids=["plan-a", "plan-b", "letter"])
    assert (places, kept) == (["letter"], [("pats-folder", 2, PAT)])


def test_what_only_shows_during_a_run_names_the_folder_and_does_not_wait(pats, drive):
    pats.execute("DELETE FROM permissions WHERE file_id = 'pats-folder'")
    pats.execute("UPDATE permissions SET source_file_id = file_id WHERE file_id = 'plan-a' AND permission_id = ?", (SAM["id"],))
    shown, places, _ = preview(pats, emails=["sam@partner.example"], file_ids=["plan-a"])
    waits = []
    remediation.execute(pats, drive, shown["id"], config.Settings(), lambda: None, sleep=waits.append)
    problem = remediation.describe(pats, remediation.get_job(pats, shown["id"]))["problems"][0]
    assert places == ["plan-a"] and waits == []
    assert "“Agency papers”, owned by pat@agency.example" in problem["message"] and "Update" not in problem["message"]


def test_priority_to_do_does_not_offer_what_a_folder_above_gives(pats):
    from app import todo
    pats.execute("INSERT INTO trusted_identities (match_type, value, label, level, created_at) VALUES ('email', ?, '', 'untrusted', ?)", (PAT, NOW))
    entry = next(entry for entry in todo.find(pats) if entry["key"] == "untrusted")
    assert [(place["id"], place["files"]) for place in entry["places"]] == [(PAT, 1)]


def test_old_accounts_and_plans_count_only_what_can_be_changed(pats):
    from app import plans
    from app.routers.old_accounts import old_accounts
    pats.execute("INSERT INTO old_accounts (email, created_at) VALUES (?, ?)", (PAT, NOW))
    account = old_accounts(pats)[0]
    assert (account["can_open"], account["stuck"]) == (4, 3)
    assert plans._access(pats, "person", PAT, [PAT]) == (1, 3)


def test_the_preview_says_where_other_peoples_things_are(synced, drive):
    """My own file in Lee's folder, my folder with a file of Lee's in it, and a file of Lee's."""
    drive.add("lees-own", ANYONE, MYSELF, parent="photos", owner=LEE)
    drive.add("lees-folder", ANYONE, MYSELF, parent=None, owner=LEE, folder=True)
    for name in ("mine-1", "mine-2", "mine-3"):
        drive.add(name, parent="lees-folder")
    drive.direct["trip"].pop("anyoneWithLink", None)
    full(synced, client=drive)
    request = {"action": "remove", "link": True, "file_ids": ["mine-1", "mine-2", "photos", "open-theirs"]}
    shown = remediation.describe(synced, remediation.get_job(synced, remediation.plan(synced, remediation.Request(**request))))
    assert {one["file_id"]: (one["reach"], one["picked"], one["count"]) for one in shown["skipped"] if one["reason"] == "others"} == {
        "lees-folder": ("above", 2, 4), "lees-own": ("inside", 0, 1), "open-theirs": ("chosen", 1, 1)}
    shown = remediation.describe(synced, remediation.get_job(synced, remediation.plan(synced, remediation.Request(**request, others_reason="personal"))))
    assert {place["file_id"]: place["reach"] for place in shown["places"]} == {"lees-folder": "above", "lees-own": "inside", "open-theirs": "chosen"}


def test_a_job_still_opens_after_the_folder_above_is_gone(pats, drive):
    shown, _, _ = preview(pats, emails=["kim@friend.example"], owned_only=True)
    assert any(place["remains"] for place in shown["places"])
    run(pats, drive, shown["id"])
    del drive.items["pats-folder"]
    for name in ("plan-a", "plan-b", "plan-c"):
        drive.items[name]["parent"] = "root"
    full(pats, client=drive)
    later = remediation.describe(pats, remediation.get_job(pats, shown["id"]))
    assert "plan-c" in {place["file_id"] for place in later["places"]} and not any(place["remains"] for place in later["places"])


# Warnings on rows, and what the owner is probably finished with

def untrust(conn, value, match_type="email"):  # noqa: F811
    conn.execute("INSERT INTO trusted_identities (match_type, value, label, level, created_at) VALUES (?, ?, '', 'untrusted', ?)", (match_type, value, NOW))


def test_flags_say_what_is_wrong_on_an_item_and_inside_it(synced):
    from app import marks
    before = marks.describe(synced, ["trip", "photos", "letter", "ticket", "shared"])
    assert "letter" not in before  # Kim and Sam simply haven't been marked, which is no warning by itself.
    assert (before["trip"]["level"], before["trip"]["here"]["link"], before["trip"]["inside"]["link_edits"]) == ("high", "view", 1)
    assert (before["photos"]["level"], before["photos"]["here"]["unmarked"], before["photos"]["inside"]["links"]) == ("mid", 1, 1)
    untrust(synced, "sam@partner.example")
    untrust(synced, "other.example", "domain")
    after = marks.describe(synced, ["trip", "photos", "letter", "shared"])
    assert after["letter"]["level"] == "high" and after["letter"]["here"]["people"] == [{"who": "sam@partner.example", "name": None, "edits": True}]
    assert (after["trip"]["inside"]["owned"], after["trip"]["inside"]["owners"][0]["who"]) == (1, LEE)
    assert after["shared"]["here"]["owner"]["who"] == LEE and after["photos"]["here"]["unmarked"] == 0


def test_a_link_kept_on_purpose_is_not_flagged(synced):
    from app import marks
    synced.execute("INSERT INTO kept_public VALUES ('trip', ?)", (NOW,))
    assert marks.describe(synced, ["trip", "photos", "beach"]) == {}


def test_what_is_finished_with_shows_what_is_mine_inside(synced, drive):
    from app import marks, todo
    synced.executemany("INSERT INTO finished VALUES (?, ?)", [(each, NOW) for each in ("trip", "photos", "shared", "left-long-ago")])
    found = marks.finished(synced, None, todo.FAMILY)
    rows = {row["id"]: row for row in found["items"]}
    assert found["gone"] == ["left-long-ago"]
    assert (rows["trip"]["mine"], rows["trip"]["others"], rows["trip"]["to_copy"]) == (4, 1, 1)
    assert (rows["shared"]["mine"], rows["shared"]["owned_by_me"], rows["shared"]["others"]) == (1, False, 0)
    assert rows["photos"]["in_marked"] == "trip" and rows["trip"]["in_marked"] is None
    assert [marks.describe(synced, [each])[each]["finished"] for each in ("trip", "beach")] == ["self", "above"]
    assert {row["id"] for row in marks.finished(synced, {"beach"}, todo.FAMILY)["items"]} == {"trip", "photos"}


# Access from a folder that isn't shown at all

@pytest.fixture
def loose(drive, conn):  # noqa: F811
    """A file of mine in a folder Google doesn't show me. The list of files doesn't say that Sam's access comes from there."""
    drive.add("unseen", {**SAM, "role": "writer"}, parent=None, owner=PAT, folder=True)
    drive.add("report", parent="unseen")
    full(conn, client=drive)
    conn.execute("DELETE FROM file_parents WHERE file_id = 'report'")
    conn.execute("DELETE FROM files WHERE id = 'unseen'")
    sync.rebuild_sources(conn)
    return conn


@pytest.mark.parametrize("request_", [Request("change_role", new_role="reader", emails=[SAM["emailAddress"]], file_ids=["report"]),
                                      Request("remove", emails=[SAM["emailAddress"]], file_ids=["report"])])
def test_access_from_an_unseen_folder_fails_at_once_and_is_known_afterwards(loose, drive, request_):
    waits = []
    job = remediation.plan(loose, request_)
    remediation.execute(loose, drive, job, config.Settings(), lambda: None, sleep=waits.append)
    assert waits == [] and drive.changed == [] and "can't see" in items(loose, job)["report"]["error_message"]
    again = items(loose, remediation.plan(loose, request_))["report"]
    assert (again["action"], again["skip_reason"]) == ("skip", "held_above")


def test_a_preview_asks_drive_where_access_starts_when_the_sync_cannot_tell(loose, drive):
    request = Request("remove", emails=[SAM["emailAddress"]], file_ids=["report", "letter"])
    places = remediation.unsure_places(loose, remediation.plan(loose, request))
    assert places == [("report", SAM["id"])]  # The letter is in My Drive itself.
    assert remediation.look(loose, drive, places)
    found = items(loose, remediation.plan(loose, request))
    assert (found["report"]["skip_reason"], found["letter"]["action"]) == ("held_above", "delete_permission")


def test_a_preview_still_opens_when_drive_cannot_be_reached(loose, drive):
    drive.errors["read", "report"] = DriveError("Drive could not be reached.")
    assert not remediation.look(loose, drive, [("report", SAM["id"])])


def test_a_link_google_will_not_close_is_said_to_be_open(synced, drive):
    drive.errors["delete", "trip"] = DriveError("Drive returned HTTP 403 (cannotDeletePermission).", 403, {"cannotDeletePermission"})
    job = remediation.plan(synced, link_off("trip"))
    run(synced, drive, job)
    found = items(synced, job)["trip"]
    assert found["status"] == "failed" and "still open" in found["error_message"] and "cannotDeletePermission" in found["error_message"]
    assert synced.execute("SELECT role FROM permissions WHERE file_id = 'trip' AND type = 'anyone'").fetchone()[0] == "reader"  # The lists still say it's open.
    places = remediation.describe(synced, remediation.get_job(synced, remediation.plan(synced, link_off("trip"))))["places"]
    assert {place["file_id"]: place["refused"] for place in places}["trip"]


def test_the_reason_google_gave_inside_a_folder_is_kept(synced, drive):
    drive.errors["delete", "map"] = DriveError("Drive returned HTTP 403 (someReason).", 403, {"someReason"})
    job = remediation.plan(synced, link_off("trip"))
    run(synced, drive, job)
    assert "someReason" in items(synced, job)["map"]["error_message"]


def test_a_refusal_is_checked_before_it_is_reported(synced, drive):
    real = drive.delete_permission

    def refuse(file_id, permission_id):
        real(file_id, permission_id)
        raise DriveError("Drive returned HTTP 403 (cannotDeletePermission).", 403, {"cannotDeletePermission"})
    drive.delete_permission = refuse
    job = remediation.plan(synced, Request("remove", emails=[KIM["emailAddress"]], file_ids=["letter"]))
    run(synced, drive, job)
    found = items(synced, job)["letter"]
    assert found["status"] == "succeeded" and "second look" in found["error_message"]


def previewed(conn, drive, request):  # noqa: F811
    """What the page does: plan, ask Drive about doubtful places, and plan again if something was different."""
    job = remediation.plan(conn, request)
    places = remediation.unsure_places(conn, job)
    return items(conn, remediation.plan(conn, request) if remediation.look(conn, drive, places) else job)


@pytest.mark.parametrize("new_role", [None, "reader"])
def test_access_that_lagged_behind_its_folder_is_offered_again(conn, drive, new_role):  # noqa: F811
    drive.add("box", SAM, folder=True)
    drive.add("note", parent="box")
    full(conn, client=drive)
    request = Request("change_role" if new_role else "remove", new_role=new_role, emails=[SAM["emailAddress"]], file_ids=["box"])
    drive.freeze("note", 99)
    job = remediation.plan(conn, request)
    run(conn, drive, job)
    assert statuses(conn, job) == {"box": "succeeded", "note": "failed"}
    assert conn.execute("SELECT inherited FROM permissions WHERE file_id = 'note' AND permission_id = ?", (SAM["id"],)).fetchone()[0] == 0
    drive.lag.clear()
    again = Request(request.action, new_role=new_role, emails=request.emails, file_ids=["note"])
    if new_role:  # The folder still has Sam on it, so Drive is asked. It has caught up, and the list follows it.
        with pytest.raises(JobError, match="nothing to change"):
            previewed(conn, drive, again)
    else:  # Offered, and the run finds it done.
        assert previewed(conn, drive, again)["note"]["action"] == "delete_permission"
        job = conn.execute("SELECT id FROM jobs WHERE status = 'dry_run' ORDER BY rowid DESC LIMIT 1").fetchone()[0]
        run(conn, drive, job)
        assert items(conn, job)["note"]["error_message"] == "Already done before this ran."


def test_a_mark_that_is_out_of_date_is_cleared(loose, drive):
    request = Request("remove", emails=[SAM["emailAddress"]], file_ids=["report"])
    assert previewed(loose, drive, request)["report"]["skip_reason"] == "held_above"
    drive.items["report"]["parent"] = None  # Moved in Drive, and then Sam was added to the file itself.
    drive.direct["report"][SAM["id"]] = dict(SAM)
    assert previewed(loose, drive, request)["report"]["action"] == "delete_permission"


def test_old_marks_beyond_what_a_preview_asks_do_not_hide_anything(loose, drive, monkeypatch):
    loose.execute("UPDATE permissions SET inherited = 1 WHERE file_id = 'report'")
    monkeypatch.setattr(remediation, "LOOK", 0)
    assert previewed(loose, drive, Request("remove", emails=[SAM["emailAddress"]], file_ids=["report"]))["report"]["action"] == "delete_permission"


def test_offline_the_mark_stays(loose, drive):
    loose.execute("UPDATE permissions SET inherited = 1 WHERE file_id = 'report'")
    drive.errors["read", "report"] = DriveError("Drive could not be reached.")
    assert previewed(loose, drive, Request("remove", emails=[SAM["emailAddress"]], file_ids=["report"]))["report"]["skip_reason"] == "held_above"
