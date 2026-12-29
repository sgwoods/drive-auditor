"""Restarting never interrupts work, and never stops another program. No real server is started here."""

import json
import os
import signal
import time

import pytest

from app import config, db, restart, tasks
from app.locks import hold
from app.restart import RestartError
from test_sync import home  # noqa: F401


@pytest.fixture
def server(home, monkeypatch, tmp_path):  # noqa: F811
    """A pretend Drive Auditor: process 4242 listens until it is told to stop."""
    state = {"pids": "4242", "command": "/x/python /x/.venv/bin/drive-auditor serve", "ports": "p4242\nf7\nn127.0.0.1:8765",
             "signals": [], "started": [], "alive": True}

    def run(*command):
        return state["command"] if command[0] == "ps" else state["ports"] if "-Fn" in command else state["pids"]

    def kill(pid, sent):
        assert hold(shared=True) is None  # Nothing can start while the old version stops.
        state["signals"].append((pid, sent))
        state["pids"] = ""

    class Started:
        def __init__(self, command, **options):
            assert options["start_new_session"]
            state["started"].append(command[1:])

        def poll(self):
            return None if state["alive"] else 1

    old, new = tmp_path / "static", tmp_path / "static.new"
    for folder, version in ((old, "0.1.001"), (new, "0.1.002")):
        folder.mkdir()
        (folder / "build.json").write_text(json.dumps({"version": version}))
    monkeypatch.setattr(restart, "STATIC", old)
    monkeypatch.setattr(restart, "NEW_STATIC", new)
    monkeypatch.setattr(restart, "_run", run)
    monkeypatch.setattr(restart.os, "kill", kill)
    monkeypatch.setattr(restart.subprocess, "Popen", Started)
    monkeypatch.setattr(restart, "_answers", lambda version: state["alive"])
    monkeypatch.setattr(restart.time, "sleep", lambda seconds: None)
    return state


def test_the_new_version_replaces_the_old_one(server):
    assert restart.restart(0) == "0.1.002" and server["signals"] == [(4242, signal.SIGTERM)]
    assert server["started"] == [["serve", "--background"]] and not restart.NEW_STATIC.exists()
    assert os.stat(config.home() / "server.log").st_mode & 0o777 == 0o600
    server["signals"].clear()
    assert restart.restart(0, browser=False) == "0.1.002" and server["signals"] == []  # Nothing was running this time.
    assert server["started"][-1] == ["serve", "--background", "--no-browser"]


def test_running_work_is_never_interrupted(server):
    working = hold(shared=True)
    for command in (restart.restart, restart.stop):
        with pytest.raises(RestartError, match="still running"):
            command(0)
    assert not server["signals"] and not server["started"] and restart._version() == "0.1.001"
    os.close(working)
    assert restart.stop(0) and not restart.stop(0) and len(server["signals"]) == 1


def test_work_in_an_older_version_is_noticed_in_the_database(server):
    path = config.db_path("me")
    conn = db.connect(path)
    conn.execute("BEGIN IMMEDIATE")  # As during a sync.
    with pytest.raises(RestartError, match="still running"):
        restart.restart(0)
    conn.execute("ROLLBACK")
    conn.execute("INSERT INTO jobs (id, job_type, status, parameters_json, created_at) VALUES ('j', 'copy_files', 'running', '{}', '')")
    with pytest.raises(RestartError, match="still running"):
        restart.restart(0)
    conn.execute("UPDATE jobs SET status = 'paused'")
    conn.close()
    server["ports"] += "\nf9\nn127.0.0.1:50123"  # Waiting for Google's answer to a sign-in.
    with pytest.raises(RestartError, match="still running"):
        restart.restart(0)
    server["ports"] = server["ports"].partition("\nf9")[0]
    assert restart.restart(0) == "0.1.002"


def test_other_programs_are_left_alone(server):
    server["command"] = "/usr/bin/python3 -m http.server 8765"
    with pytest.raises(RestartError, match="Another program"):
        restart.restart(0)
    assert not server["signals"] and restart.NEW_STATIC.exists()


def test_a_version_that_doesnt_start_is_reported(server):
    server["alive"] = False
    with pytest.raises(RestartError, match="didn't start.*server.log"):
        restart.restart(0)


def test_nothing_stops_without_a_built_page(server):
    for folder in (restart.STATIC, restart.NEW_STATIC):
        (folder / "build.json").unlink()
        folder.rmdir()
    with pytest.raises(RestartError, match="make build"):
        restart.restart(0)
    assert not server["signals"]


def test_work_waits_for_a_restart_and_lets_go_when_it_ends(home):  # noqa: F811
    runner, restarting = tasks.TaskRunner(), hold(shared=False)
    with pytest.raises(tasks.Busy, match="about to restart"):
        runner._start("sync_full", "me", lambda task: {})
    os.close(restarting)
    seen = []
    task = runner._start("sync_full", "me", lambda task: {"free": seen.append(hold(shared=False))})
    while task.status == "running":
        time.sleep(0.01)
    assert seen == [None]
    for _ in range(100):
        if (free := hold(shared=False)) is not None:
            break
        time.sleep(0.01)
    assert free is not None
    os.close(free)
