"""The Dropbox check. Dropbox and the Keychain are replaced, and all data is made up."""

import json
import re
import sqlite3
import stat
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from app import config, dropbox_check, dropbox_client, tasks
from app.dropbox_client import DropboxClient, DropboxError, DropboxSignIn
from fake_dropbox import Answer, FakeDropbox, error, link
from test_api import api, connected, drive  # noqa: F401
from test_sync import home, keychain  # noqa: F401


@pytest.fixture
def dropbox(monkeypatch):
    fake = FakeDropbox()
    monkeypatch.setattr(dropbox_client, "_send", fake.send)
    monkeypatch.setattr(dropbox_client.time, "sleep", lambda seconds: None)
    return fake


def start(api):  # noqa: F811
    assert api.put("/api/dropbox/app", json={"app_key": " aaaaaaaaaaaaaaa "}).status_code == 200
    answer = api.get("/api/dropbox/sign-in", follow_redirects=False)
    assert answer.status_code == 303
    return parse_qs(urlsplit(answer.headers["location"]).query)


@pytest.fixture
def linked(api, dropbox):  # noqa: F811
    asked = start(api)
    assert "for reading only" in api.get("/dropbox/done", params={"state": asked["state"][0], "code": "one-time"}).text
    return api.get("/api/dropbox").json()["accounts"][0]["slug"]


def check(api, account, every_item=False):  # noqa: F811
    task = api.post(f"/api/dropbox/{account}/check", json={"every_item": every_item}).json()["task_id"]
    events = api.get(f"/api/sync/{task}/stream").text.strip().split("\n\n")
    return json.loads(events[-1].removeprefix("data: "))


def found(api, account, **params):  # noqa: F811
    answer = api.get(f"/api/dropbox/{account}/places", params=params)
    assert answer.status_code == 200, answer.text
    return {place["name"]: place for place in answer.json()["items"]}


# Only reading

def test_only_reading_requests_can_be_sent(dropbox):
    client = DropboxClient({"app_key": "k", "refresh_token": "r"})
    for route in ("sharing/get_shared_link_file", "files/download", "sharing/revoke_shared_link", "sharing/remove_folder_member", "files/export", "files/get_temporary_link"):
        with pytest.raises(ValueError):
            client._read(route, {})
    assert dropbox.asked == [] and dropbox.tokens == []
    assert all(re.fullmatch(r"users/get_current_account|(files|sharing)/list_\w+(/continue)?", route) for route in dropbox_client.READS)


def test_no_code_names_a_dropbox_download_or_change():
    """Contents come from another Dropbox host, which must never appear, and only one module may talk to Dropbox at all."""
    for path in Path(dropbox_client.__file__).parent.rglob("*.py"):
        code = path.read_text(encoding="utf-8")
        assert "content.dropboxapi" not in code and "get_shared_link_file" not in code, path.name
        if path.name != "dropbox_client.py":
            assert "api.dropboxapi" not in code and "import requests" not in code, path.name


# Signing in

def test_sign_in_asks_for_reading_and_keeps_it_in_the_keychain(api, dropbox, keychain):  # noqa: F811
    asked = start(api)
    assert asked["scope"] == ["account_info.read files.metadata.read sharing.read"] and asked["token_access_type"] == ["offline"]
    assert asked["redirect_uri"] == ["http://localhost:8765/dropbox/done"] and asked["code_challenge_method"] == ["S256"]
    state = asked["state"][0]
    done = api.get("/dropbox/done", params={"state": state, "code": "one-time"})
    assert done.status_code == 200
    sent = dropbox.tokens[0]
    assert sent["code_verifier"] and "client_secret" not in sent
    account = api.get("/api/dropbox").json()["accounts"][0]
    assert account["email"] == "me@example.com" and account["signed_in"] and account["summary"]["checked_at"] is None
    assert "lasting" in "".join(keychain.values())
    for path in (config.home() / "dropbox").rglob("*"):
        assert stat.S_IMODE(path.stat().st_mode) == (0o700 if path.is_dir() else 0o600)
        assert path.is_dir() or b"lasting" not in path.read_bytes()
    assert "lasting" not in api.get("/api/dropbox").text
    assert api.get("/dropbox/done", params={"state": state, "code": "again"}).status_code == 403  # Works once.


def test_a_return_nobody_started_is_refused(api, dropbox):  # noqa: F811
    assert api.get("/dropbox/done", params={"state": "guess", "code": "x"}).status_code == 403
    assert api.get("/dropbox/done").status_code == 403
    state = start(api)["state"][0]
    assert "nothing was saved" in api.get("/dropbox/done", params={"state": state, "error": "access_denied"}).text
    assert dropbox.tokens == [] and api.get("/api/dropbox").json()["accounts"] == []


def test_a_sign_in_soon_ends(monkeypatch):
    waiting = dropbox_client.SignIns()
    state = parse_qs(urlsplit(waiting.begin("key")).query)["state"][0]
    later = dropbox_client.time.monotonic() + dropbox_client.SIGN_IN_SECONDS + 1
    monkeypatch.setattr(dropbox_client.time, "monotonic", lambda: later)
    assert waiting.take(state) is None


