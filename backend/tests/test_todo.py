"""The Priority To Do list finds problems and suggests fixes. It never changes Drive. Google Drive is always a stand-in."""

from datetime import datetime, timedelta, timezone

from app import deps, tasks, todo
from app.deps import writer
from test_remediation import LEE, MYSELF, SAM, api, drive, finish, ready  # noqa: F401
from test_sync import ANYONE, home, keychain, user  # noqa: F401

EDIT = {**ANYONE, "role": "writer"}


def look(api):  # noqa: F811
    return {entry["key"]: entry for entry in api.get("/api/todo").json()["entries"]}


def ids(entry, part="places"):
    return [place["id"] for place in entry[part]]


def fill(drive):  # noqa: F811
    drive.items.clear()
    drive.direct.clear()
    drive.add("papers", ANYONE, folder=True, name="Tax 2020")
    drive.add("return", parent="papers", name="Return.pdf")
    drive.add("scan", ANYONE, name="Passport scan")
    drive.add("plan", EDIT, name="Garden plan")
    drive.add("poster", ANYONE, name="Poster")
    drive.add("album", {**ANYONE, "id": "anyone", "allowFileDiscovery": True}, name="Album")
    drive.add("notes", SAM, name="Board notes")
    drive.add("recipes", SAM, name="Recipes")
    drive.add("theirs", ANYONE, parent=None, owner=LEE, name="Lee's poster")
    drive.add("locked", ANYONE, parent=None, owner=LEE, name="Bank rules", capabilities={"canShare": False})


def begin(api):  # noqa: F811
    ready(api)
    with writer("me") as conn:  # As if this were the account's first sync.
        conn.execute("DELETE FROM access_seen")
        conn.execute("DELETE FROM score_history")
    tasks.run_sync("me", "full")


def test_problems_are_grouped_worst_first(api, drive):  # noqa: F811
    fill(drive)
    begin(api)
    found = look(api)
    assert list(found) == ["edit", "private", "findable", "editors", "open"]
    assert ids(found["edit"]) == ["plan"] and ids(found["findable"]) == ["album"]
    assert ids(found["private"]) == ["papers", "scan"]  # The folder once, not its file.
    assert (found["private"]["files"], found["private"]["stuck"]) == (3, 0)
    assert ids(found["editors"]) == ["notes"]  # Editing a recipe is no problem.
    assert ids(found["open"]) == ["poster"] and found["open"]["choose"]  # Lee's own poster is Lee's choice.
    assert [entry["fix"]["approved"] for entry in found.values()] == [True, True, True, False, True]
    assert {entry["fresh"] for entry in found.values()} == {0}  # The first sync is where watching starts.
    brief = api.get("/api/todo", params={"brief": True}).json()["entries"]
    assert [entry["total"] for entry in brief] == [1, 2, 1, 1, 1] and "places" not in brief[0]
    assert drive.changed == []


def test_a_fix_covers_the_group_and_only_after_a_preview(api, drive):  # noqa: F811
    fill(drive)
    begin(api)
    planned = api.post("/api/jobs/plan", json={"action": "remove", "link": True, "file_ids": ids(look(api)["private"])}).json()
    assert planned["total"] == 3 and drive.changed == []
    finish(api, api.post(f"/api/jobs/{planned['id']}/execute", json={"total": 3}))
    assert "private" not in {key for key, entry in look(api).items() if entry["total"]}
    notes = look(api)["editors"]["places"][0]
    planned = api.post("/api/jobs/plan", json={"action": "change_role", "new_role": "reader", "emails": notes["emails"], "file_ids": ["notes"]}).json()
    finish(api, api.post(f"/api/jobs/{planned['id']}/execute", json={"total": 1}))
    assert "editors" not in look(api)
    tasks.run_sync("me", "full")
    assert drive.direct["recipes"][SAM["id"]]["role"] == "writer"


