"""The public hub exports: only this project's files, only public facts, and nothing at all when unsure. All data is made up."""

import importlib.util
import json
import ssl
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

SOURCE = Path(__file__).resolve().parents[2] / "tools"
spec = importlib.util.spec_from_file_location("hub", SOURCE / "hub.py")
hub = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hub)

NOW = datetime(2026, 12, 29, 20, 30, tzinfo=timezone.utc)
AUTHOR = ("-c", "user.name=Alex Example", "-c", "user.email=alex@home.example")


def git(folder, *args):
    return subprocess.run(["git", *AUTHOR, *args], cwd=folder, check=True, capture_output=True, text=True).stdout.strip()


class FakeGitHub:
    def __init__(self):
        self.repo = {"id": hub.REPO_ID, "full_name": hub.REPO, "private": False, "visibility": "public", "default_branch": "main"}
        self.branches, self.asked, self.broken = {"main": []}, [], None

    def add(self, branch, *commits):
        self.branches.setdefault(branch, []).extend({"sha": sha, "commit": {
            "message": f"Secret plan {sha}", "author": {"name": "Alex Example", "email": "alex@home.example", "date": "2020-01-01T00:00:00Z"},
            "committer": {"date": at}}} for sha, at in commits)

    def __call__(self, endpoint):
        self.asked.append(endpoint)
        if self.broken and self.broken in endpoint:
            raise hub.HubError("GitHub went away.")
        parts = urlsplit(endpoint)
        query = {key: value[0] for key, value in parse_qs(parts.query).items()}
        name = parts.path.removeprefix(f"repos/{hub.REPO}").strip("/")
        if not name:
            return self.repo
        if name == "commits/main":
            return self.head
        if name == "branches":
            rows = [{"name": branch, "commit": {"sha": f"head-{branch}"}} for branch in self.branches]
        else:
            rows = self.branches[query["sha"].removeprefix("head-")]
        first = (int(query["page"]) - 1) * int(query["per_page"])
        return rows[first:first + int(query["per_page"])]


@pytest.fixture
def github():
    return FakeGitHub()


def counted(files):
    report = json.loads(files[hub.ACTIVITY])
    return {row["date"]: row["unclassified"] for row in report["days"] if row["unclassified"]}


# Activity

def test_commits_count_once_on_their_toronto_day(github):
    github.add("main", ("a", "2026-12-29T04:59:59Z"), ("b", "2026-12-29T05:00:00Z"))  # Midnight in Toronto is 05:00 UTC.
    github.add("idea", ("b", "2026-12-29T05:00:00Z"), ("c", "2026-12-29T20:29:00Z"), ("late", "2026-12-29T20:31:00Z"))
    github.add("old", ("d", "2026-12-02T05:00:00Z"), ("e", "2026-12-02T04:59:59Z"))
    files = hub.prepare("activity", api=github, now=NOW)
    assert counted(files) == {"2026-12-28": 1, "2026-12-29": 2, "2026-12-02": 1}
    report = json.loads(files[hub.ACTIVITY])
    assert set(report) == hub.ACTIVITY_KEYS and len(report["days"]) == 28
    assert (report["window_start"], report["window_end"], report["checked_at"]) == ("2026-12-02", "2026-12-30", "2026-12-29T20:30:00Z")
    assert (report["scope"], report["report_basis"], report["uncommitted_work"]) == (
        "working-all-branches", "owner-approved-export", "not_checked")


def test_a_day_with_a_clock_change_is_still_one_day(github):
    github.add("main", ("a", "2026-11-01T04:30:00Z"), ("b", "2026-11-02T04:30:00Z"), ("c", "2026-11-02T05:00:00Z"))
    assert counted(hub.prepare("activity", api=github, now=datetime(2026, 11, 3, 3, tzinfo=timezone.utc))) == {
        "2026-11-01": 2, "2026-11-02": 1}


def test_every_page_and_branch_is_read(github):
    github.add("main", *((f"m{n}", "2026-12-20T12:00:00Z") for n in range(200)))  # Two full pages, then an empty one.
    for n in range(120):
        github.add(f"branch-{n:03}", (f"b{n}", "2026-12-21T12:00:00Z"))
    assert counted(hub.prepare("activity", api=github, now=NOW)) == {"2026-12-20": 200, "2026-12-21": 120}


def test_only_counts_leave(github):
    github.add("secret-branch", ("abc123", "2026-12-28T12:00:00Z"))
    text = "".join(hub.prepare("activity", api=github, now=NOW).values())
    assert not any(word in text for word in ("abc123", "Alex", "alex", "Secret", "secret-branch", "head-"))