@pytest.mark.parametrize("scope, words", [("account_info.read files.metadata.read", "sharing.read"), (f"{' '.join(dropbox_client.SCOPES)} sharing.write", "more access than reading")])
def test_the_wrong_permissions_save_nothing(api, dropbox, keychain, scope, words):  # noqa: F811
    dropbox.scope = scope
    answer = api.get("/dropbox/done", params={"state": start(api)["state"][0], "code": "x"})
    assert answer.status_code == 400 and words in answer.text
    assert "lasting" not in "".join(keychain.values()) and api.get("/api/dropbox").json()["accounts"] == []


def test_the_page_needs_its_key_and_a_real_app_key(api, dropbox):  # noqa: F811
    assert api.put("/api/dropbox/app", json={"app_key": "not a key!"}).status_code == 422
    assert api.get("/api/dropbox/sign-in", follow_redirects=False).status_code == 409
    api.cookies.clear()
    assert api.get("/api/dropbox").status_code == 401 and api.get("/api/dropbox/sign-in", follow_redirects=False).status_code == 401


# What it finds

def test_everything_shared_is_listed_worst_first(api, dropbox, linked):  # noqa: F811
    assert check(api, linked)["status"] == "completed"
    names = list(found(api, linked))
    assert names[0] == "Club" and set(names) == {"Club", "Tax return.pdf", "Trips", "Rota.txt", "Map.pdf", "Theirs", "Never opened", "Quote.pdf"}
    places = found(api, linked)
    club = places["Club"]
    assert club["reasons"] == ["link_edit", "unmarked_editor"] and club["score"] == 70 and club["inside"] == 2
    assert club["links"][0]["left_out"] and club["mine"]
    assert {(person["kind"], person["email"] or person["name"], person["access"]) for person in club["people"] if not person["me"]} == {
        ("user", "sam@partner.example", "editor"), ("group", "Coaches", "viewer"), ("invited", "new@friend.example", "editor")}
    assert places["Tax return.pdf"]["reasons"] == ["link_view", "private_name"] and places["Tax return.pdf"]["score"] == 45
    assert places["Trips"]["reasons"] == ["link_password"] and places["Rota.txt"]["score"] == 0
    assert not places["Theirs"]["people_known"] and not places["Theirs"]["mine"] and places["Theirs"]["owners"] == ["Lee"]
    assert places["Never opened"]["path"] is None and places["Quote.pdf"]["my_access"] == "viewer"
    assert set(found(api, linked, kind="open")) == {"Club", "Tax return.pdf", "Trips"}
    assert set(found(api, linked, kind="mine")) == {"Club", "Map.pdf"}
    assert set(found(api, linked, kind="theirs")) == {"Theirs", "Never opened", "Quote.pdf"}
    assert set(found(api, linked, search="sam club")) == {"Club"} and set(found(api, linked, who="sam@partner.example")) == {"Club", "Map.pdf"}


def test_the_page_says_what_was_missed_and_checked(api, dropbox, linked):  # noqa: F811
    check(api, linked)
    totals = api.get("/api/dropbox").json()["accounts"][0]["summary"]
    assert totals["left_out"] == 1 and totals["listed"] == 3 and totals["asked"] == totals["to_ask"] == 4
    assert (totals["files"], totals["folders"], totals["open"], totals["open_edit"], totals["hidden"]) == (4, 3, 3, 1, 2)
    dropbox.hidden_links.append(link(7, "Bank statement.pdf", path="/Bank statement.pdf", edit=True))
    check(api, linked)
    assert "Bank statement.pdf" not in found(api, linked)
    check(api, linked, every_item=True)
    assert found(api, linked)["Bank statement.pdf"]["score"] == 75
    totals = api.get("/api/dropbox").json()["accounts"][0]["summary"]
    assert totals["asked"] == 7 and totals["every_item"] and totals["left_out"] == 2


def test_fingerprints_are_kept_for_matching_with_drive_later(api, dropbox, linked):  # noqa: F811
    check(api, linked)
    conn = sqlite3.connect(config.home() / "dropbox" / linked / "dropbox.db")
    assert conn.execute("SELECT content_hash FROM items WHERE name = 'Rota.txt'").fetchone()[0] == "ab" * 32
    conn.close()


def test_trust_levels_come_from_the_google_account_on_screen(api, dropbox, linked):  # noqa: F811
    assert api.put("/api/trusted", json={"match_type": "email", "value": "sam@partner.example", "level": "untrusted"}).status_code == 200
    check(api, linked)
    places = found(api, linked)
    assert "untrusted" in places["Map.pdf"]["reasons"] and places["Map.pdf"]["score"] == 30
    people = api.get(f"/api/dropbox/{linked}/people").json()["items"]
    assert people[0]["email"] == "sam@partner.example" and (people[0]["places"], people[0]["can_edit"], people[0]["on_mine"]) == (2, 1, 2)
    assert "me@example.com" not in {person["email"] for person in people}
    raw = (config.home() / "dropbox" / linked / "dropbox.db").read_bytes()
    assert b"untrusted" not in raw


