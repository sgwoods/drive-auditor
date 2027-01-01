"""Phase 2 tests. All data is made up, and Drive and the Keychain are replaced."""

import json
import sqlite3
import threading
import time

import pytest
from fastapi.testclient import TestClient

from app import auth, config, db, deps, lookup, main, remediation, search, sync, tasks
from app.access import COOKIE, Access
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
    client = connected("me")
    with client:
        yield client


def connected(slug=None):
    access = Access()
    client = TestClient(main.create_app(access), base_url="http://127.0.0.1:8765",
                        headers={"X-Profile-Slug": slug} if slug else {})
    client.cookies.set(COOKIE, access.session)
    return client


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


def test_items_shared_differently_from_their_folder_are_marked(api, drive):
    lee = {"id": "p-lee@other.example", "type": "user", "role": "owner", "emailAddress": "lee@other.example"}
    mine = {**OWNER, "role": "writer"}
    lee_edits = user("lee@other.example", "writer")
    closed = {**user("old@work.example"), "deleted": True}
    drive.files += [
        item("mixed", "Mixed", folder=True, permissions=(OWNER, SAM, lee_edits)),
        item("same", "Same", parent="mixed", permissions=(OWNER, SAM, lee_edits)),
        item("gone", "Gone", parent="mixed", permissions=(OWNER, SAM, lee_edits, closed)),
        item("lees", "Lee's", parent="mixed", ownedByMe=False, permissions=(lee, mine, SAM),
             owners=[{"emailAddress": "lee@other.example", "displayName": "Lee"}]),
        item("wider", "Wider", parent="mixed", permissions=(OWNER, SAM, lee_edits, ANYONE)),
        item("narrower", "Narrower", parent="mixed", permissions=(OWNER, lee_edits)),
        item("role", "Role", parent="mixed", permissions=(OWNER, lee_edits, {**SAM, "role": "reader"})),
        item("hidden", "Hidden", parent="mixed", ownedByMe=False, shared=True, permissions=None,
             owners=[{"emailAddress": "lee@other.example", "displayName": "Lee"}])]
    drive.permissions["hidden"] = sync.DriveError("no", 403)
    finish(api, api.post("/api/sync/full").json()["sync_id"])
    rows = {row["name"]: row["differs"] for row in api.get("/api/files", params={"parent_id": "mixed"}).json()["items"]}
    sides = {name: found and tuple([(p["email"] or p["type"], p["role"]) for p in found[side]] for side in ("extra", "missing"))
             for name, found in rows.items()}
    sam = "sam@partner.example"
    assert sides == {"Same": None, "Gone": None, "Lee's": None, "Hidden": None, "Wider": ([("anyone", "reader")], []),
                     "Narrower": ([], [(sam, "writer")]), "Role": ([(sam, "reader")], [(sam, "writer")])}
    assert "differs" not in api.get("/api/files", params={"parent_id": "root"}).json()["items"][0]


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


def test_the_browser_always_checks_for_a_newer_build(api):
    assert api.get("/").headers["cache-control"] == "no-cache"


def test_only_a_confirmed_or_resumed_job_can_change_drive(api):
    changing = {(route.path, method) for module in (main.ask_files, main.collections, main.dates, main.dropbox, main.files, main.folder_names, main.jobs, main.login, main.loose, main.old_accounts, main.people, main.plans, main.private_words, main.profiles, main.todo)
                for route in module.router.routes for method in route.methods - {"GET", "HEAD"}}
    assert {path for path, _ in changing} == {
        "/api/profiles/auth", "/api/sync/{mode}", "/api/files/{file_id}/refresh", "/api/files/people", "/api/trusted", "/api/trusted/{identity_id}",
        "/api/people/links", "/api/people/combine", "/api/people/many", "/api/people/not-same", "/api/people/mine", "/api/groups", "/api/groups/{group_id}", "/api/groups/{group_id}/members", "/api/groups/{group_id}/merge", "/api/groups/{group_id}/family",
        "/api/fix-list", "/api/fix-list/{item_id}",
        "/api/asks", "/api/asks/options", "/api/asks/open", "/api/asks/{ask_id}", "/api/asks/{ask_id}/file", "/api/asks/{ask_id}/declined",
        "/api/people/name", "/api/old-accounts", "/api/public-on-purpose", "/api/finished", "/api/marks", "/api/notices",
        "/api/jobs/plan", "/api/jobs/{job_id}/execute", "/api/jobs/{job_id}/resume",
        "/api/jobs/{job_id}/pause", "/api/jobs/{job_id}/cancel",
        "/api/collections", "/api/collections/preview", "/api/collections/{collection_id}", "/api/collections/{collection_id}/items",
        "/api/collections/{collection_id}/group",
        "/api/dropbox/app", "/api/dropbox/{account}/check", "/api/dropbox/{account}/stop", "/api/dropbox/{account}",
        "/api/plans", "/api/plans/{plan_id}", "/api/plans/{plan_id}/steps/{step}", "/api/plans/{plan_id}/retire",
        "/api/private-words", "/api/login-start", "/api/loose/skip", "/api/folder-names/skip", "/api/dates/look", "/api/todo/aside", "/api/todo/fixes/{fix}", "/api/todo/rules", "/api/todo/rules/{rule_id}"}


# Views

def test_dashboard(api):
    data = api.get("/api/dashboard").json()
    expected = {"total_files": 8, "anyone_count": 3, "anyone_writer_count": 1, "external_writers": 1,
                "external_people": 2, "non_owned_files": 1, "unknown_files": 1, "high_risk_files": 1}
    assert {key: data[key] for key in expected} == expected


def test_people_are_listed_for_just_the_ticked_files(api):
    ids = {row["name"]: row["id"] for row in api.get("/api/files", params={"limit": 50}).json()["items"]}

    def who(*names):
        found = api.post("/api/files/people", json={"ids": [ids[name] for name in names]}).json()
        return [(row["value"], row["items"], row["can_lower"], row["above"]) for row in found["people"]], found["not_yours"], found["inside"]
    assert who("Diary") == ([], 0, False)
    assert who("Budget été.xlsx", "Diary", "Theirs") == ([("kim@friend.example", 1, False, False), ("sam@partner.example", 1, True, True)], 1, False)
    assert who("Team") == ([("sam@partner.example", 3, True, False), ("kim@friend.example", 1, False, False)], 0, True)
    assert who("Flyer.pdf") == ([("anyone", 1, False, True)], 0, False)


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


