"""Phase 2 tests. All data is made up, and Drive and the Keychain are replaced."""

import json
import sqlite3
import time

import pytest
from fastapi.testclient import TestClient

from app import auth, config, db, deps, main, search, sync, tasks
from app.drive_client import ReauthRequired
from test_sync import (ANYONE, ME, NOW, OWNER, FakeCredentials, FakeDrive, change, home, item,  # noqa: F401
                       keychain, user)

SAM = user("sam@partner.example", "writer")
KIM = user("kim@friend.example")
LINK_EDIT = {**ANYONE, "role": "writer"}


def drive_files():
    return [
        item("team", "Team", folder=True, permissions=(OWNER, SAM)),
        item("plans", "Plans", parent="team", folder=True, permissions=(OWNER, SAM)),
        item("budget", "Budget été.xlsx", parent="plans", permissions=(OWNER, SAM, KIM),
             mimeType="application/vnd.google-apps.spreadsheet"),
        item("open", "Open", folder=True, permissions=(OWNER, ANYONE)),
        item("flyer", "Flyer.pdf", parent="open", permissions=(OWNER, ANYONE), mimeType="application/pdf"),
        item("draft", "Draft", parent="open", permissions=(OWNER, LINK_EDIT)),
        item("diary", "Diary"),
        item("theirs", "Theirs", parent=None, ownedByMe=False, shared=True, permissions=None,
             owners=[{"emailAddress": "lee@other.example", "displayName": "Lee"}], capabilities={"canShare": False}),
    ]


@pytest.fixture
def drive(monkeypatch):
    fake = FakeDrive(drive_files())
    fake.permissions = {"theirs": sync.DriveError("no", 403)}
    monkeypatch.setattr(tasks, "DriveClient", lambda credentials, rate: fake)
    monkeypatch.setattr(auth.Credentials, "from_authorized_user_info", lambda info: FakeCredentials())
    return fake


@pytest.fixture
def api(home, keychain, drive, monkeypatch):  # noqa: F811
    monkeypatch.setattr(deps, "_prepared", set())
    monkeypatch.setattr(auth, "_run_browser_flow", FakeCredentials)
    monkeypatch.setattr(auth, "DriveClient", lambda credentials: FakeDrive())
    auth.sign_in("me")
    tasks.run_sync("me", "full")
    client = TestClient(main.create_app(), base_url="http://127.0.0.1:8765", headers={"X-Profile-Slug": "me"})
    with client:
        yield client


def names(response):
    assert response.status_code == 200, response.text
    return [entry["name"] for entry in response.json()["items"]]


def found(api, text, **params):
    return set(names(api.get("/api/files", params={"search": text, **params})))


def finish(api, task_id):
    events = api.get(f"/api/sync/{task_id}/stream").text.strip().split("\n\n")
    return json.loads(events[-1].removeprefix("data: "))


def test_files_with_several_people_from_one_domain(api, drive):
    ana, ben, cat = (user(f"{name}@work.example") for name in ("ana", "ben", "cat"))
    old_work = {**OWNER, "id": "ana", "emailAddress": "ana@work.example"}
    for file in (item("two", "Two", permissions=(OWNER, ana, ben)),
                 item("three", "Three", permissions=(OWNER, ana, ben, cat)),
                 item("one", "One", permissions=(OWNER, ana, SAM)),
                 item("lookalike", "Lookalike", permissions=(OWNER, ana, user("ben@notwork.example"))),
                 item("owned", "Owned", ownedByMe=False, permissions=(old_work, ben),
                      owners=[{"emailAddress": "ana@work.example", "displayName": "Ana"}])):
        drive.files.append(file)
    finish(api, api.post("/api/sync/full").json()["sync_id"])
    assert found(api, "several:work.example") == {"Two", "Three", "Owned"}  # the owner counts too
    assert found(api, "several:@WORK.example is:mine") == {"Two", "Three"}
    assert names(api.get("/api/files", params={"search": "several:work.example", "sort": "people"}))[0] == "Three"
    assert names(api.get("/api/files", params={"sort": "people"}))[0] == "Three"
    assert "Two" not in found(api, "-several:work.example")
    assert found(api, "several:nowhere.example") == set()
    response = api.get("/api/files", params={"search": "several:ana@work.example"})
    assert response.status_code == 422 and "several:work.example" in response.json()["detail"]


