"""The release checks. Nothing is pushed or published here."""

import importlib.util
import re
import subprocess
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[2] / "tools" / "release.py"
spec = importlib.util.spec_from_file_location("release", SOURCE)
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)
WORDS = [re.compile("zebedee", re.I)]


@pytest.mark.parametrize("line, kind", [
    ("cd /" + "Users/pat/code", "home folder"), ("pat@" + "somewhere.org", "address"), ("See Zebedee's file", "private words"),
    ("https://drive.google" + ".com/file/d/" + "a" * 25, "Drive file"), ("https://claude" + ".ai/code/session", "chat link"),
    ("ya29" + "." + "a" * 20, "sign-in")])
def test_private_details_are_found_but_not_repeated(line, kind):
    found, = release.private_details("fine\n" + line, WORDS)
    assert found.startswith("line 2") and kind in found and "ebedee" not in found


def test_made_up_details_are_fine():
    assert release.private_details("sam@partner.example me@example.com noreply@anthropic.com\nhttps://drive.google.com/open?id=x", WORDS) == []


def test_the_list_of_private_words_is_required(tmp_path):
    path = tmp_path / "words.txt"
    with pytest.raises(release.ReleaseError, match="missing"):
        release.private_words(path)
    path.write_text("# only a note\n\n")
    with pytest.raises(release.ReleaseError, match="empty"):
        release.private_words(path)
    path.write_text("# people\nzebedee\n")
    assert [word.pattern for word in release.private_words(path)] == ["zebedee"]


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    def git(*args, cwd=tmp_path / "work"):
        subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=me@example.com", *args], cwd=cwd, check=True, capture_output=True)

    git("init", "--bare", "-b", "main", "hub.git", cwd=tmp_path)
    git("clone", "hub.git", "work", cwd=tmp_path)
    work, steps = tmp_path / "work", []
    git("checkout", "-B", "main")
    (work / "a.py").write_text("one\n")
    (work / "tools").mkdir()
    (work / "tools" / "version.json").write_text('{"series": "0.9", "commits_before": 0, "label": "beta"}')
    git("add", "."), git("commit", "-m", "First"), git("push", "origin", "main")
    (tmp_path / "words.txt").write_text("zebedee\n")
    monkeypatch.setattr(release, "ROOT", work)
    monkeypatch.setattr(release, "WORDS", tmp_path / "words.txt")
    monkeypatch.setattr(release, "step", lambda title, *command, **where: steps.append(command[:2]))

    def commit(name, text, message="Change"):
        (work / name).write_text(text)
        git("add", "."), git("commit", "-m", message)
    return commit, steps, work


def test_a_release_checks_everything_new_before_it_pushes(checkout):
    commit, steps, work = checkout
    commit("a.py", "one\ntwo\n")
    with pytest.raises(release.ReleaseError, match="No document changed"):
        release.check()
    commit("notes.md", "Notes\n")
    assert release.main(["publish"]) == 0
    names = [command[:2] for command in steps]
    assert names.index(("make", "test")) < names.index(("git", "push")) < names.index((release.sys.executable, "tools/hub.py"))
    (work / "b.py").write_text("left over")
    with pytest.raises(release.ReleaseError, match="uncommitted"):
        release.check()


@pytest.mark.parametrize("name, text, message", [("a.py", "Zebedee\n", "Docs: no change needed"), ("a.py", "x\n", "For Zebedee"),
                                                 ("zebedee.md", "x\n", "Change")])
def test_private_words_stop_a_release(checkout, name, text, message, capsys):
    commit, steps, _ = checkout
    commit(name, text, message)
    commit(name, "removed again\n", "Docs: no change needed")  # It would still be in the history.
    assert release.main(["publish"]) == 1 and steps == []
    assert "Private details found" in capsys.readouterr().err


def test_versions_count_up_from_where_the_series_began(checkout):
    commit, _, work = checkout
    assert release.version() == "0.9.001 beta"
    commit("b.py", "two\n")
    assert release.version() == "0.9.002 beta"
    (work / "tools" / "version.json").write_text('{"series": "1.0", "commits_before": 1, "label": ""}')
    assert release.version() == "1.0.001"
