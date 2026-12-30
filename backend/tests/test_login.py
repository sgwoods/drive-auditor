"""Starting at login is one file that macOS reads. Nothing is started or stopped here."""

import os
import plistlib
import pwd
import stat
from pathlib import Path

import pytest

from app import cli, config, login
from test_api import connected
from test_sync import home  # noqa: F401


@pytest.fixture
def mac(home, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(login.sys, "platform", "darwin")
    monkeypatch.setattr(login.Path, "home", lambda: tmp_path / "user")
    return tmp_path / "user/Library/LaunchAgents/io.github.sgwoods.drive-auditor.plist"


def test_it_is_off_until_chosen_and_easy_to_turn_off(mac):
    assert login.status() == {"available": True, "on": False, "elsewhere": False} and not mac.exists()
    login.turn_on()
    login.turn_on()
    found = plistlib.loads(mac.read_bytes())
    assert found["ProgramArguments"][1:] == ["serve", "--background"] and found["ProgramArguments"][0].endswith("/drive-auditor")
    assert found["RunAtLoad"] is True and "KeepAlive" not in found  # `make stop` must really stop it.
    assert found["Umask"] == 0o077 and stat.S_IMODE(mac.stat().st_mode) == 0o644
    assert stat.S_IMODE((config.home() / "server.log").stat().st_mode) == 0o600 and not config.permission_problems()
    assert login.status()["on"] and [path.name for path in mac.parent.iterdir()] == [mac.name]
    login.turn_off()
    login.turn_off()
    assert not mac.exists() and not login.status()["on"]


def test_a_folder_that_moved_is_noticed(mac, monkeypatch):
    login.turn_on()
    monkeypatch.setattr(login, "_program", lambda: "/new/place/drive-auditor")
    assert login.status()["elsewhere"]
    login.turn_on()
    assert not login.status()["elsewhere"]
    mac.write_text("damaged")
    assert login.status() == {"available": True, "on": True, "elsewhere": True}


def test_the_page_and_the_command_set_the_same_thing(mac, capsys):
    with connected() as client:
        assert client.put("/api/login-start", json={"on": True}).json()["on"]
        assert cli.main(["login", "status"]) == 0 and capsys.readouterr().out == "On.\n"
        assert cli.main(["login", "off"]) == 0 and not client.get("/api/login-start").json()["on"]
        assert cli.main(["login", "on"]) == 0 and "Allow that" in capsys.readouterr().out and mac.exists()


def test_other_computers_are_told_no(home, capsys, monkeypatch):  # noqa: F811
    monkeypatch.setattr(login.sys, "platform", "linux")
    assert login.status()["available"] is False
    assert cli.main(["login", "on"]) == 1 and "only works on a Mac" in capsys.readouterr().err
    assert not login._file().exists()


def test_no_test_can_reach_the_real_home_folder():
    real = Path(pwd.getpwuid(os.getuid()).pw_dir)
    assert Path.home() != real and real not in config.home().parents and Path.home() in login._file().parents