def test_closed_accounts_are_found_and_labelled(api, drive):
    old = {**user("old@work.example", "writer"), "deleted": True}
    nameless = {"id": "p-gone", "type": "user", "role": "reader", "deleted": True, "displayName": "Pat Gone"}
    drive.files += [item("kept", "Kept", folder=True, permissions=(OWNER, old)),
                    item("inside", "Inside", parent="kept", permissions=(OWNER, old, user("ana@work.example"))),
                    item("noaddress", "No address", permissions=(OWNER, nameless))]
    finish(api, api.post("/api/sync/full").json()["sync_id"])
    assert found(api, "with:old@work.example") == {"Kept", "Inside"}
    assert found(api, "is:closed") == {"Kept", "Inside", "No address"}
    assert found(api, "with:pat") == {"No address"}
    assert found(api, "several:work.example") == {"Inside"}
    assert "Kept" not in found(api, "is:external")  # it can't open anything now
    kept = api.get("/api/files/kept").json()
    assert kept["risk"] == 0 and [(p["email"], p["closed"]) for p in kept["permissions"]] == [
        (ME, False), ("old@work.example", True)]
    person = api.get("/api/people", params={"search": "old@"}).json()["items"][0]
    assert (person["file_count"], person["closed"], person["is_group"]) == (2, True, False)
    share, = api.get("/api/shares", params={"email": "old@work.example"}).json()["items"]
    assert (share["name"], share["item_count"], share["closed"]) == ("Kept", 2, True)
    assert "old@work.example" not in {
        row["value"] for row in api.get("/api/people", params={"untrusted_only": True}).json()["items"]}


def test_types_and_the_folders_that_hold_them(api, drive):
    drive.files += [item("pic1", "One.jpg", parent="plans", mimeType="image/jpeg", size="1000"),
                    item("pic2", "Two.png", parent="plans", mimeType="image/png", size="500"),
                    item("pic3", "Three.heic", mimeType="image/heif", permissions=(OWNER, ANYONE)),
                    item("zip", "Old.zip", mimeType="application/zip")]
    finish(api, api.post("/api/sync/full").json()["sync_id"])
    rows = {row["kind"]: row for row in api.get("/api/types").json()}
    assert (rows["image"]["file_count"], rows["image"]["size"], rows["image"]["anyone_count"]) == (3, 1500, 1)
    assert "folder" not in rows and sum(row["file_count"] for row in rows.values()) == 9
    for kind, row in rows.items():
        assert api.get("/api/files", params={"search": f"type:{kind}"}).json()["total"] == row["file_count"]
        folders = api.get(f"/api/types/{kind}/folders").json()["items"]
        assert sum(folder["file_count"] for folder in folders) == row["file_count"]
        for folder in folders:
            inside = api.get("/api/files", params={"search": f"type:{kind}", "parent_id": folder["folder_id"]}).json()
            assert inside["total"] == folder["file_count"]
    folders = api.get("/api/types/image/folders").json()
    assert [(f["name"], f["file_count"]) for f in folders["items"]] == [("Plans", 2), ("My Drive", 1)]
    assert "Theirs" not in found(api, "type:other is:mine") and "Old.zip" in found(api, "type:other")
    assert api.get("/api/types/nonsense/folders").status_code == 422


# Only this computer, only this page

@pytest.mark.parametrize("headers,status", [
    ({}, 200),
    ({"Host": "localhost:8765"}, 200),
    ({"Host": "evil.example"}, 403),
    ({"Host": "127.0.0.1.evil.example:8765"}, 403),
    ({"Origin": "http://127.0.0.1:8765"}, 200),
    ({"Origin": "https://evil.example"}, 403),
    ({"Origin": "http://127.0.0.1:9999"}, 403),
    ({"Origin": "null"}, 403),
    ({"Sec-Fetch-Site": "cross-site"}, 403),
    ({"Sec-Fetch-Site": "same-site"}, 403),
])
def test_other_sites_are_refused(api, headers, status):
    assert api.get("/api/dashboard", headers=headers).status_code == status