def test_links_can_be_searched_by_name_or_by_what_is_inside(api):
    def look(text, path="links"):
        return {row["name"]: row["inside"] for row in api.get(f"/api/{path}", params={"search": text}).json()["items"]}
    assert look("dra") == {"Draft": False} and look("open")["Open"] is False
    assert look("flyer") == {"Open": True} == look("FLYER", "public-folders")
    assert api.get("/api/links", params={"search": "flyer"}).json()["items"][0]["item_count"] == 2  # The row still counts everything it covers.
    assert look("diary") == {} == look("diary", "public-folders")  # It isn't shared by link.
    assert api.get("/api/links", params={"search": "group:nobody"}).status_code == 422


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
    added = api.put("/api/trusted", json={"match_type": "domain", "value": "Partner.example", "level": "trusted"})
    assert added.status_code == 200
    assert api.get("/api/files/budget").json()["risk"] == before - 20
    people = {r["value"] for r in api.get("/api/people", params={"untrusted_only": True}).json()["items"]}
    assert people == {"kim@friend.example"}
    changed = api.put("/api/trusted", json={"match_type": "domain", "value": "partner.example", "level": "mostly"})
    assert changed.json()["id"] == added.json()["id"]
    assert api.delete(f"/api/trusted/{added.json()['id']}").status_code == 204
    assert api.get("/api/files/budget").json()["risk"] == before


def test_risky_trust_entries_are_refused(api):
    for match_type, value in (("domain", "gmail.com"), ("domain", "sam@x.example"), ("email", "sam")):
        body = {"match_type": match_type, "value": value, "level": "trusted"}
        assert api.put("/api/trusted", json=body).status_code == 422
    body = {"match_type": "email", "value": ME, "level": "uncertain"}
    assert api.put("/api/trusted", json=body).status_code == 409
    me = api.get("/api/trusted").json()[0]
    assert (me["value"], api.delete(f"/api/trusted/{me['id']}").status_code) == (ME, 409)


def test_trust_levels(api):
    def risk(level, match_type="email", value="sam@partner.example"):
        body = {"match_type": match_type, "value": value, "level": level}
        assert api.put("/api/trusted", json=body).status_code == 200
        data = api.get("/api/files/budget").json()
        return data["risk"], next(p["external"] for p in data["permissions"] if p["email"] == "sam@partner.example")

    assert risk("trusted") == (0, False)
    assert risk("mostly") == (10, False)
    assert api.get("/api/files/budget").json()["reasons"] == ["mostly_trusted_writer"]
    assert risk("uncertain") == (20, True)
    # A person's own level counts before their domain's.
    assert risk("trusted", "domain", "partner.example") == (20, True)
    person = api.get("/api/people", params={"search": "sam"}).json()["items"][0]
    assert (person["trust"]["level"], person["trust"]["match_type"]) == ("uncertain", "email")


def test_groups(api, drive):
    family, = api.get("/api/groups").json()
    assert (family["name"], family["member_count"]) == ("Family", 0)
    url = f"/api/groups/{family['id']}/members"
    kim = {"match_type": "email", "value": "Kim@friend.example"}
    assert found(api, "group:family") == set()
    assert api.put(url, json=kim).status_code == api.put(url, json=kim).status_code == 204
    assert found(api, "group:family") == {"Budget été.xlsx"}
    assert api.put(url, json={"match_type": "email", "value": "lee@other.example"}).status_code == 204
    assert found(api, "GROUP:Family") == {"Budget été.xlsx", "Theirs"}  # something a member owns counts too
    assert "Budget été.xlsx" not in found(api, "-group:family")
    people = api.get("/api/people", params={"group": "family"}).json()["items"]
    assert [(p["value"], p["groups"]) for p in people] == [
        ("kim@friend.example", [{"id": family["id"], "name": "Family"}])]
    club = api.post("/api/groups", json={"name": " Book  club "}).json()
    assert club["name"] == "Book club" and api.post("/api/groups", json={"name": "book CLUB"}).status_code == 409
    partner = {"match_type": "domain", "value": "partner.example"}
    assert api.put(f"/api/groups/{club['id']}/members", json=partner).status_code == 204
    assert found(api, 'group:"book club" type:folder') == {"Team", "Plans"}
    assert api.put(url, json={"match_type": "domain", "value": "gmail.com"}).status_code == 422
    tasks.run_sync("me", "full")
    assert [g["member_count"] for g in api.get("/api/groups").json()] == [1, 2]  # a full sync keeps them
    assert api.request("DELETE", url, json=kim).status_code == 204
    assert found(api, "group:family") == {"Theirs"}
    assert api.delete(f"/api/groups/{club['id']}").status_code == 204
    response = api.get("/api/files", params={"search": 'group:"book club"'})
    assert response.status_code == 422 and "Family" in response.json()["detail"]