@pytest.mark.parametrize("permissions, audience, password", [
    ({"resolved_visibility": {".tag": "public"}}, "public", False), ({"resolved_visibility": {".tag": "password"}}, "public", True),
    ({"resolved_visibility": {".tag": "team_and_password"}}, "team", True), ({"effective_audience": {".tag": "public_logged_in_only"}}, "signed_in", False),
    ({"effective_audience": {".tag": "something_new"}}, "unknown", False), ({}, "unknown", False), ({"resolved_visibility": {".tag": "only_you"}}, "members", False)])
def test_who_a_link_lets_in(permissions, audience, password):
    row = dropbox_check._link({"url": "u", "name": "n", ".tag": "file", "link_permissions": permissions})
    assert (row[5], row[6]) == (audience, password)


def test_an_ended_link_is_not_open(api, dropbox, linked):  # noqa: F811
    dropbox.links = [link(7, "Bank statement.pdf", path="/Bank statement.pdf", expires="2020-01-01T00:00:00Z")]
    dropbox.hidden_links = []
    check(api, linked)
    place = found(api, linked)["Bank statement.pdf"]
    assert place["links"][0]["ended"] and place["score"] == 0 and found(api, linked, kind="open") == {}


# When something goes wrong

def test_a_failed_check_keeps_the_last_list(api, dropbox, linked):  # noqa: F811
    check(api, linked)
    before = found(api, linked)
    dropbox.files = None
    assert check(api, linked)["status"] == "failed"
    assert found(api, linked) == before


def test_another_account_is_never_mixed_in(api, dropbox, linked):  # noqa: F811
    dropbox.account["account_id"] = "dbid:other"
    task = check(api, linked)
    assert task["status"] == "failed" and "different Dropbox account" in task["message"] and found(api, linked) == {}


def test_two_accounts_have_their_own_lists(api, dropbox, linked):  # noqa: F811
    check(api, linked)
    dropbox.account = {**dropbox.account, "account_id": "dbid:two", "email": "two@example.com"}
    api.get("/dropbox/done", params={"state": start(api)["state"][0], "code": "x"})
    slugs = {account["email"]: account["slug"] for account in api.get("/api/dropbox").json()["accounts"]}
    assert len(slugs) == 2 and found(api, slugs["two@example.com"]) == {} and found(api, linked)


def test_stopping_keeps_what_was_read(dropbox, home, keychain):  # noqa: F811
    account = dropbox_check.add_account("key", "verifier", "code")["slug"]
    asked = []
    result = dropbox_check.run(account, True, lambda stage, count, total: asked.append(stage), lambda: "things checked for links" in asked)
    conn = dropbox_check.connect(account)
    totals = dropbox_check.summary(conn, dropbox_check.places(conn, "me@example.com", {}))
    conn.close()
    assert result == {"stopped": True} and totals["asked"] == 1 and totals["to_ask"] == 7 and totals["listed"] == 3


def test_waits_when_dropbox_asks_and_renews_an_ended_token(dropbox):
    client = DropboxClient({"app_key": "k", "refresh_token": "r"})
    client.account()
    dropbox.answers = [Answer({}, 429, {"Retry-After": "2"}), Answer({}, 500), error("expired_access_token/", 401)]
    assert client.account()["account_id"] == "dbid:me" and len(dropbox.tokens) == 2
    assert dropbox.tokens[1] == {"grant_type": "refresh_token", "refresh_token": "r", "client_id": "k"}
    dropbox.answers = [error("missing_scope/", 401)]
    with pytest.raises(DropboxSignIn):
        client.account()
    dropbox.answers = [Answer({}, 503)] * 6
    with pytest.raises(DropboxError):
        client.account()


def test_an_ended_sign_in_asks_for_a_new_one(api, dropbox, linked, monkeypatch):  # noqa: F811
    dropbox.answers = [Answer({"error": "invalid_grant"}, 400)]
    task = check(api, linked)
    assert task["needs_sign_in"] and "Dropbox" in task["message"]
    assert not api.get("/api/dropbox").json()["accounts"][0]["signed_in"]


def test_disconnecting_removes_the_list_and_sign_in(api, dropbox, linked, keychain):  # noqa: F811
    check(api, linked)
    asked = len(dropbox.asked)
    assert api.delete(f"/api/dropbox/{linked}").status_code == 200
    assert "lasting" not in "".join(keychain.values()) and not (config.home() / "dropbox" / linked).exists()
    assert api.get("/api/dropbox").json()["accounts"] == [] and len(dropbox.asked) == asked
    assert api.get(f"/api/dropbox/{linked}/places").status_code == 409 and api.get("/api/dropbox/..%2Fprofiles/places").status_code in (400, 404)


# A sync whose last step fails

def test_a_finished_sync_is_not_reported_as_failed(api, drive, monkeypatch):  # noqa: F811
    def fail(*rest):
        raise TypeError("no")
    monkeypatch.setattr(tasks.remediation, "settle", fail)
    task = api.post("/api/sync/full").json()["sync_id"]
    assert '"completed"' in api.get(f"/api/sync/{task}/stream").text.strip().split("\n\n")[-1]