def test_other_sites_cannot_change_the_lists(api):
    body = {"items": [{"kind": "file", "value": "diary"}]}
    assert api.post("/api/fix-list", json=body, headers={"Origin": "https://evil.example"}).status_code == 403
    assert api.get("/api/fix-list").json() == []


def test_service_is_bound_to_loopback_and_sends_safe_headers(api):
    assert (main.HOST, main.PORT) == ("127.0.0.1", 8765)
    headers = api.get("/api/dashboard").headers
    assert "default-src 'self'" in headers["content-security-policy"]
    assert "frame-src https://drive.google.com https://docs.google.com;" in headers["content-security-policy"]
    assert headers["cache-control"] == "no-store"
    assert "access-control-allow-origin" not in headers


def test_the_service_offers_no_way_to_change_drive(api):
    changing = {(route.path, method) for module in (main.files, main.people, main.profiles)
                for route in module.router.routes for method in route.methods - {"GET", "HEAD"}}
    assert {path for path, _ in changing} == {
        "/api/profiles/auth", "/api/sync/{mode}", "/api/trusted", "/api/trusted/{identity_id}",
        "/api/fix-list", "/api/fix-list/{item_id}"}


# Views

def test_dashboard(api):
    data = api.get("/api/dashboard").json()
    expected = {"total_files": 8, "anyone_count": 3, "anyone_writer_count": 1, "external_writers": 1,
                "external_people": 2, "non_owned_files": 1, "unknown_files": 1, "high_risk_files": 1}
    assert {key: data[key] for key in expected} == expected


def test_folder_tree_rolls_up_everything_below(api):
    assert [(row["id"], row["item_count"]) for row in api.get("/api/folders/tree").json()] == [
        ("root", 3), ("~shared", 1)]
    rows = {row["name"]: row for row in api.get("/api/folders/tree", params={"parent_id": "root"}).json()}
    team, public = rows["Team"], rows["Open"]
    assert (team["descendant_count"], team["external_user_count"], team["anyone_count"], team["has_folders"]) == (
        2, 2, 0, True)
    assert (public["descendant_count"], public["anyone_count"], public["max_risk"], public["has_folders"]) == (
        2, 3, 50, False)


def test_browsing_a_folder(api):
    assert names(api.get("/api/files", params={"parent_id": "root", "sort": "name", "descending": False})) == [
        "Open", "Team", "Diary"]
    assert names(api.get("/api/files", params={"parent_id": "team"})) == ["Plans"]
    assert found(api, "", under="team") == {"Team", "Plans", "Budget été.xlsx"}
    assert names(api.get("/api/files", params={"parent_id": "~shared"})) == ["Theirs"]


@pytest.mark.parametrize("text,expected", [
    ("budget", {"Budget été.xlsx"}),
    ("BUDGET e\u0301te\u0301", {"Budget été.xlsx"}),
    ('"budget été"', {"Budget été.xlsx"}),
    ("budget missing", set()),
    ("100%", set()),
    ("diary\u2019s", set()),
    ("with:sam", {"Team", "Plans", "Budget été.xlsx"}),
    ("with:sam -type:folder", {"Budget été.xlsx"}),
    ("with:friend.example", {"Budget été.xlsx"}),
    ("type:sheet", {"Budget été.xlsx"}),
    ("type:pdf is:public", {"Flyer.pdf"}),
    ("is:public-edit", {"Draft"}),
    ("is:private", {"Diary"}),
    ("is:not-mine", {"Theirs"}),
    ("is:unknown", {"Theirs"}),
    ("owner:lee", {"Theirs"}),
    ("with:lee@other.example", {"Theirs"}),
    ("with:me@", set()),
    ("is:closed", set()),
    ("in:plans", {"Plans", "Budget été.xlsx"}),
    ("is:external type:folder", {"Team", "Plans"}),
])
def test_search(api, text, expected):
    assert found(api, text) == expected


@pytest.mark.parametrize("text", [
    '"with:kim@friend.example"', "\u201cwith:kim@friend.example\u201d", "'with:kim@friend.example'",
    "with: kim@friend.example", 'with:"kim@friend.example"', "\u200bwith:kim@friend.example", "WITH:Kim@Friend.example "])
def test_a_filter_works_however_it_was_typed(api, text):
    assert found(api, text) == {"Budget été.xlsx"}
    assert [row["value"] for row in api.get("/api/people", params={"search": text}).json()["items"]] == [
        "kim@friend.example"]