def test_collections(api, drive):
    drive.files += [item("club", "Orca club", folder=True), item("minutes", "Minutes", parent="club"),
                    item("photos", "Photos", folder=True, parent="club"), item("teampic", "Team.jpg", parent="photos", size="10", mimeType="image/jpeg"),
                    item("cadet", "Orcadian trip"), item("camel", "OrcaRoster"), item("snake", "orca_2012.xls"),
                    item("roster", "League roster")]
    finish(api, api.post("/api/sync/full").json()["sync_id"])

    def inside(**params):
        return set(names(api.get("/api/files", params={"collection": made, **params})))

    def by_hand(state, *ids):
        assert api.post(f"/api/collections/{made}/items", json={"ids": ids, "state": state}).status_code == 204

    assert found(api, "word:orca") == {"Orca club", "OrcaRoster", "orca_2012.xls"}
    assert found(api, "orca") == {"Orca club", "OrcaRoster", "orca_2012.xls", "Orcadian trip"}
    body = {"name": " Sea  club ", "terms": ["word:orca", " league roster ", "", "word:orca"]}
    made = api.post("/api/collections", json=body).json()["id"]
    everything = {"Orca club", "Minutes", "Photos", "Team.jpg", "OrcaRoster", "orca_2012.xls", "League roster"}
    assert inside() == everything
    assert inside(search="type:image") == {"Team.jpg"}
    row, = api.get("/api/collections").json()
    assert (row["name"], row["item_count"], row["size"], row["error"]) == ("Sea club", 7, 10, None)
    assert [(m["term"], m["count"]) for m in api.get(f"/api/collections/{made}").json()["matches"]] == [
        ("word:orca", 3), ("league roster", 1)]

    by_hand("removed", "photos")  # and what was only here because of it
    assert inside() == everything - {"Photos", "Team.jpg"}
    by_hand("added", "teampic", "diary")
    assert inside() == everything - {"Photos"} | {"Diary"}
    tasks.run_sync("me", "full")  # keeps choices made by hand
    detail = api.get(f"/api/collections/{made}").json()
    assert [i["name"] for i in detail["removed"]] == ["Photos"] and {i["name"] for i in detail["added"]} == {"Diary", "Team.jpg"}
    by_hand("automatic", "photos", "teampic", "diary")
    assert inside() == everything
    assert api.put(f"/api/collections/{made}", json={**body, "include_inside": False}).status_code == 204
    assert inside() == everything - {"Minutes", "Photos", "Team.jpg"}
    assert api.put(f"/api/collections/{made}", json={"name": "Sea club", "terms": []}).status_code == 204
    assert inside() == set()

    assert api.post("/api/collections", json={"name": "SEA club"}).status_code == 409
    for bad in ("is:nonsense", '""', "group:nobody"):
        assert api.post("/api/collections", json={"name": "Bad", "terms": [bad]}).status_code == 422, bad
    assert api.delete(f"/api/collections/{made}").status_code == 204
    assert api.get("/api/files", params={"collection": made}).status_code == 404


def test_collections_can_use_people_with_or_without_searches(api, drive):
    old, new = user("pat.long@old.example"), user("pat.long@new.example", "writer")
    drive.files += [item("a", "Orca plan", permissions=(OWNER, old)), item("b", "Orca notes", permissions=(OWNER, new)),
                    item("c", "Orca alone"), item("d", "Lunch", permissions=(OWNER, new)),
                    item("e", "Lookalike", permissions=(OWNER, user("xpat.long@new.example")))]
    finish(api, api.post("/api/sync/full").json()["sync_id"])
    body = {"name": "Pat", "terms": ["orca"], "people": ["Pat.Long@new.example"]}
    made = api.post("/api/collections", json=body).json()["id"]

    def inside(**changes):
        assert api.put(f"/api/collections/{made}", json={**body, **changes}).status_code == 204
        return set(names(api.get("/api/files", params={"collection": made})))

    assert inside() == {"Orca notes"}
    assert inside(match="either") == {"Orca plan", "Orca notes", "Orca alone", "Lunch"}
    assert inside(terms=[]) == {"Orca notes", "Lunch"}
    assert inside(terms=[], people=["pat.long"]) == {"Orca plan", "Orca notes", "Lunch", "Lookalike"}
    assert inside(terms=[], people=["lee@other.example"]) == {"Theirs"}  # files they own count
    link = {"email": "pat.long@old.example", "other": "pat.long@new.example"}
    assert api.post("/api/people/links", json=link).status_code == 204
    assert inside() == {"Orca plan", "Orca notes"}
    matches = api.get(f"/api/collections/{made}").json()["matches"]
    assert [(m["kind"], m["count"]) for m in matches] == [("search", 3), ("person", 3)]


def test_several_addresses_can_be_one_person(api, drive):
    home, work, other = "pat@home.example", "pat@work.example", "patricia@else.example"
    named = lambda email: {**user(email, "writer"), "displayName": "Pat Long"}  # noqa: E731
    drive.files += [item("a", "At home", permissions=(OWNER, named(home))), item("b", "At work", permissions=(OWNER, named(work))),
                    item("both", "Both", permissions=(OWNER, named(home), named(work), user(other)))]
    finish(api, api.post("/api/sync/full").json()["sync_id"])
    group = api.get("/api/groups").json()[0]["id"]
    member = {"match_type": "email", "value": work}

    def rows(**params):
        return {row["value"]: row for row in api.get("/api/people", params=params).json()["items"]}

    def link(email, to):
        return api.post("/api/people/links", json={"email": to, "other": email}).status_code

    assert rows()[home]["suggested"] == [work] and rows()["kim@friend.example"]["suggested"] == []
    api.put(f"/api/groups/{group}/members", json=member)
    api.put("/api/trusted", json={"match_type": "email", "value": home, "level": "mostly"})
    assert link(work, home) == 204 and link(work, home) == 409 and link(other, home) == 204
    person = rows()[home]
    assert (person["file_count"], person["addresses"], person["suggested"]) == (3, [home, work, other], [])
    assert person["trust"]["level"] == "mostly" and [g["id"] for g in person["groups"]] == [group]
    assert work not in rows() and rows(search="patricia")[home]["file_count"] == 3
    everything = {"At home", "At work", "Both"}
    assert found(api, f"with:{work}") == {"At work", "Both"} and found(api, f"with:{work.split('@')[1]}") == {"At work", "Both"}
    assert found(api, "with:patricia") == found(api, "", email=other) == found(api, "group:family") == everything
    assert api.get("/api/files/b").json()["risk"] == 10  # trust applies to every address
    assert "Both" not in found(api, "several:work.example")
    assert {p["person"] for p in api.get("/api/files/both").json()["permissions"]} == {ME, home}
    tasks.run_sync("me", "full")
    assert rows()[home]["addresses"] == [home, work, other]
    api.request("DELETE", f"/api/groups/{group}/members", json=member)
    assert found(api, "group:family") == set()
    api.delete(f"/api/trusted/{rows()[home]['trust']['id']}")
    assert api.get("/api/files/b").json()["risk"] == 20

    assert api.delete("/api/people/links", params={"email": home}).status_code == 204  # the others stay together
    assert rows()[home]["addresses"] == [home] and rows()[work]["addresses"] == [work, other]
    assert api.delete("/api/people/links", params={"email": work}).status_code == 204
    assert set(rows()) >= {home, work, other}
    assert api.delete("/api/people/links", params={"email": work}).status_code == 404
    assert link(ME, home) == 409 and link("nobody@nowhere.example", home) == 404 and link(home, home) == 409


