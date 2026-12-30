"""Requests between two accounts. Both, and everything in them, are made up."""

import base64
import json
from contextlib import closing

import pytest

from app import asks, backup, config, db, remediation
from app.asks import AskError, Item
from app.remediation import Request
from fake_drive import SharingDrive
from test_api import api, drive  # noqa: F401
from test_remediation import KIM, LEE, SAM, run
from test_sync import ANYONE, ME, NOW, conn, full, home, keychain, user  # noqa: F401

MINE = {**user(ME, "writer"), "id": "p-me-too"}


def leaf(theirs):
    """The same three things of Lee's, seen by me, or by Lee."""
    owner = None if theirs else LEE
    fake = SharingDrive(email=LEE if theirs else ME)
    fake.add("album", ANYONE, SAM, folder=True, name="Album", owner=owner, **({} if theirs else {"parent": None}))
    fake.add("list", SAM, KIM, name="List", owner=owner, **({} if theirs else {"parent": None}))
    fake.add("mine", ANYONE, name="Mine", owner=ME if theirs else None, **({"parent": None} if theirs else {}))
    return fake


@pytest.fixture
def me(conn):  # noqa: F811
    full(conn, client=leaf(False))
    return conn


@pytest.fixture
def lee_drive():
    return leaf(True)


@pytest.fixture
def lee(home, lee_drive):  # noqa: F811
    with closing(db.connect(config.db_path("lee"))) as conn:  # noqa: F811
        db.bind_account(conn, LEE, NOW)
        full(conn, client=lee_drive)
        yield conn


WISHES = [Item(file_id="album", wish="close"), Item(file_id="list", wish="view", who="sam@partner.example"), Item(file_id="list", wish="remove", who="kim@friend.example")]


def ask(me, items=WISHES, note="Could you look at these?"):  # noqa: F811
    made = asks.create(me, LEE, note, items)
    return made["id"], asks.save(me, made["id"])


def states(conn, ask_id):  # noqa: F811
    return [item["state"] for item in next(one for one in asks.everything(conn) if one["id"] == ask_id)["items"]]


def sealed(me, code=None, **changes):
    """A request someone put together themselves, with a code that works."""
    code, made = code or backup.new_code(asks.CODE_BYTES), asks.create(me, LEE, "", WISHES)
    row = me.execute("SELECT * FROM asks WHERE id = ?", (made["id"],)).fetchone()
    sheet = {"id": row["id"], "sender": ME, "owner": LEE, "note": "", "made_at": row["made_at"], "answer_key": row["answer_key"],
             "items": [{"file_id": "album", "name": "Album", "wish": "close", "who": None}], **changes}
    nonce = b"n" * 12
    return asks.REQUEST + nonce + backup.code_cipher(backup.read_code(code, asks.CODE_BYTES), b"drive-auditor request").encrypt(nonce, json.dumps(sheet).encode(), asks.REQUEST), code


def test_the_choices_are_only_for_what_others_own(me):
    found = {one["id"]: one for one in asks.options(me, ["album", "list", "mine", "gone"])}
    assert set(found) == {"album", "list"} and found["album"]["link"] == "reader" and found["list"]["link"] is None
    assert [one["email"] for one in found["list"]["people"]] == ["kim@friend.example", "sam@partner.example"] and found["album"]["owner"] == LEE


def test_a_request_goes_there_and_back(me, lee, lee_drive):
    ask_id, saved = ask(me)
    for secret in (b"Album", b"sam@", LEE.encode(), ME.encode(), b"Could you"):
        assert secret not in saved["data"]
    assert "Album" not in saved["file_name"] and LEE not in saved["file_name"]
    before = [tuple(row) for row in lee.execute("SELECT * FROM permissions")]
    opened = asks.open_file(lee, saved["data"], saved["code"].lower().replace("-", " "))
    assert opened["person"] == ME and opened["direction"] == "in" and opened["note"] == "Could you look at these?" and not opened["again"]
    assert [(item["name"], item["wish"], item["who"], item["state"]) for item in opened["items"]] == [
        ("Album", "close", None, "open"), ("List", "view", "sam@partner.example", "open"), ("List", "remove", "kim@friend.example", "open")]
    assert [tuple(row) for row in lee.execute("SELECT * FROM permissions")] == before and lee_drive.changed == []
    assert not lee.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]

    # Each fix is an ordinary change, with its own preview. Saying no is a note.
    run(lee, lee_drive, remediation.plan(lee, Request("remove", link=True, file_ids=["album"])))
    asks.decline(lee, ask_id, [2], True)
    assert states(lee, ask_id) == ["done", "open", "declined"]
    answer = asks.save(lee, ask_id, "Kim still needs it.")
    assert answer["code"] is None and b"Kim" not in answer["data"]
    back = asks.open_file(me, answer["data"], "")
    assert back["answer"] == "Kim still needs it." and [item["answer"] for item in back["items"]] == ["done", "open", "declined"]
    assert states(me, ask_id) == ["open", "open", "open"]  # My own copy of Drive hasn't seen it yet.
    asks.decline(lee, ask_id, [2], False)
    assert states(lee, ask_id) == ["done", "open", "open"]