def test_quoted_names_and_other_filters_still_work(api):
    assert found(api, '"budget été" "with:kim@friend.example" -"type:pdf"') == {"Budget été.xlsx"}
    assert found(api, '"in:plans" type:folder') == {"Plans"}


def test_searching_all_of_my_drive(api):
    assert found(api, "with:kim", under="root") == {"Budget été.xlsx"}
    assert len(found(api, "", under="root")) == 7 and found(api, "", under="~shared") == {"Theirs"}


def test_search_problems_are_explained_and_input_is_never_sql(api):
    response = api.get("/api/files", params={"search": "is:nonsense"})
    assert response.status_code == 422 and "is:nonsense" in response.json()["detail"]
    assert found(api, "'; DROP TABLE files; --") == set()
    assert api.get("/api/files", params={"sort": "id; DROP TABLE files"}).status_code == 422
    assert api.get("/api/dashboard").json()["total_files"] == 8


def test_paging_and_file_filters(api):
    first = api.get("/api/files", params={"sort": "name", "descending": False, "limit": 3}).json()
    rest = api.get("/api/files", params={"sort": "name", "descending": False, "limit": 5, "offset": 3}).json()
    assert first["total"] == 8 and len({f["id"] for f in first["items"] + rest["items"]}) == 8
    assert found(api, "", anyone_only=True, risk_min=50) == {"Draft"}
    assert found(api, "", email="KIM@friend.example") == {"Budget été.xlsx"}
    assert found(api, "", source_id="open", permission_id="anyoneWithLink") == {"Open", "Flyer.pdf"}


def test_file_detail_shows_where_access_comes_from(api):
    data = api.get("/api/files/budget").json()
    source = {p["email"]: (p["source_name"], p["external"]) for p in data["permissions"]}
    assert source == {ME: ("Team", False), "sam@partner.example": ("Team", True),
                      "kim@friend.example": ("Budget été.xlsx", True)}
    assert [crumb["name"] for crumb in data["breadcrumbs"]] == ["My Drive", "Team", "Plans"]
    assert api.get("/api/files/none").status_code == 404


def test_unsafe_links_are_dropped(api, drive):
    drive.files = [item("a", webViewLink="javascript:alert(1)"), item("b", webViewLink="https://drive.example/b")]
    tasks.run_sync("me", "full")
    links = {f["id"]: f["link"] for f in api.get("/api/files").json()["items"]}
    assert links == {"a": None, "b": "https://drive.example/b"}


def test_links_are_grouped_by_where_they_start(api):
    rows = {row["name"]: row for row in api.get("/api/links").json()["items"]}
    # The draft was opened for editing separately, so it is its own row.
    assert {name: (row["role"], row["item_count"]) for name, row in rows.items()} == {
        "Draft": ("writer", 1), "Open": ("reader", 2)}
    assert names(api.get("/api/links", params={"role": "writer"})) == ["Draft"]


def test_people_and_domains(api):
    rows = {row["value"]: row for row in api.get("/api/people").json()["items"]}
    assert set(rows) == {"sam@partner.example", "kim@friend.example"}
    sam = rows["sam@partner.example"]
    assert (sam["file_count"], sam["source_count"], sam["highest_role"], sam["trust"]) == (3, 1, "writer", None)
    assert names(api.get("/api/shares", params={"email": "sam@partner.example"})) == ["Team"]
    domains = api.get("/api/people", params={"group_by": "domain", "search": "partner"}).json()["items"]
    assert [(row["value"], row["people_count"]) for row in domains] == [("partner.example", 1)]


# Local lists

def test_trusting_someone_updates_scores_and_can_be_undone(api):
    before = api.get("/api/files/budget").json()["risk"]
    added = api.post("/api/trusted", json={"match_type": "domain", "value": "Partner.example", "label": "work"})
    assert added.status_code == 201
    assert api.get("/api/files/budget").json()["risk"] == before - 20
    people = {r["value"] for r in api.get("/api/people", params={"untrusted_only": True}).json()["items"]}
    assert people == {"kim@friend.example"}
    again = api.post("/api/trusted", json={"match_type": "domain", "value": "partner.example", "label": "work"})
    assert again.status_code == 409
    assert api.delete(f"/api/trusted/{added.json()['id']}").status_code == 204
    assert api.get("/api/files/budget").json()["risk"] == before