def test_ticked_people_can_be_combined_and_split_again(api, drive):
    one, two, three = (f"kit@{place}.example" for place in ("home", "work", "club"))
    drive.files += [item("a", "A", permissions=(OWNER, user(one, "writer"), user(two))), item("b", "B", permissions=(OWNER, user(three)))]
    finish(api, api.post("/api/sync/full").json()["sync_id"])
    family = api.get("/api/groups").json()[0]["id"]
    crew = api.post("/api/groups", json={"name": "Crew"}).json()["id"]

    def rows():
        return {row["value"]: row for row in api.get("/api/people", params={"search": "kit@"}).json()["items"]}

    def many(**body):
        return api.put("/api/people/many", json={"match_type": "email", "values": [one, two], **body}).status_code

    def combine(*emails, **body):
        return api.post("/api/people/combine", json={"emails": emails, "level": None, "groups": [], **body})

    assert many(level="mostly") == many(group=crew) == 204
    assert [rows()[email]["trust"]["level"] for email in (one, two)] == ["mostly"] * 2 and rows()[three]["trust"] is None
    assert many(level="none") == 204 and rows()[one]["trust"] is None
    assert many(group=999) == 404 and many(values=[ME], level="mostly") == 409
    assert many(match_type="domain", values=["gmail.com"], level="trusted") == 422

    done = combine(one, two, three, name=" Kit  Hale ", level="trusted", groups=[family])
    assert done.json() == {"value": one, "addresses": [one, two, three]}
    kit, = rows().values()
    assert (kit["name"], kit["file_count"], kit["trust"]["level"], [g["id"] for g in kit["groups"]]) == ("Kit Hale", 2, "trusted", [family])
    assert combine(one, two).status_code == 409 and combine(one, one).status_code == 422
    assert combine("kim@friend.example", "nobody@nowhere.example").status_code == 404
    assert combine("kim@friend.example", ME).status_code == 409
    assert combine("kim@friend.example", "sam@partner.example", groups=[999]).status_code == 404
    assert api.get("/api/people", params={"search": "kim@"}).json()["items"][0]["addresses"] == ["kim@friend.example"]  # Nothing half done.
    assert api.post("/api/people/combine", json={"emails": [one, two]}).status_code == 422  # The level and groups are never guessed.

    assert api.delete("/api/people/links", params={"email": two, "everyone": True}).status_code == 204
    assert {value: (row["name"], row["trust"]["level"]) for value, row in rows().items()} == {email: (None, "trusted") for email in (one, two, three)}


def test_people_are_suggested_from_a_half_remembered_name(api, drive):
    def person(email, name=None):
        return {**user(email), **({"displayName": name} if name else {})}

    owner = [{"emailAddress": "rowan.thorne@club.example", "displayName": "Rowan Thorne"}]
    drive.files += [
        item("a", "A", permissions=(OWNER, person("rowan@home.example", "Rowan Thorne"), person("coach7@club.example", "Rowan Thorne"),
                                    person("rthorne@school.example"), person("rowan.lee@home.example", "Rowan Lee"))),
        item("b", "B", permissions=(OWNER, person("rowan@home.example", "Rowan Thorne"), person("bea@thorne.example", "Bea Pike"))),
        item("c", "C", ownedByMe=False, permissions=None, shared=True, owners=owner)]
    drive.permissions["c"] = sync.DriveError("no", 403)
    finish(api, api.post("/api/sync/full").json()["sync_id"])

    def suggest(text):
        return {p["value"]: p["likely"] for p in api.get("/api/people/suggest", params={"q": text}).json()}

    full = {"rowan@home.example", "coach7@club.example", "rowan.thorne@club.example"}
    found_people = suggest("rowan thorne")
    assert {value for value, likely in found_people.items() if likely} == full
    assert {value for value, likely in found_people.items() if not likely} == {
        "rthorne@school.example", "rowan.lee@home.example", "bea@thorne.example"}
    for misspelled in ("Rowen Thorn", "rowna thorne", "Rowan Thornne", "rowan thor"):
        assert full <= {value for value, likely in suggest(misspelled).items() if likely}, misspelled
    assert set(suggest("coach7")) == {"coach7@club.example"}
    assert "sam@partner.example" in suggest("partner.ex") and suggest("partnr.example") == {}
    assert suggest(ME) == suggest("zzzz") == suggest(" ") == suggest("a") == {}
    counts = {p["value"]: p["file_count"] for p in api.get("/api/people/suggest", params={"q": "thorne"}).json()}
    assert counts["rowan@home.example"] == 2 and counts["rowan.thorne@club.example"] == 1
    api.post("/api/people/links", json={"email": "rowan@home.example", "other": "coach7@club.example"})
    linked = next(p for p in api.get("/api/people/suggest", params={"q": "coach7"}).json())
    assert linked["value"] == "rowan@home.example" and len(linked["addresses"]) == 2


def test_people_on_the_same_files_are_suggested(api, drive):
    ann, ben, cat, dee, eve = (user(f"{name}@club.example") for name in ("ann", "ben", "cat", "dee", "eve"))
    gone = {**user("gone@club.example"), "deleted": True}
    drive.files += [item(f"club{n}", f"Club {n}", permissions=(OWNER, ann, ben, dee, gone)) for n in range(6)]
    drive.files += [item(f"home{n}", f"Home {n}", permissions=(OWNER, dee)) for n in range(60)]  # Dee is on nearly everything
    drive.files += [item("one", "One", permissions=(OWNER, ann, cat)), item("other", "Other", permissions=(OWNER, eve)),
                    item("owned", "Owned", ownedByMe=False, permissions=({**OWNER, "id": "f", "emailAddress": "fay@club.example"}, ann),
                         owners=[{"emailAddress": "fay@club.example", "displayName": "Fay"}])]
    finish(api, api.post("/api/sync/full").json()["sync_id"])

    def alongside(*people):
        found = api.post("/api/collections/preview", json={"people": people}).json()["alongside"]
        return [(p["value"].partition("@")[0], p["shared_count"], p["file_count"]) for p in found]

    assert alongside("ann@club.example") == [("ben", 6, 6), ("cat", 1, 1), ("fay", 1, 1), ("dee", 6, 66)]
    assert [name for name, *_ in alongside("ann@club.example", "ben@club.example")] == ["cat", "fay", "dee"]
    assert alongside("club.example") == [] and alongside() == []
    api.post("/api/people/links", json={"email": "ben@club.example", "other": "cat@club.example"})
    assert alongside("ann@club.example")[0] == ("ben", 7, 7)
    assert "cat" not in str(alongside("cat@club.example")) and "ben" not in str(alongside("cat@club.example"))