@pytest.mark.parametrize("trouble", [
    {"private": True}, {"visibility": "private"}, {"id": 1}, {"full_name": "someone/else"}])
def test_the_wrong_or_a_private_repository_is_refused(github, trouble):
    github.repo.update(trouble)
    for kind in ("activity", "release"):
        with pytest.raises(hub.HubError):
            hub.activity_files(github, NOW) if kind == "activity" else hub.public_repo(github)
    assert not any("commits" in asked for asked in github.asked)


@pytest.mark.parametrize("trouble", [
    lambda g: setattr(g, "broken", "page=2"), lambda g: setattr(g, "broken", "branches"), lambda g: g.branches.clear(),
    lambda g: g.branches["main"].append({"sha": "x"}), lambda g: g.add("main", ("x", "2026-12-29T10:00:00"))])
def test_a_measurement_that_fails_gives_no_report(github, trouble):
    github.add("main", *((f"m{n}", "2026-12-20T12:00:00Z") for n in range(100)))
    trouble(github)
    with pytest.raises(hub.HubError):
        hub.prepare("activity", api=github, now=NOW)


# Release

@pytest.fixture
def project(tmp_path, github):
    root = tmp_path / "project"
    (root / "tools").mkdir(parents=True)
    for name in ("hub-page.html", "hub-status.json"):
        (root / "tools" / name).write_text((SOURCE / name).read_text())
    (root / "tools" / "version.json").write_text(json.dumps({**json.loads((SOURCE / "version.json").read_text()), "commits_before": 0}))
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    subprocess.run(["git", *AUTHOR, "commit", "-q", "-m", "one"], cwd=root, check=True,
                   env={"GIT_COMMITTER_DATE": "2026-12-28T22:00:00-05:00", "GIT_AUTHOR_DATE": "2020-01-01T00:00:00Z", "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"})
    github.head = {"sha": git(root, "rev-parse", "HEAD"), "commit": {"committer": {"date": "2026-12-29T03:00:00Z"}}}
    return root


def test_a_release_names_the_commit_on_main(project, github):
    files = hub.prepare("release", project, github, NOW)
    status = json.loads(files[hub.MANIFEST])
    assert tuple(status) == hub.STATUS_KEYS and len(status) == 19 and set(files) == {hub.MANIFEST, hub.PAGE}
    assert status["source_commit"] == github.head["sha"] and status["source_dirty"] is False
    assert status["repo_pushed_at"] == status["source_commit_at"] == "2026-12-29T03:00:00Z"
    assert status["status_generated_at"] == "2026-12-29T20:30:00Z" and status["status_value"].startswith("0.9.001 beta ·")
    assert status["dashboard_url"] is None and status["experience_url"] is None
    assert files[hub.MANIFEST].startswith('{\n  "schema_version"') and files[hub.MANIFEST].endswith("}\n")
    assert files[hub.PAGE].count(github.head["sha"]) == 2 and "@@" not in files[hub.PAGE]


def test_an_unclear_release_is_refused(project, github):
    (project / "new.txt").write_text("x")
    with pytest.raises(hub.HubError, match="uncommitted"):
        hub.prepare("release", project, github, NOW)
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "two")
    with pytest.raises(hub.HubError, match="isn't the commit released"):
        hub.prepare("release", project, github, NOW)
    github.head = {"sha": git(project, "rev-parse", "HEAD"), "commit": {"committer": {"date": "2026-12-29T03:00:00Z"}}}
    with pytest.raises(hub.HubError, match="disagree"):
        hub.prepare("release", project, github, NOW)
    git(project.parent, "clone", "-q", "--depth", "1", f"file://{project}", "partial")
    with pytest.raises(hub.HubError, match="partial clone"):
        hub.prepare("release", project.parent / "partial", github, NOW)
    with pytest.raises(hub.HubError):
        hub.prepare("release", project.parent, github, NOW)  # Not a repository at all.


@pytest.mark.parametrize("private", ["kim@friend.example", "/Users/kim/x", "https://docs.google.com/document/d/1", ".drive-auditor"])
def test_private_looking_text_stops_an_export(project, github, private):
    facts = json.loads((project / "tools/hub-status.json").read_text())
    (project / "tools/hub-status.json").write_text(json.dumps({**facts, "focus_value": f"See {private}"}))
    git(project, "commit", "-aqm", "two")
    at = git(project, "show", "-s", "--format=%cI", "HEAD")
    github.head = {"sha": git(project, "rev-parse", "HEAD"), "commit": {"committer": {"date": at}}}
    with pytest.raises(hub.HubError, match="private-looking"):
        hub.prepare("release", project, github, NOW)