def test_risky_trust_entries_are_refused(api):
    for match_type, value in (("domain", "gmail.com"), ("domain", "sam@x.example"), ("email", "sam")):
        body = {"match_type": match_type, "value": value, "label": "work"}
        assert api.post("/api/trusted", json=body).status_code == 422
    me = api.get("/api/trusted").json()[0]
    assert (me["value"], api.delete(f"/api/trusted/{me['id']}").status_code) == (ME, 409)


def test_fix_list_survives_a_full_sync(api, drive):
    items = [{"kind": "file", "value": "draft"}, {"kind": "file", "value": "diary"},
             {"kind": "email", "value": "Sam@partner.example"}]
    assert api.post("/api/fix-list", json={"items": items, "note": "first"}).json() == {"added": 3}
    assert api.post("/api/fix-list", json={"items": items[:1]}).json() == {"added": 0}
    drive.files = [f for f in drive.files if f["id"] != "diary"]
    tasks.run_sync("me", "full")
    draft, diary, sam = api.get("/api/fix-list").json()
    assert (draft["file"]["name"], draft["note"], diary["file"], sam["file_count"]) == ("Draft", "first", None, 3)
    assert api.get("/api/files/draft").json()["on_fix_list"]
    assert api.patch(f"/api/fix-list/{draft['id']}", json={"note": "soon"}).status_code == 204
    assert api.get("/api/fix-list").json()[0]["note"] == "soon"
    assert api.delete(f"/api/fix-list/{draft['id']}").status_code == 204
    assert api.delete(f"/api/fix-list/{draft['id']}").status_code == 404


# Where shares start

def test_share_sources(conn):
    files = [item("a", folder=True, permissions=(OWNER, ANYONE)),
             item("b", parent="a", folder=True, permissions=(OWNER, ANYONE)),
             item("c", parent="b", permissions=(OWNER, ANYONE)),
             item("d", parent="b", permissions=(OWNER, LINK_EDIT)),
             item("x", parent="y", folder=True, permissions=(OWNER, ANYONE)),
             item("y", parent="x", folder=True, permissions=(OWNER, ANYONE))]
    sync.full_sync(conn, FakeDrive(files), config.Settings())
    sources = dict(conn.execute("SELECT file_id, source_file_id FROM permissions WHERE type = 'anyone'"))
    assert {key: sources[key] for key in "abcd"} == {"a": "a", "b": "a", "c": "a", "d": "d"}
    assert sources["x"] in "xy" and sources["y"] in "xy"
    # When the top folder stops being shared, the next folder down becomes the start.
    sync.incremental_sync(conn, FakeDrive(changes=[change(item("a", folder=True))]), config.Settings())
    assert conn.execute("SELECT source_file_id FROM permissions WHERE file_id = 'c' AND type = 'anyone'"
                        ).fetchone()[0] == "b"


@pytest.fixture
def conn():
    connection = db.connect(config.db_path("test"))
    db.bind_account(connection, ME, NOW)
    yield connection
    connection.close()


def test_phase_1_database_is_upgraded_without_a_new_sync(home, keychain, monkeypatch):  # noqa: F811
    monkeypatch.setattr(deps, "_prepared", set())
    monkeypatch.setattr(db, "MIGRATIONS", [db.SCHEMA_V1])
    old = db.connect(config.db_path("old"))
    db.bind_account(old, ME, NOW)
    for file_id, folder in (("top", 1), ("inside", 0)):
        old.execute("INSERT INTO files (id, name, mime_type, is_folder, synced_at, full_path, depth)"
                    " VALUES (?, ?, 'x', ?, ?, ?, 1)", (file_id, file_id, folder, NOW, f"/{file_id}"))
        old.execute("INSERT INTO permissions (file_id, permission_id, type, role) VALUES (?, 'l', 'anyone', 'reader')",
                    (file_id,))
    old.execute("INSERT INTO file_parents VALUES ('inside', 'top')")
    old.close()
    monkeypatch.undo()
    monkeypatch.setenv("DRIVE_AUDITOR_HOME", str(home))
    monkeypatch.setattr(deps, "_prepared", set())
    config.write_private_json(config.meta_path("old"), {"slug": "old", "email": ME, "label": "Old", "created_at": NOW})
    client = TestClient(main.create_app(), base_url="http://127.0.0.1:8765")
    rows = client.get("/api/links", params={"profile": "old"}).json()["items"]
    assert [(row["name"], row["item_count"]) for row in rows] == [("top", 2)]