def test_a_collection_can_be_tried_before_saving(api):
    draft = {"terms": ["budget", "word:open"], "people": ["sam@partner.example"], "match": "either"}
    result = api.post("/api/collections/preview", json=draft).json()
    assert [m["count"] for m in result["matches"]] == [1, 1, 3] and result["item_count"] == 6
    assert api.get("/api/collections").json() == []
    assert api.post("/api/collections/preview", json={"terms": ["is:nonsense"]}).status_code == 422


def test_a_collection_that_uses_a_deleted_group_says_so(api):
    group = api.post("/api/groups", json={"name": "Crew"}).json()["id"]
    api.post("/api/collections", json={"name": "Crew files", "terms": ["group:crew"]})
    api.post("/api/collections", json={"name": "Other", "terms": ["diary"]})
    api.delete(f"/api/groups/{group}")
    broken, fine = api.get("/api/collections").json()
    assert "crew" in broken["error"] and fine["item_count"] == 1
    assert api.get(f"/api/collections/{broken['id']}").json()["matches"] == []


def test_a_collections_people_can_become_a_group(api, drive):
    home, work = user("pat@home.example"), user("pat@work.example")
    drive.files += [item("a", "Plan", permissions=(OWNER, home)), item("b", "Rota", permissions=(OWNER, work))]
    finish(api, api.post("/api/sync/full").json()["sync_id"])
    api.post("/api/people/links", json={"email": "pat@home.example", "other": "pat@work.example"})
    made = api.post("/api/collections", json={"name": 'My "home" crew', "people": ["PAT@home.example", "robin"]}).json()["id"]
    group = api.post(f"/api/collections/{made}/group")
    assert group.status_code == 201 and group.json()["name"] == "My home crew"
    assert (group.json()["added"], group.json()["left_out"]) == (1, ["robin"])  # "robin" could be anyone.
    assert set(names(api.get("/api/files", params={"search": 'group:"My home crew"'}))) == {"Plan", "Rota"}
    assert api.post(f"/api/collections/{made}/group").json()["id"] == group.json()["id"]  # Again adds to the same one.
    vague = api.post("/api/collections", json={"name": "Vague", "people": ["robin"]}).json()["id"]
    assert api.post(f"/api/collections/{vague}/group").status_code == 422
    assert api.post("/api/collections/999/group").status_code == 404


def test_family_and_work_labels_become_groups(tmp_path):
    path = tmp_path / "drive.db"
    old = sqlite3.connect(path)
    for script in db.MIGRATIONS[:2]:
        old.executescript(script)
    old.executemany("INSERT INTO trusted_identities (match_type, value, label, created_at) VALUES (?, ?, ?, 'x')",
                    [("email", ME, "self"), ("email", "a@one.example", "family"), ("domain", "two.example", "work"),
                     ("email", "c@three.example", "trusted_external")])
    old.execute("PRAGMA user_version = 2")
    old.commit()
    old.close()
    conn = db.connect(path)
    assert {row["level"] for row in conn.execute("SELECT level FROM trusted_identities")} == {"trusted"}
    assert [tuple(row) for row in conn.execute(
        "SELECT g.name, m.match_type, m.value FROM group_members m JOIN people_groups g ON g.id = m.group_id"
        " ORDER BY g.name")] == [("Family", "email", "a@one.example"), ("Work", "domain", "two.example")]
    assert conn.execute("SELECT label FROM trusted_identities WHERE value = ?", (ME,)).fetchone()[0] == "self"
    conn.close()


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
    client = connected()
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
    api.post("/api/collections", json={"name": "Big", "terms": ["f1", "word:d", "is:public f2"]})
    for url in ("/api/collections", "/api/collections/1", "/api/files?collection=1", "/api/dashboard", "/api/folders/tree?parent_id=root", "/api/files?search=is:public",
                "/api/files?email=sam@partner.example", "/api/files?source_id=d1&permission_id=anyoneWithLink",
                "/api/links", "/api/people", "/api/shares"):
        started = time.monotonic()
        assert api.get(url).status_code == 200
        assert time.monotonic() - started < 3, url


def test_likely_other_addresses_of_one_person(api, drive):
    def add(address, name=None):
        drive.files.append(item(f"f-{address}", permissions=(OWNER, {**user(address), **({"displayName": name} if name else {})})))
    add("dinorobin@one.example", "Robin Lane")
    add("robin.lane@two.example")                     # Their name is in the address.
    add("rlane@work.example")                         # Initial and last name.
    add("other@three.example", "Robyn Lane")          # A small misspelling.
    add("dinorobin@four.example", "dinorobin")        # The same name before the @.
    add("robin.moss@five.example", "Robin Moss")      # Only the first name, so last.
    add("jo.lane@six.example", "Jo Lane")             # Family, not the same person.
    add("pat@seven.example", "Pat Reed")
    tasks.run_sync("me", "full")

    def alike(email):
        return [(p["value"].partition("@")[2].split(".")[0], p["likely"]) for p in api.get("/api/people/alike", params={"email": email}).json()]
    found = alike("dinorobin@one.example")
    assert set(found[:4]) == {("two", True), ("three", True), ("four", True), ("work", True)}
    assert found[4:] == [("five", False)]
    assert ("one", True) in alike("rlane@work.example")  # It works from the other side too.
    assert alike("pat@seven.example") == [] == alike("nobody@none.example")
    for other in ("two.example", "work.example"):
        name = {"two.example": "robin.lane", "work.example": "rlane"}[other]
        assert api.post("/api/people/links", json={"email": "dinorobin@one.example", "other": f"{name}@{other}"}).status_code == 204
    assert {place for place, _ in alike("dinorobin@one.example")} == {"three", "four", "five"}