def test_opening_it_again_changes_nothing(me, lee):
    ask_id, saved = ask(me)
    asks.open_file(lee, saved["data"], saved["code"])
    asks.decline(lee, ask_id, [0], True)
    again = asks.save(me, ask_id)
    assert again["code"] != saved["code"] and asks.open_file(lee, again["data"], again["code"])["again"]
    assert states(lee, ask_id)[0] == "declined"
    asks.remove(lee, ask_id)
    assert asks.everything(lee) == [] and not lee.execute("SELECT COUNT(*) FROM ask_items").fetchone()[0]


def test_wrong_codes_accounts_and_damage_are_refused(me, lee, home):  # noqa: F811
    ask_id, saved = ask(me)
    data, code = saved["data"], saved["code"]
    broken = data[:-1] + bytes([data[-1] ^ 1])
    for conn, given, key, why in (  # noqa: F811
            (lee, data, "", "complete code"), (lee, data, backup.new_code(asks.CODE_BYTES), "doesn't open"), (lee, broken, code, "doesn't open"),
            (me, data, code, "Switch accounts"), (lee, b"hello", code, "isn't a request"), (lee, asks.REQUEST, code, "doesn't open"),
            (lee, asks.REQUEST + b"x" * asks.MOST_BYTES, code, "too large"), (lee, asks.ANSWER + b"x" * 50, "", "isn't here")):
        with pytest.raises(AskError, match=why):
            asks.open_file(conn, given, key)
    assert asks.everything(lee) == []
    asks.open_file(lee, data, code)
    answer = asks.save(lee, ask_id)["data"]
    with pytest.raises(AskError, match="damaged"):
        asks.open_file(me, answer[:-1] + bytes([answer[-1] ^ 1]), "")


@pytest.mark.parametrize("changes", [
    {"items": []}, {"approved": True}, {"items": [{"file_id": "album", "wish": "delete", "name": ""}]}, {"items": [{"file_id": "a' OR 1", "wish": "close", "name": ""}]},
    {"items": [{"file_id": "album", "wish": "close", "name": "", "confirm": True}]}, {"items": [{"file_id": "album", "wish": "remove", "name": ""}]},
    {"items": [{"file_id": "album", "wish": "close", "who": "sam@partner.example", "name": ""}]}, {"items": [{"file_id": "album", "wish": "remove", "who": LEE, "name": ""}]},
    {"items": [{"file_id": "album", "wish": "close", "name": ""}] * (asks.MOST_ITEMS + 1)}, {"note": "x" * 2001}, {"id": "../../x"}, {"sender": "nobody"},
    {"sender": "me\u202e@example.com"}, {"items": [{"file_id": "album", "wish": "remove", "who": "sam\u200b@partner.example", "name": ""}]},
    {"made_at": "2026-99-99T00:00:00Z"}, {"made_at": "2999-01-01T00:00:00Z"}, {"made_at": "2026-01-01T00:00:00"}, {"made_at": "0001-01-01T00:00:00+23:00"}])
def test_a_made_up_request_can_only_ask_for_known_fixes(me, lee, changes):
    data, code = sealed(me, **changes)
    with pytest.raises(AskError):
        asks.open_file(lee, data, code)
    assert asks.everything(lee) == []


def test_times_are_kept_in_one_form(me, lee):
    data, code = sealed(me, made_at="2026-01-02T03:04:05-05:00")
    assert asks.open_file(lee, data, code)["made_at"] == "2026-01-02T08:04:05+00:00"


def test_what_someone_doesnt_own_is_marked_and_hidden_characters_go(me, lee):
    data, code = sealed(me, note="Hi\u202e there\nLee", items=[{"file_id": "mine", "name": "Trick", "wish": "close"}, {"file_id": "nowhere", "name": "Pay\u202eslip", "wish": "close"}])
    opened = asks.open_file(lee, data, code)
    assert opened["note"] == "Hi there\nLee"
    assert [(item["state"], item["name"], item["known"]) for item in opened["items"]] == [("not_yours", "Mine", True), ("missing", "Payslip", False)]


def test_only_what_the_person_owns_can_be_asked_about(me):
    for items in ([Item(file_id="mine", wish="close")], [Item(file_id="album", wish="remove", who="stranger@else.example")], [Item(file_id="album", wish="view")]):
        with pytest.raises(AskError):
            asks.create(me, LEE, "", items)
    with pytest.raises(AskError):
        asks.create(me, "sam@partner.example", "", [Item(file_id="album", wish="close")])
    with pytest.raises(AskError):
        asks.decline(me, asks.create(me, LEE, "", WISHES)["id"], [0], True)


def test_through_the_page(api):  # noqa: F811
    listed = api.post("/api/asks/options", json={"ids": ["theirs", "diary"]}).json()
    assert [one["id"] for one in listed] == ["theirs"]
    assert api.post("/api/asks", json={"owner": LEE, "items": [{"file_id": "theirs", "wish": "close"}]}).status_code == 201
    [made] = api.get("/api/asks").json()
    saved = api.post(f"/api/asks/{made['id']}/file", json={}).json()
    assert base64.b64decode(saved["data"]).startswith(asks.REQUEST) and "answer_key" not in made
    refused = api.post("/api/asks/open", json={"data": saved["data"], "code": saved["code"]})
    assert refused.status_code == 409 and "Switch accounts" in refused.json()["detail"]
    assert api.post("/api/asks/open", json={"data": "%%%"}).status_code == 409
    assert api.delete(f"/api/asks/{made['id']}").status_code == 204 and api.get("/api/asks").json() == []