# Publishing

@pytest.fixture
def site(tmp_path):
    work = tmp_path / "work"
    (work / "data/activity").mkdir(parents=True)
    (work / "index.html").write_text("home")
    git(work, "init", "-q", "-b", "main")
    git(work, "add", "-A")
    git(work, "commit", "-q", "-m", "start")
    git(tmp_path, "clone", "-q", "--bare", str(work), "site.git")
    git(work, "remote", "add", "origin", str(tmp_path / "site.git"))
    return tmp_path / "site.git"


def test_each_export_writes_only_its_own_files(project, github, site):
    def send(kind, now, **how):
        return hub.publish(kind, hub.prepare(kind, project, github, now), root=project, hub_url=str(site), validate=False, **how)
    before = git(site, "rev-parse", "main")
    assert "only a check" in send("release", NOW) and git(site, "rev-parse", "main") == before
    for kind in ("release", "activity"):
        assert "Pushed" in send(kind, NOW, push=True)
        assert set(git(site, "show", "--format=", "--name-only", "main").splitlines()) == hub.MAY_WRITE[kind]
        assert "Nothing was published" in send(kind, NOW + timedelta(hours=1), push=True)  # Only the time differs.
    assert git(site, "show", "-s", "--format=%an <%ae>", "main") == "Alex Example <alex@home.example>"
    assert "Pushed" in send("activity", NOW + timedelta(hours=21), push=True)  # Kept fresh, once a day.
    with pytest.raises(hub.HubError, match="something newer"):
        send("activity", NOW, push=True)
    kept = git(site, "show", f"main:{hub.ACTIVITY}")
    github.broken = "commits?"
    with pytest.raises(hub.HubError):
        send("activity", NOW + timedelta(days=3), push=True)
    assert git(site, "show", f"main:{hub.ACTIVITY}") == kept  # The last good report and its check time stay.


@pytest.mark.parametrize("kind, path", [("release", hub.ACTIVITY), ("activity", hub.MANIFEST), ("activity", "index.html"), ("release", "index.html")])
def test_other_files_are_refused(kind, path):
    with pytest.raises(hub.HubError, match="may only write"):
        hub.check_paths(kind, [path])


def test_it_starts_again_when_someone_else_pushes_first(project, github, site, tmp_path, monkeypatch):
    files, run, raced = hub.prepare("activity", api=github, now=NOW), hub.run, []

    def racing(*command, cwd=None):
        if "push" in command and not raced:
            raced.append(1)
            (tmp_path / "work/other.html").write_text("theirs")
            git(tmp_path / "work", "add", "-A")
            git(tmp_path / "work", "commit", "-q", "-m", "other project")
            git(tmp_path / "work", "push", "-q", "origin", "main")
        return run(*command, cwd=cwd)
    monkeypatch.setattr(hub, "run", racing)
    assert "Pushed" in hub.publish("activity", files, root=project, hub_url=str(site), push=True, validate=False)
    assert git(site, "show", "main:other.html") == "theirs" and git(site, "rev-list", "--count", "main") == "3"


def test_live_checks_look_at_what_is_served(project, github):
    files = {**hub.prepare("release", project, github, NOW), **hub.prepare("activity", api=github, now=NOW),
             "index.html": "<figure data-working-chart=\"drive-auditor\"><details data-working-project=\"drive-auditor\">"}
    assert any("same commit" in line for line in hub.verify(files.__getitem__, github))
    github.head = {**github.head, "sha": "f" * 40}
    assert any("moved on" in line for line in hub.verify(files.__getitem__, github))
    with pytest.raises(hub.HubError, match="chart"):
        hub.verify({**files, "index.html": ""}.__getitem__, github)


def test_certificates_are_always_checked(monkeypatch, tmp_path):
    system = ssl.get_default_verify_paths().cafile or "/etc/ssl/cert.pem"
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "none.pem"))  # Like a new Python from python.org.
    monkeypatch.setenv("SSL_CERT_DIR", str(tmp_path))
    monkeypatch.setattr(hub, "MAC_CERTIFICATES", Path(system))
    context = hub.certificates()
    assert context.cert_store_stats()["x509_ca"] > 0
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname

    def refuse(*args, **kwargs):
        raise OSError("[SSL: CERTIFICATE_VERIFY_FAILED]")
    monkeypatch.setattr(hub.urllib.request, "urlopen", refuse)
    with pytest.raises(hub.HubError, match="Install Certificates"):
        hub.fetch("index.html")