# Sync and sign-in from the page

def test_sync_from_the_page(api, drive):
    drive.files.append(item("new"))
    started = api.post("/api/sync/full")
    assert started.status_code == 202
    done = finish(api, started.json()["sync_id"])
    assert (done["status"], done["result"]["total_files"]) == ("completed", 9)
    assert api.get("/api/dashboard").json()["total_files"] == 9


def test_only_one_task_runs_for_an_account(api, drive, monkeypatch):
    release = []

    class Slow(FakeDrive):
        def iter_files(self):
            while not release:
                time.sleep(0.01)
            yield item("a")

    monkeypatch.setattr(tasks, "DriveClient", lambda credentials, rate: Slow())
    first = api.post("/api/sync/full").json()["sync_id"]
    assert api.post("/api/sync/incremental").status_code == 409
    assert api.get("/api/profiles").json()[0]["task"]["id"] == first
    # Reading still works, from the data before this sync.
    assert api.get("/api/dashboard").json()["total_files"] == 8
    release.append(True)
    assert finish(api, first)["status"] == "completed"


def test_expired_sign_in_is_shown_and_data_stays_readable(api, monkeypatch):
    def expired(slug):
        raise ReauthRequired("The Google sign-in has expired.")
    monkeypatch.setattr(auth, "load_credentials", expired)
    done = finish(api, api.post("/api/sync/incremental").json()["sync_id"])
    assert (done["status"], done["needs_sign_in"]) == ("failed", True)
    assert api.get("/api/profiles").json()[0]["auth_status"] == "sign_in_needed"
    assert api.get("/api/dashboard").status_code == 200


def test_unexpected_failures_do_not_leak_details(api, monkeypatch, caplog):
    def broken(*args):
        raise RuntimeError("private file name")
    monkeypatch.setattr(tasks, "run_sync", broken)
    done = finish(api, api.post("/api/sync/full").json()["sync_id"])
    assert done["status"] == "failed" and "private" not in done["message"] + caplog.text


def test_sign_in_from_the_page(api):
    started = api.post("/api/profiles/auth", json={"slug": "me", "label": "Home"})
    assert finish(api, started.json()["task_id"])["result"] == {"email": ME}
    assert api.get("/api/profiles").json()[0]["label"] == "Home"
    assert api.post("/api/profiles/auth", json={"slug": "../x"}).status_code == 400


def test_accounts_are_chosen_explicitly(api):
    assert api.get("/api/dashboard", headers={"X-Profile-Slug": ""}).status_code == 400
    assert api.get("/api/dashboard", params={"profile": "nobody"}).status_code == 404


def test_read_connection_cannot_write(api):
    reader = db.connect_readonly(config.db_path("me"))
    with pytest.raises(sqlite3.OperationalError):
        reader.execute("DELETE FROM fix_list")
    reader.close()


def test_every_search_filter_runs(api):
    for state in search.STATES:
        assert api.get("/api/files", params={"search": f"is:{state}"}).status_code == 200
    for kind in search.TYPES:
        assert api.get("/api/files", params={"search": f"type:{kind}"}).status_code == 200


def test_views_stay_quick_with_many_files(api, drive):
    drive.files = [item(f"d{n}", folder=True, permissions=(OWNER, ANYONE)) for n in range(100)]
    drive.files += [item(f"f{n}", parent=f"d{n % 100}", permissions=(OWNER, ANYONE, SAM)) for n in range(12000)]
    tasks.run_sync("me", "full")
    for url in ("/api/dashboard", "/api/folders/tree?parent_id=root", "/api/files?search=is:public",
                "/api/files?email=sam@partner.example", "/api/files?source_id=d1&permission_id=anyoneWithLink",
                "/api/links", "/api/people", "/api/shares"):
        started = time.monotonic()
        assert api.get(url).status_code == 200
        assert time.monotonic() - started < 3, url