def test_merging_groups(api):
    old, new = (api.post("/api/groups", json={"name": name}).json()["id"] for name in ("My crew", "Crew"))
    for group, value in ((old, "sam@partner.example"), (old, "kim@friend.example"), (new, "kim@friend.example")):
        assert api.put(f"/api/groups/{group}/members", json={"match_type": "email", "value": value}).status_code == 204
    made = api.post("/api/collections", json={"name": "Set", "terms": ['group:"My crew" plans'], "people": []})
    assert made.status_code == 201, made.text
    assert api.post(f"/api/groups/{old}/merge?into={old}").status_code == 422
    assert api.post(f"/api/groups/{old}/merge?into=999").status_code == 404
    assert api.post(f"/api/groups/{old}/merge?into={new}").status_code == 204
    groups = {group["name"]: group["member_count"] for group in api.get("/api/groups").json()}
    assert groups["Crew"] == 2 and "My crew" not in groups
    kept = next(c for c in api.get("/api/collections").json() if c["name"] == "Set")
    assert kept["terms"] == ['group:"Crew" plans'] and kept["error"] is None


def test_renaming_a_group_keeps_filters_and_collections_working(api):
    group = api.post("/api/groups", json={"name": "Crew"}).json()["id"]
    api.put(f"/api/groups/{group}/members", json={"match_type": "email", "value": "kim@friend.example"})
    api.post("/api/collections", json={"name": "Set", "terms": ["group:crew"], "people": []})
    assert api.put(f"/api/groups/{group}", json={"name": " Kim+Sam  & co "}).status_code == 204
    assert found(api, 'group:"Kim+Sam & co"') == {"Budget \u00e9t\u00e9.xlsx"}
    assert api.get("/api/people", params={"group": "Kim+Sam & co"}).json()["total"] == 1
    kept, = api.get("/api/collections").json()
    assert kept["terms"] == ['group:"Kim+Sam & co"'] and kept["error"] is None and kept["item_count"] == 1
    other = api.post("/api/groups", json={"name": "Other"}).json()["id"]
    assert api.put(f"/api/groups/{other}", json={"name": "kim+sam & CO"}).status_code == 409
    assert api.put(f"/api/groups/{group}", json={"name": "KIM+sam & co"}).status_code == 204  # Only the capitals change.
    assert api.put("/api/groups/999", json={"name": "Gone"}).status_code == 404
    assert api.put(f"/api/groups/{group}", json={"name": 'a"b'}).status_code == 422


def test_saying_a_suggestion_is_someone_else(api, drive):
    robin = {**user("robin@one.example"), "displayName": "Robin Lane"}
    twin = {**user("robin.l@two.example"), "displayName": "Robin Lane"}
    drive.files += [item("a", "A", permissions=(OWNER, robin)), item("b", "B", permissions=(OWNER, twin)),
                    item("c", "C", permissions=(OWNER, user("jrobin@three.example")))]
    finish(api, api.post("/api/sync/full").json()["sync_id"])

    def alike(email="robin@one.example"):
        return [p["value"] for p in api.get("/api/people/alike", params={"email": email}).json()]

    def on_list():
        return {row["value"]: row["suggested"] for row in api.get("/api/people", params={"search": "robin"}).json()["items"]}
    assert alike() == ["robin.l@two.example", "jrobin@three.example"]  # The one that may be a surname comes last.
    for other in alike():
        assert api.post("/api/people/not-same", json={"email": "robin@one.example", "other": other}).status_code == 204
    assert alike() == [] and "robin@one.example" not in alike("robin.l@two.example")
    assert on_list()["robin@one.example"] == on_list()["robin.l@two.example"] == []
    said = {"params": {"email": "robin@one.example"}}
    assert api.get("/api/people/not-same", **said).json() == ["jrobin@three.example", "robin.l@two.example"]
    assert api.delete("/api/people/not-same", params={**said["params"], "other": "jrobin@three.example"}).status_code == 204
    assert alike() == ["jrobin@three.example"]
    link = {"email": "robin@one.example", "other": "robin.l@two.example"}
    assert api.post("/api/people/links", json=link).status_code == 204  # Changing your mind is fine.
    assert "robin.l@two.example" not in api.get("/api/people/not-same", **said).json()
    assert api.post("/api/people/not-same", json=link).status_code == 409


def test_lists_and_searches_can_cover_only_some_addresses(api, drive):
    old, new = "robin@school.example", "robin@home.example"
    drive.files += [item("a", "Old one", permissions=(OWNER, user(old))), item("b", "New one", permissions=(OWNER, user(new))),
                    {**item("c", "Theirs too", permissions=()), "ownedByMe": False, "owners": [{"emailAddress": new, "displayName": "Robin"}]}]
    finish(api, api.post("/api/sync/full").json()["sync_id"])
    assert api.post("/api/people/links", json={"email": new, "other": old}).status_code == 204

    def shared(**params):
        return {row["name"] for row in api.get("/api/shares", params=params).json()["items"]}
    assert shared(email=old) == shared(emails=f"{old},{new}") == {"Old one", "New one"} and shared(emails=old) == {"Old one"}
    assert found(api, "", people=old) == found(api, f"with:{old}") == found(api, "with:school.example") == {"Old one"}
    assert found(api, "", people=f"{old},{new}") == {"Old one", "New one", "Theirs too"}
    assert found(api, "owner:school.example") == found(api, f"owner:{old}") == set() and found(api, "owner:home.example") == {"Theirs too"}