def test_a_sync_marks_what_is_new_and_brings_back_what_was_set_aside(api, drive):  # noqa: F811
    fill(drive)
    begin(api)
    assert api.put("/api/todo/aside", json={"key": "private", "items": ["papers", "scan"]}).status_code == 204
    private = look(api)["private"]
    assert private["total"] == 0 and sorted(ids(private, "aside")) == ["papers", "scan"]
    tasks.run_sync("me", "full")
    assert look(api)["private"]["total"] == 0  # Syncing again changes nothing by itself.

    with writer("me") as conn:  # As if it was set aside an hour ago.
        conn.execute("UPDATE todo_aside SET at = ?", ((datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(timespec="seconds"),))
    drive.add("new", parent="papers", name="Added today.pdf")  # Public only because of its folder.
    drive.direct["poster"]["anyoneWithLink"] = dict(EDIT)
    tasks.run_sync("me", "full")
    found = look(api)
    assert ids(found["private"]) == ["papers"] and found["private"]["fresh"] == 1 and ids(found["private"], "aside") == ["scan"]
    assert {place["id"]: place["fresh"] for place in found["edit"]["places"]} == {"poster": 1, "plan": 0}

    with writer("me") as conn:
        later = (datetime.now(timezone.utc) + timedelta(days=todo.FRESH_DAYS + 1)).isoformat(timespec="seconds")
        assert all(entry["fresh"] == 0 for entry in todo.find(conn, later))
    api.put("/api/todo/aside", json={"key": "private", "items": ["scan"], "aside": False})
    assert look(api)["private"]["total"] == 2


def test_an_unreadable_file_does_not_look_new_later(api, drive):  # noqa: F811
    fill(drive)
    begin(api)
    with writer("me") as conn:
        saved = conn.execute("SELECT * FROM permissions WHERE file_id = 'scan' AND role != 'owner'").fetchone()
        conn.execute("DELETE FROM permissions WHERE file_id = 'scan'")
        conn.execute("UPDATE files SET permissions_known = 0 WHERE id = 'scan'")
        todo.record(conn, "2030-01-01T00:00:00+00:00")
        conn.execute(f"INSERT INTO permissions VALUES ({', '.join('?' * len(saved))})", tuple(saved))
        conn.execute("UPDATE files SET permissions_known = 1 WHERE id = 'scan'")
        todo.record(conn, "2030-01-02T00:00:00+00:00")
        assert conn.execute("SELECT found_at FROM access_seen WHERE file_id = 'scan'").fetchone()[0] is None


def test_public_on_purpose_is_left_out_with_what_it_depends_on(api, drive):  # noqa: F811
    fill(drive)
    begin(api)
    api.post("/api/public-on-purpose", json={"ids": ["poster", "return"], "kept": True})
    found = look(api)
    assert "open" not in found
    assert ids(found["private"]) == ["scan"] and found["private"]["stuck"] == 1  # The folder can't be closed while its file must stay public.


def test_addresses_to_deal_with(api, drive):  # noqa: F811
    fill(drive)
    drive.add("wrong", user("sammi@partner.example"), user("sammy@partner.example"), user("robin@old.example"), name="Shared by mistake")
    drive.add("robins", parent=None, owner="robin@old.example", name="Robin's file")
    begin(api)
    api.put("/api/people/many", json={"match_type": "email", "values": ["sammy@partner.example"], "level": "trusted"})
    assert api.post("/api/old-accounts", json={"emails": ["robin@old.example"]}).status_code < 300
    found = look(api)
    assert ids(found["lookalike"]) == ["sammi@partner.example"] and found["lookalike"]["places"][0]["near"] == "sammy@partner.example"
    assert ids(found["old"]) == ["robin@old.example"] and found["old"]["to_copy"] == 1


def test_an_address_no_longer_used_is_listed_once(api, drive):  # noqa: F811
    fill(drive)
    begin(api)
    [person] = look(api)["editors"]["places"][0]["emails"]
    assert api.post("/api/old-accounts", json={"emails": [person]}).status_code < 300
    found = look(api)
    assert "editors" not in found and ids(found["old"]) == [person]


def test_suggested_fixes_are_approved_once_and_can_be_taken_back(api, drive):  # noqa: F811
    fill(drive)
    begin(api)
    for wanted in (True, False):
        assert api.put("/api/todo/fixes/view", json={"approved": wanted}).status_code == 204
        assert look(api)["editors"]["fix"]["approved"] is wanted
    assert api.put("/api/todo/fixes/delete-everything", json={"approved": True}).status_code == 404


def test_a_rule_watches_a_collection(api, drive):  # noqa: F811
    fill(drive)
    begin(api)
    made = api.post("/api/collections", json={"name": "Garden", "terms": ["garden", "poster", "recipes"], "match": "either"}).json()["id"]
    for rule in ("links", "editors", "links"):
        assert api.post("/api/todo/rules", json={"collection": made, "rule": rule}).status_code == 204
    assert api.post("/api/todo/rules", json={"collection": 99, "rule": "links"}).status_code == 404
    answer = api.get("/api/todo").json()
    assert [rule["title"] for rule in answer["rules"]] == ['Nothing in "Garden" should open by link', 'Only people you trust should edit "Garden"']
    found = {entry["key"]: entry for entry in answer["entries"]}
    links, editors = (found[f"rule-{rule['id']}"] for rule in answer["rules"])
    assert sorted(ids(links)) == ["plan", "poster"] and links["fix"]["approved"] and ids(editors) == ["recipes"]
    assert "edit" not in found and "open" not in found  # Each link is listed once.
    assert api.delete(f"/api/todo/rules/{answer['rules'][0]['id']}").status_code == 204
    assert ids(look(api)["edit"]) == ["plan"]
    api.delete(f"/api/collections/{made}")
    assert api.get("/api/todo").json()["rules"] == []


def test_a_search_marks_what_it_finds_and_hides_nothing(api, drive):  # noqa: F811
    fill(drive)
    begin(api)
    found = {entry["key"]: entry for entry in api.get("/api/todo", params={"search": "return"}).json()["entries"]}
    assert {place["id"]: (place["match"], place["inside"]) for place in found["private"]["places"]} == {"papers": (True, True), "scan": (False, False)}
    assert not any(place["match"] for place in found["edit"]["places"])
    found = {entry["key"]: entry for entry in api.get("/api/todo", params={"search": "partner.example"}).json()["entries"]}
    assert found["editors"]["places"][0]["match"]  # Found by who can edit it.


def others(api, **params):  # noqa: F811
    return {entry["key"]: entry for entry in api.get("/api/todo/shared", params=params).json()["entries"]}


def test_what_others_own_is_sorted_by_your_three_reasons(api, drive):  # noqa: F811
    fill(drive)
    kin, spouse = "kin@home.example", "spouse@home.example"
    drive.add("kin-tax", ANYONE, MYSELF, parent=None, owner=kin, name="Kin tax")
    drive.add("kin-fun", ANYONE, MYSELF, parent=None, owner=kin, name="Kin fun")
    drive.add("spouse-fun", ANYONE, parent=None, owner=spouse, name="Spouse fun")
    drive.add("only-me", MYSELF, parent=None, owner=LEE, folder=True, name="Quote")
    drive.add("in-it", parent="only-me", owner=LEE, name="Page")
    drive.add("two-of-us", MYSELF, SAM, parent=None, owner=LEE, name="Shared by three")
    drive.add("hidden", parent=None, owner=LEE, name="Hidden")
    drive.add("wiki", EDIT, parent=None, owner=LEE, name="Wiki")
    begin(api)
    with writer("me") as conn:  # Google doesn't show who else is on this one.
        conn.execute("UPDATE files SET permissions_known = 0 WHERE id = 'two-of-us'")
        conn.execute("DELETE FROM permissions WHERE file_id = 'two-of-us' AND permission_id = ?", (SAM["id"],))
    group = next(row for row in api.get("/api/groups").json() if row["name"] == "Family")
    assert group["family"]
    for email in (kin, spouse):
        api.put(f"/api/groups/{group['id']}/members", json={"match_type": "email", "value": email})
    api.put("/api/people/many", json={"match_type": "email", "values": [spouse], "level": "trusted"})
    found = others(api)
    assert {key: ids(entry) for key, entry in found.items()} == {
        "personal": ["kin-tax", "locked"], "family": ["kin-fun", "spouse-fun"], "direct": ["only-me"], "other": ["wiki"]}
    rows = {place["id"]: place for entry in found.values() for place in entry["places"]}
    assert (rows["locked"]["can_close"], rows["kin-tax"]["can_close"]) == (False, True)
    assert (rows["only-me"]["stay"], rows["spouse-fun"]["stay"], rows["only-me"]["files"]) == (None, "not_named", 2)
    assert rows["spouse-fun"]["household"] and not rows["kin-fun"]["household"]  # Nothing suggests copying or leaving a spouse's things.
    assert ids(others(api, case="family")["family"]) == ["kin-fun", "kin-tax", "spouse-fun"]  # Everything that fits it.
    assert [place["match"] for place in others(api, search="quote")["direct"]["places"]] == [True]
    assert not {place["id"] for entry in look(api).values() for place in entry["places"]} & set(rows)

    api.put("/api/todo/aside", json={"key": "alone", "items": ["wiki"]})
    drive.direct["wiki"][SAM["id"]] = dict(SAM)
    tasks.run_sync("me", "full")
    assert ids(others(api)["other"]) == [] and ids(others(api)["other"], "aside") == ["wiki"]  # For good, whatever changes.
    assert api.put(f"/api/groups/{group['id']}/family", json={"family": False}).status_code == 204
    assert "family" not in others(api) and drive.changed == []


def test_private_words_can_be_changed_on_the_page(api, drive):  # noqa: F811
    fill(drive)
    drive.add("regatta", ANYONE, name="Regatta 2020")
    begin(api)
    assert ids(look(api)["private"]) == ["papers", "scan"] and "regatta" in ids(look(api)["open"])
    words = {row["word"]: row for row in api.get("/api/private-words").json()["words"]}
    assert words["tax"]["count"] == 2 and words["passport"]["count"] == 1 and "regatta" not in words  # The folder and its file.

    assert api.put("/api/private-words", json={"word": "  Regatta ", "on": True}).status_code == 204
    assert "regatta" in ids(look(api)["private"]) and look(api)["private"]["fresh"] == 0
    assert {"word": "regatta", "added": True, "count": 1} in api.get("/api/private-words").json()["words"]
    assert api.put("/api/private-words", json={"word": "tax", "on": False}).status_code == 204
    assert sorted(ids(look(api)["private"])) == ["regatta", "scan"] and "papers" in ids(look(api)["open"])
    tasks.run_sync("me", "full")  # A sync keeps the choice.
    assert sorted(ids(look(api)["private"])) == ["regatta", "scan"] and api.get("/api/private-words").json()["removed"] == ["tax"]

    api.put("/api/private-words", json={"word": "regatta", "on": False})
    api.put("/api/private-words", json={"word": "tax", "on": True})
    assert ids(look(api)["private"]) == ["papers", "scan"]
    answer = api.get("/api/private-words").json()
    assert answer["removed"] == [] and "regatta" not in [row["word"] for row in answer["words"]]
    for wrong in ("", "a", "(tax", ".*", "x" * 61):
        assert api.put("/api/private-words", json={"word": wrong, "on": True}).status_code in (400, 422)
    assert drive.changed == []


def test_words_stay_the_same_while_a_sync_runs(api, drive):  # noqa: F811
    with writer("me"):
        assert api.put("/api/private-words", json={"word": "regatta", "on": True}).status_code == 409
    assert "regatta" not in [row["word"] for row in api.get("/api/private-words").json()["words"]]


def test_a_new_version_looks_again_without_a_sync(api, drive, monkeypatch):  # noqa: F811
    fill(drive)
    drive.add("cover", ANYONE, name="Life insurance")
    begin(api)
    with writer("me") as conn:  # As an earlier version left it.
        conn.execute("UPDATE files SET risk_reasons = '[\"anyone_reader\"]' WHERE id = 'cover'")
        conn.execute("UPDATE sync_state SET words_used = NULL")
    assert "cover" in ids(look(api)["open"])
    monkeypatch.setattr(deps, "_prepared", set())
    assert "cover" in ids(look(api)["private"])


# People you don't trust

EVERYONE_AT = {"id": "p-dom", "type": "domain", "role": "reader", "domain": "partner.example"}


def mark(api, value, level="untrusted", match_type="email"):  # noqa: F811
    assert api.put("/api/trusted", json={"match_type": match_type, "value": value, "level": level}).status_code == 200


def test_untrusted_people_are_listed_and_marking_changes_nothing(api, drive):  # noqa: F811
    fill(drive)
    sam = SAM["emailAddress"]
    drive.add("view", {**SAM, "role": "reader"}, name="Rota")
    drive.add("both", {**SAM, "role": "reader"}, ANYONE, name="Fete")
    begin(api)
    assert "untrusted" not in look(api) and ids(look(api)["editors"]) == ["notes"]
    mark(api, sam)
    found = look(api)
    assert list(found)[0] == "untrusted" and ids(found["untrusted"]) == [sam] and not found["untrusted"]["fix"]["approved"]
    assert found["untrusted"]["files"] == 4 and "editors" not in found  # Even just viewing counts, and nobody is listed twice.
    assert found["untrusted"]["places"][0]["ways"] == {"link": 1, "group": 0, "domain": 0}
    assert api.get("/api/files/view").json()["risk"] == 30 and api.get("/api/files/view").json()["reasons"] == ["untrusted_person"]
    assert {row["id"] for row in api.get("/api/files", params={"search": "is:untrusted"}).json()["items"]} == {"notes", "recipes", "view", "both"}
    person, = api.get("/api/people", params={"level": "untrusted"}).json()["items"]
    assert person["value"] == sam and person["ways"]["link"] == 1
    assert drive.changed == []

    planned = api.post("/api/jobs/plan", json={"action": "remove", "emails": [sam]}).json()
    fete = next(place for place in planned["places"] if place["file_id"] == "both")
    assert [one["type"] for one in fete["people"]] == ["anyone"]  # The preview says the link stays.
    finish(api, api.post(f"/api/jobs/{planned['id']}/execute", json={"total": planned["total"]}))
    assert "untrusted" not in look(api) and "both" in ids(look(api)["open"])


def test_an_untrusted_domain_and_the_people_in_it(api, drive):  # noqa: F811
    fill(drive)
    kim = user("kim@partner.example")
    drive.add("wide", dict(EVERYONE_AT), kim, name="Price list")
    begin(api)
    mark(api, "partner.example", match_type="domain")
    mark(api, "kim@partner.example", "trusted")
    found = look(api)
    assert ids(found["untrusted"]) == [SAM["emailAddress"]]  # Kim's own level counts first.
    assert found["untrusted"]["places"][0]["ways"]["domain"] == 1
    everyone = found["domain-p-dom"]
    assert ids(everyone) == ["wide"] and everyone["permission_id"] == "p-dom" and "partner.example" in everyone["title"]
    planned = api.post("/api/jobs/plan", json={"action": "remove", "permission_id": "p-dom", "file_ids": ["wide"]}).json()
    finish(api, api.post(f"/api/jobs/{planned['id']}/execute", json={"total": planned["total"]}))
    assert list(drive.direct["wide"]) == [kim["id"]] and "domain-p-dom" not in look(api)


def test_what_untrusted_people_share_with_you_is_flagged(api, drive):  # noqa: F811
    fill(drive)
    drive.add("bundle", MYSELF, parent=None, owner=LEE, folder=True, name="Bundle")
    drive.add("part", parent="bundle", owner=LEE, name="Part")
    begin(api)
    mark(api, LEE)
    entries = {entry["key"]: entry for entry in api.get("/api/todo/shared").json()["entries"]}
    assert sorted(ids(entries["untrusted"])) == ["bundle", "locked", "theirs"] and "personal" not in entries
    assert next(place for place in entries["untrusted"]["places"] if place["id"] == "bundle")["files"] == 2
    only = api.get("/api/todo/shared", params={"case": "untrusted"}).json()["entries"]
    assert [entry["key"] for entry in only] == ["untrusted"] and drive.changed == []


def test_linking_an_address_keeps_someone_untrusted(api, drive):  # noqa: F811
    fill(drive)
    drive.add("other", user("sam@home.example"), name="Other")
    begin(api)
    mark(api, SAM["emailAddress"], "trusted")
    mark(api, "sam@home.example")
    assert api.post("/api/people/links", json={"email": SAM["emailAddress"], "other": "sam@home.example"}).status_code == 204
    assert sorted(ids(look(api)["untrusted"])) == ["sam@home.example", SAM["emailAddress"]]
    assert api.put("/api/people/many", json={"match_type": "email", "values": [SAM["emailAddress"]], "level": "mostly"}).status_code == 204
    assert "untrusted" not in look(api)


# The score

def test_the_score_comes_from_the_list_and_falls_as_it_is_worked_through(api, drive):  # noqa: F811
    from app import score
    fill(drive)
    begin(api)
    first = api.get("/api/todo/score").json()
    parts = {part["key"]: part for part in first["parts"]}
    entries = look(api)
    assert {key: part["items"] for key, part in parts.items()} == {key: entry["files"] for key, entry in entries.items()}
    assert [part["points"] for part in first["parts"]] == sorted((part["points"] for part in first["parts"]), reverse=True)
    assert first["score"] == round(sum(part["points"] for part in first["parts"])) and all(part["entry"] in entries for part in first["parts"])
    assert first["left_out"]["others"] == 1 and first["history"][-1]["score"] == first["score"]
    api.put("/api/todo/aside", json={"key": "open", "items": ["poster"]})
    aside = api.get("/api/todo/score").json()
    assert aside["score"] < first["score"] and aside["left_out"]["aside"] == 1 and "open" not in {part["key"] for part in aside["parts"]}
    api.post("/api/public-on-purpose", json={"ids": ["scan"], "kept": True})
    assert api.get("/api/todo/score").json()["left_out"]["on_purpose"] == 1
    shown = api.post("/api/jobs/plan", json={"action": "remove", "link": True, "file_ids": ["papers", "plan", "album"]}).json()
    finish(api, api.post(f"/api/jobs/{shown['id']}/execute", json={"total": shown["total"]}))
    after = api.get("/api/todo/score").json()
    assert {part["key"] for part in after["parts"]} == {"editors"} and after["since"]["score"] == first["score"]
    with writer("me") as conn:
        assert score.report(conn)["score"] == after["score"] > 0


def test_a_few_serious_things_are_not_drowned_out():
    from app import score
    assert sum(part.most for part in score.PARTS.values()) == 100
    assert score.points(22, 0) == 0 and score.points(22, 3) > score.points(8, 5000)
    assert [round(score.points(60, count)) for count in (1, 10, 100, 1000, 10_000, 90_000)] == [20, 30, 40, 50, 60, 60]


def test_an_item_under_two_rules_counts_once(api, drive):  # noqa: F811
    fill(drive)
    begin(api)
    for name in ("One", "Two"):
        made = api.post("/api/collections", json={"name": name, "terms": ["passport"]})
        assert made.status_code in (200, 201), made.text
        api.post("/api/todo/rules", json={"collection": made.json()["id"], "rule": "links"})
    part = next(part for part in api.get("/api/todo/score").json()["parts"] if part["key"] == "private")
    assert part["items"] == 3 and part["entry"].startswith("rule-")
