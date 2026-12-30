"""For every test: the home folder is a temporary one, so nothing can be written to the real one."""

import pytest


@pytest.fixture(autouse=True)
def safe_home(monkeypatch, tmp_path_factory):
    folder = tmp_path_factory.mktemp("user")
    monkeypatch.setenv("HOME", str(folder))
    monkeypatch.setenv("DRIVE_AUDITOR_HOME", str(folder / ".drive-auditor"))