def test_refreshing_one_file(api, drive):
    def details(file_id):
        drive.reads = getattr(drive, "reads", 0) + 1
        if file_id == "gone":
            raise sync.DriveError("no", 404)
        return next(file for file in drive.files if file["id"] == file_id)
    drive.file_details = details
    before = api.get("/api/files/draft").json()
    assert before["risk"] and before["checked_at"]

    position = next(i for i, file in enumerate(drive.files) if file["id"] == "draft")
    drive.files[position] = item("draft", "Final", parent="open", permissions=(OWNER, KIM))
    assert api.post("/api/files/draft/refresh").status_code == 200
    after = api.get("/api/files/draft").json()
    assert (after["name"], after["path"], after["risk"]) == ("Final", "/Open/Final", 0)
    assert {p["email"] for p in after["permissions"]} == {ME, "kim@friend.example"}
    assert after["checked_at"] >= before["checked_at"]
    assert api.get("/api/files/flyer").json()["permissions"][0]["source_id"] == "open"  # The rest is untouched.

    def needs_full():
        with sqlite3.connect(config.db_path("me")) as conn:
            return conn.execute("SELECT needs_full_sync FROM sync_state").fetchone()[0]
    assert api.post("/api/files/plans/refresh").status_code == 200 and not needs_full()
    drive.files[1] = item("plans", "Plans", parent="team", folder=True, permissions=(OWNER,))
    assert api.post("/api/files/plans/refresh").status_code == 200 and needs_full()  # What's inside may have changed too.

    reads = drive.reads
    assert api.post("/api/files/unknown/refresh").status_code == 404 and drive.reads == reads
    with sqlite3.connect(config.db_path("me")) as conn:
        conn.execute("UPDATE files SET id = 'gone' WHERE id = 'diary'")
    response = api.post("/api/files/gone/refresh")
    assert response.status_code == 404 and "Update" in response.json()["detail"]
    assert api.get("/api/files/gone").status_code == 200  # Left for the next sync to report.
    drive.files[position]["trashed"] = True
    assert "trash" in api.post("/api/files/draft/refresh").json()["detail"]

    def expired(file_id):
        raise ReauthRequired("Sign in again.")
    drive.file_details = expired
    assert api.post("/api/files/flyer/refresh").status_code == 409


def test_a_refresh_waits_its_turn(api):
    runner = api.app.state.tasks
    runner._latest["me"] = "busy"
    runner._tasks["busy"] = tasks.Task("job", "me", id="busy")
    assert api.post("/api/files/draft/refresh").status_code == 409


def test_addresses_one_letter_off_are_flagged(api, drive, monkeypatch):
    monkeypatch.setattr(lookup, "DOTS_IGNORED", {"mail.example"})
    mine, theirs = ME, "robin.lane@home.example"
    local, _, domain = mine.partition("@")
    near_me = f"{mine}s"  # The domain has one letter too many.
    robin = {**user(theirs), "displayName": "Robin Lane"}
    drive.files += [item("a", "Notes", permissions=(OWNER, robin, user(near_me))),
                    item("b", "List", permissions=(OWNER, {**user("robin.lan@home.example"), "displayName": "Robin Lane"}, user("robni.lane@home.example"))),
                    item("c", "Far", permissions=(OWNER, user("robin.lake.b@home.example"), user("rubin.lane@else.example"))),
                    item("d", "Mail", permissions=(OWNER, user("pat.moss@mail.example"), user("patmoss@mail.example")))]
    finish(api, api.post("/api/sync/full").json()["sync_id"])

    def flagged():
        return {entry["value"]: entry["near"]["email"] for entry in api.get("/api/people/near-misses").json()}
    assert flagged() == {near_me: mine}  # Robin isn't trusted yet.
    for email in (theirs, "pat.moss@mail.example"):
        assert api.put("/api/trusted", json={"match_type": "email", "value": email, "level": "mostly"}).status_code in (200, 201, 204)
    assert flagged() == {near_me: mine, "robin.lan@home.example": theirs, "robni.lane@home.example": theirs}  # Gmail ignores dots.

    people = {p["value"]: p for p in api.get("/api/people", params={"limit": 200}).json()["items"]}
    assert people[near_me]["near_miss"]["mine"] and people["robin.lan@home.example"]["near_miss"]["email"] == theirs
    assert people[theirs]["near_miss"] is None and people[theirs]["suggested"] == []
    likely = {p["value"]: p for p in api.get("/api/people/alike", params={"email": theirs}).json()}
    assert likely["robin.lan@home.example"]["typo"] and not likely["robin.lan@home.example"]["likely"]
    assert api.get("/api/people/suggest", params={"q": "robin.lan@home"}).json()[0]["near_miss"]

    known = {"email": "robni.lane@home.example", "other": theirs}
    assert api.post("/api/people/not-same", json=known).status_code == 204
    assert api.post("/api/people/links", json={"email": theirs, "other": "robin.lan@home.example"}).status_code == 204
    assert flagged() == {near_me: mine}
    assert api.delete("/api/people/not-same", params=known).status_code == 204
    assert "robni.lane@home.example" in flagged()
    assert api.put("/api/trusted", json={"match_type": "email", "value": near_me, "level": "uncertain"}).status_code in (200, 201, 204)
    assert near_me not in flagged()


def test_lists_show_how_the_owner_gets_in(api, drive):
    me = {**user(ME, "writer"), "id": "p-me"}
    lee = {"ownedByMe": False, "owners": [{"emailAddress": "lee@other.example"}]}
    drive.files += [item("n", "Named", parent=None, permissions=(me, SAM), **lee), item("l", "Linked", parent=None, permissions=(LINK_EDIT, SAM), **lee),
                    item("v", "Viewed", parent=None, permissions=(ANYONE, SAM), capabilities={"canShare": False}, **lee)]
    finish(api, api.post("/api/sync/full").json()["sync_id"])
    rows = api.get("/api/shares", params={"email": "sam@partner.example"}).json()["items"]
    assert {row["name"]: tuple(row["my_access"].values()) for row in rows} == {
        "Team": ("owner", "name", False), "Named": ("writer", "name", False), "Linked": ("writer", "anyone", True), "Viewed": ("reader", "anyone", False)}
    assert api.get("/api/files/l").json()["my_access"]["can_add"]
    # Who is added can't be chosen.
    assert api.post("/api/jobs/plan", json={"action": "add_me", "file_ids": ["l"], "emails": ["x@y.example"]}).status_code == 409
    assert api.post("/api/jobs/plan", json={"action": "add_me", "file_ids": ["l"]}).json()["total"] == 1


