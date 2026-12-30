"""Saving the risk score is part of every sync and of the first change, and can never stop either. These use the app's own connections."""

import pytest

from app import db, remediation, score, tasks, todo
from app.deps import writer
from test_remediation import api, drive, finish, ready  # noqa: F401
from test_sync import home, keychain  # noqa: F401
from test_todo import begin, fill, ids, look


def rule(api, **collection):  # noqa: F811
    made = api.post("/api/collections", json={"name": "Garden", "match": "either", **collection}).json()["id"]
    for each in ("links", "editors"):
        assert api.post("/api/todo/rules", json={"collection": made, "rule": each}).status_code == 204


def forget_scores():
    with writer("me") as conn:
        conn.execute("DELETE FROM score_history")


def scores():
    with writer("me") as conn:
        return conn.execute("SELECT COUNT(*) FROM score_history").fetchone()[0]


def close_plan(api):  # noqa: F811
    planned = api.post("/api/jobs/plan", json={"action": "remove", "link": True, "file_ids": ["plan"]}).json()
    return planned["id"], finish(api, api.post(f"/api/jobs/{planned['id']}/execute", json={"total": planned["total"]}))


RULES = [None, {"terms": ["garden", "poster"]}, {"terms": ["word:garden"]}, {"terms": ["garden"], "match": "both", "people": ["sam@partner.example"]}]


@pytest.mark.parametrize("collection", RULES)
@pytest.mark.parametrize("work", ["full", "incremental", "change"])
def test_syncs_and_changes_work_with_and_without_a_rule(api, drive, work, collection):  # noqa: F811
    fill(drive)
    begin(api)
    if collection:
        rule(api, **collection)
    forget_scores()
    if work == "change":
        job_id, task = close_plan(api)
        assert task.status == "completed", task.message
        assert api.get(f"/api/jobs/{job_id}").json()["status"] == "completed" and "plan" in str(drive.changed)
    else:
        tasks.run_sync("me", work)
    assert scores() == 1


@pytest.mark.parametrize("work", ["full", "incremental", "change"])
def test_a_score_that_fails_stops_nothing(api, drive, monkeypatch, caplog, work):  # noqa: F811
    fill(drive)
    begin(api)
    forget_scores()

    def broken(conn, *rest):
        conn.execute("DELETE FROM files")  # Whatever it did must be undone too.
        raise RuntimeError("Garden plan")

    with monkeypatch.context() as patch:
        patch.setattr(todo, "every", broken)
        if work == "change":
            assert close_plan(api)[1].status == "completed"
        else:
            tasks.run_sync("me", work)
    assert scores() == 0 and "RuntimeError" in caplog.text and "Garden plan" not in caplog.text
    assert ids(look(api)["findable"]) == ["album"] and ("edit" in look(api)) is (work != "change")


def test_a_change_that_crashes_before_its_first_item_can_be_continued(api, drive, monkeypatch):  # noqa: F811
    fill(drive)
    begin(api)
    with monkeypatch.context() as patch:
        patch.setattr(remediation.copies, "Copier", None)
        job_id, task = close_plan(api)
    assert task.status == "failed" and drive.changed == []
    assert api.get(f"/api/jobs/{job_id}").json()["status"] == "paused"
    assert finish(api, api.post(f"/api/jobs/{job_id}/resume")).status == "completed"
    assert api.get(f"/api/jobs/{job_id}").json()["status"] == "completed" and "edit" not in look(api)


def test_every_connection_can_search(api, drive):  # noqa: F811
    path = db.config.db_path("me")
    for opened in (db.connect(path), db.connect_readonly(path)):
        assert tuple(opened.execute("SELECT fold('É'), has_word('Garden plan', 'plan')").fetchone())[0] == score.search.fold("É")
        opened.close()