def test_trust_survives_the_upgrade_that_adds_a_level(home, keychain):  # noqa: F811
    import sqlite3
    path = config.db_path("older")
    path.parent.mkdir(parents=True)
    old = sqlite3.connect(path)
    for script in db.MIGRATIONS[:14]:
        for statement in script.split(";"):
            if statement.strip():
                old.execute(statement)
    old.execute("PRAGMA user_version = 14")
    old.execute("INSERT INTO trusted_identities (id, match_type, value, label, notes, created_at, level) VALUES (7, 'email', 'a@x.example', 'trusted_external', 'n', ?, 'mostly')", (NOW,))
    old.commit()
    old.close()
    new = db.connect(path)
    assert tuple(new.execute("SELECT id, match_type, value, label, notes, level FROM trusted_identities").fetchone()) == (7, "email", "a@x.example", "trusted_external", "n", "mostly")
    new.execute("UPDATE trusted_identities SET level = 'untrusted'")
    new.close()


def test_a_preview_says_what_it_is_waiting_for(api, monkeypatch):
    runner, go, inside = api.app.state.tasks, threading.Event(), threading.Event()

    def slow(slug, mode, progress):
        progress("files read", 1500)
        inside.set()
        go.wait(10)
        return sync.SyncResult(0, 0, 0, 0, False, 0)
    monkeypatch.setattr(tasks, "run_sync", slow)
    body = {"action": "remove", "emails": ["sam@partner.example"]}
    for mode, automatic, said in (("full", False, "A full sync is running, with 1,500 files read so far."),
                                  ("incremental", True, "The daily sync, which starts by itself, is running, with 1,500 files read so far.")):
        go.clear()
        inside.clear()
        task = runner.start_sync("me", mode, automatic=automatic)
        assert inside.wait(5)
        started = time.monotonic()
        answer = api.post("/api/jobs/plan", json=body)
        assert (answer.status_code, answer.json()["busy"]) == (409, said) and time.monotonic() - started < 2
        assert api.post("/api/sync/full").json()["busy"] == said
        go.set()
        while task.status == "running":
            time.sleep(0.01)
    assert api.post("/api/jobs/plan", json=body).status_code == 201


def test_the_preview_before_the_newest_is_kept(api):
    first, second, third = (api.post("/api/jobs/plan", json={"action": "remove", "emails": ["sam@partner.example"]}).json()["id"] for _ in range(3))
    assert [api.get(f"/api/jobs/{job}").status_code for job in (first, second, third)] == [404, 200, 200]


def test_finished_with_is_only_a_note(api, drive):
    files = api.get("/api/files").json()["items"]
    one = files[0]["id"]
    assert api.post("/api/finished", json={"ids": [one, "nowhere"], "finished": True}).status_code == 404
    assert api.get("/api/finished").json() == {"items": [], "gone": []}
    assert api.post("/api/finished", json={"ids": [one], "finished": True}).status_code == 204
    assert [row["id"] for row in api.get("/api/finished").json()["items"]] == [one]
    assert one in {row["id"] for row in api.get("/api/files", params={"search": "is:finished"}).json()["items"]}
    assert api.post("/api/marks", json={"ids": [one]}).json()[one]["finished"] == "self"
    assert api.post("/api/finished", json={"ids": [one], "finished": False}).status_code == 204
    assert api.get("/api/finished").json()["items"] == []


def test_a_preview_asks_drive_when_the_sync_cannot_tell_where_access_starts(api, drive):
    drive.files.append(item("loose", "Loose", parent=None, permissions=(OWNER, user("sam@partner.example", "writer"))))
    finish(api, api.post("/api/sync/full").json()["sync_id"])
    drive.permissions["loose"] = [OWNER, {**user("sam@partner.example", "writer"), "permissionDetails": [{"role": "writer", "inherited": True}]}]
    shown = api.post("/api/jobs/plan", json={"action": "remove", "emails": ["sam@partner.example"], "file_ids": ["loose"]}).json()
    assert shown["total"] == 0 and [one["reason"] for one in shown["skipped"]] == ["held_above"]


def test_moving_a_shared_loose_file_asks_drive_where_its_people_come_from(api, drive, monkeypatch):
    sam = user("sam@partner.example", "writer")
    drive.files.append(item("loose", "Loose", parent=None, permissions=(OWNER, sam)))
    finish(api, api.post("/api/sync/full").json()["sync_id"])
    body = {"action": "move", "file_ids": ["loose"], "to_new": "Club"}
    drive.permissions["loose"] = [OWNER, {**sam, "permissionDetails": [{"role": "writer", "inherited": False}]}]
    [place] = api.post("/api/jobs/plan", json=body).json()["places"]
    assert [one["email"] for one in place["move"]["keeps"]] == ["sam@partner.example"] and not place["move"].get("ending")
    for answer in ([OWNER, sam], [OWNER, {**sam, "permissionDetails": [{"role": "writer", "inherited": True}]}], sync.DriveError("Drive could not be reached.")):
        drive.permissions["loose"] = answer
        assert [one["reason"] for one in api.post("/api/jobs/plan", json=body).json()["skipped"]] == ["maybe_hidden"]


def test_a_group_asks_drive_only_about_files_others_can_open(api, drive, monkeypatch):
    drive.files += [item("loose", "Loose", parent=None, permissions=(OWNER, user("sam@partner.example", "writer"))), item("alone", "Alone", parent=None, permissions=(OWNER,))]
    finish(api, api.post("/api/sync/full").json()["sync_id"])
    drive.permissions["loose"] = [OWNER, {**user("sam@partner.example", "writer"), "permissionDetails": [{"role": "writer", "inherited": True}]}]
    body = {"action": "file_group", "file_ids": ["loose", "alone"], "to_new": "2018-07-01 Club"}
    assert [one["reason"] for one in api.post("/api/jobs/plan", json=body).json()["skipped"]] == ["maybe_hidden"]
    monkeypatch.setattr(remediation, "LOOK_MOVES", 1)
    shown = api.post("/api/jobs/plan", json={**body, "end_hidden": True}).json()
    assert shown["total"] == 2 and {place["file_id"]: bool(place["move"].get("ending")) for place in shown["places"]} == {"loose": True, "alone": False}
    monkeypatch.setattr(remediation, "LOOK_MOVES", 0)
    assert "others can open" in str(api.post("/api/jobs/plan", json={**body, "end_hidden": True}).json()).replace("other people", "others")
