#!/usr/bin/env python3
"""Prepare, check and publish this project's own files on the public hub, sgwoods/public.

Two separate exports, each with its own command and its own list of files it may write:

  release    data/projects/drive-auditor.json and drive-auditor.html, for the commit released on main
  activity   data/activity/drive-auditor.json, daily commit counts from this project's public GitHub history

Neither reads ~/.drive-auditor, a database, a backup or Google Drive. See docs/PUBLIC-HUB.md.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections import Counter
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

PROJECT = "drive-auditor"
REPO, REPO_ID = "sgwoods/drive-auditor", 1515700523  # The id stays the same if the name is ever reused.
HUB = "https://github.com/sgwoods/public"
SITE = "https://sgwoods.github.io/public"
MAC_CERTIFICATES = Path("/etc/ssl/cert.pem")  # Kept up to date by macOS.
ROOT = Path(__file__).resolve().parent.parent
MANIFEST, PAGE, ACTIVITY = f"data/projects/{PROJECT}.json", f"{PROJECT}.html", f"data/activity/{PROJECT}.json"
MAY_WRITE = {"release": {MANIFEST, PAGE}, "activity": {ACTIVITY}}
TORONTO = ZoneInfo("America/Toronto")
DAYS = 28
STATUS_KEYS = ("schema_version", "project_id", "active", "display_name", "description", "project_page_path", "repo_url",
               "dashboard_url", "experience_url", "repo_pushed_at", "status_generated_at", "status_label", "status_value",
               "focus_label", "focus_value", "source_commit", "source_commit_at", "source_ref", "source_dirty")
ACTIVITY_KEYS = {"schema_version", "project_id", "generated_at", "checked_at", "timezone", "scope", "report_basis",
                 "uncommitted_work", "window_start", "window_end", "days"}
CATEGORIES = ("development", "publication", "automation", "unclassified")
# Addresses, home folders, Drive links and sign-ins have no place in these files.
PRIVATE = re.compile(r"[\w.+-]+@[\w-]+\.\w|/(?:Users|home)/|(?:drive|docs)\.google\.com|ya29\.|GOCSPX|AIza|gh[opsu]_|\.drive-auditor|\.dabackup", re.I)
Api = Callable[[str], Any]


class HubError(Exception):
    """Nothing was published, and this says why."""


def run(*command: str, cwd: Path | None = None) -> str:
    try:
        done = subprocess.run(command, cwd=cwd, check=True, capture_output=True, text=True, timeout=300)
    except FileNotFoundError:
        raise HubError(f"{command[0]} isn't installed.") from None
    except subprocess.TimeoutExpired:
        raise HubError(f"{command[0]} {command[1]} took too long.") from None
    except subprocess.CalledProcessError as exc:
        raise HubError(f"{command[0]} {command[1]} failed: {(exc.stderr or exc.stdout).strip()[-400:]}") from None
    return done.stdout.strip()


def gh(endpoint: str) -> Any:
    return json.loads(run("gh", "api", endpoint))


def utc(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def moment(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise HubError("A time has no time zone.")
    return parsed


def public_repo(api: Api) -> dict[str, Any]:
    found = api(f"repos/{REPO}")
    if found.get("id") != REPO_ID or found.get("full_name") != REPO:
        raise HubError(f"GitHub returned a different repository than {REPO}.")
    if found.get("private") is not False or found.get("visibility", "public") != "public":
        raise HubError(f"{REPO} isn't public.")
    return found


# Release

def version(root: Path, commits: int) -> str:
    """Such as "0.9.012 beta": the series, then the commits since it began. tools/version.json says which series this is."""
    facts = json.loads((root / "tools/version.json").read_text())
    return f"{facts['series']}.{commits - facts['commits_before']:03d} {facts['label']}".strip()


def released(root: Path, api: Api) -> dict[str, str]:
    """The commit this checkout and GitHub's main branch agree on, or a clear refusal."""
    def git(*args: str) -> str:
        return run("git", *args, cwd=root)
    if git("status", "--porcelain", "--untracked-files=all"):
        raise HubError("There are uncommitted changes here. Commit or remove them first.")
    if git("rev-parse", "--is-shallow-repository") != "false":
        raise HubError("This is a partial clone, so the version number can't be worked out.")
    commit = git("rev-parse", "HEAD")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise HubError("The current commit can't be identified.")
    if public_repo(api).get("default_branch") != "main":
        raise HubError("The released branch is no longer main.")
    remote = api(f"repos/{REPO}/commits/main")
    if remote["sha"] != commit:
        raise HubError("This checkout isn't the commit released on GitHub's main branch. Pull or push first.")
    at = utc(moment(git("show", "-s", "--format=%cI", "HEAD")))
    if at != utc(moment(remote["commit"]["committer"]["date"])):
        raise HubError("GitHub and this checkout disagree on when the commit was made.")
    return {"commit": commit, "at": at, "version": version(root, int(git("rev-list", "--count", "HEAD")))}


def release_files(root: Path, api: Api, now: datetime) -> dict[str, str]:
    source = released(root, api)
    facts = json.loads((root / "tools/hub-status.json").read_text())
    values = ("1.0", PROJECT, True, "Drive Auditor", facts["description"], PAGE, f"https://github.com/{REPO}", None, None, source["at"],
              utc(now), "Current version", f"{source['version']} · {facts['status_note']}", "Current focus", facts["focus_value"],
              source["commit"], source["at"], "main", False)
    status = dict(zip(STATUS_KEYS, values, strict=True))
    page = (root / "tools/hub-page.html").read_text()
    for name, value in {"DESCRIPTION": facts["description"], "VERSION": source["version"], "SHORT_COMMIT": source["commit"][:12],
                        "COMMIT": source["commit"], "COMMIT_AT": source["at"], "GENERATED_AT": utc(now)}.items():
        page = page.replace(f"@@{name}@@", html.escape(value))
    files = {MANIFEST: json.dumps(status, indent=2, ensure_ascii=False) + "\n", PAGE: page}
    check_release(files)
    return files


def check_release(files: dict[str, str]) -> None:
    status, page = json.loads(files[MANIFEST]), files[PAGE]
    if tuple(status) != STATUS_KEYS or status["project_id"] != PROJECT or status["schema_version"] != "1.0":
        raise HubError("The status file doesn't have exactly the agreed fields.")
    if status["repo_pushed_at"] != status["source_commit_at"] or status["dashboard_url"] or status["experience_url"]:
        raise HubError("The status file breaks the hub's rules on dates or links.")
    for needed in ('href="assets/public-site.css"', 'src="assets/project-freshness.js"', f'data-project-freshness="{PROJECT}"',
                   f'data-source-commit="{status["source_commit"]}"', f'data-source-dirty="{str(status["source_dirty"]).lower()}"'):
        if needed not in page:
            raise HubError(f"The page is missing {needed}.")
    if "@@" in page:
        raise HubError("The page still has a blank to fill in.")


# Activity

def pages(api: Api, endpoint: str, **query: str) -> list[dict[str, Any]]:
    """Every page, one at a time. A page that isn't full is the last one."""
    found: list[dict[str, Any]] = []
    for number in range(1, 1001):
        page = api(f"{endpoint}?{urlencode({**query, 'per_page': 100, 'page': number})}")
        if not isinstance(page, list):
            raise HubError("GitHub returned something other than a list.")
        found += page
        if len(page) < 100:
            return found
    raise HubError("GitHub's list never ended.")


def activity_files(api: Api, now: datetime) -> dict[str, str]:
    """Count this project's public commits for each Toronto day. Only the counts leave this function."""
    public_repo(api)
    today = now.astimezone(TORONTO).date()
    start, end = today - timedelta(days=DAYS - 1), today + timedelta(days=1)
    opens = datetime(start.year, start.month, start.day, tzinfo=TORONTO)
    heads = {branch["commit"]["sha"] for branch in pages(api, f"repos/{REPO}/branches")}
    if not heads:
        raise HubError("GitHub listed no branches.")
    made: dict[str, datetime] = {}
    for head in sorted(heads):  # Each branch is read from where it stood when it was listed.
        for commit in pages(api, f"repos/{REPO}/commits", sha=head, since=utc(opens), until=utc(now)):
            made[commit["sha"]] = moment(commit["commit"]["committer"]["date"])
    counts = Counter(at.astimezone(TORONTO).date() for at in made.values() if opens <= at <= now)
    report = {
        "schema_version": "1.0", "project_id": PROJECT, "generated_at": utc(now), "checked_at": utc(now), "timezone": "America/Toronto",
        "scope": "working-all-branches", "report_basis": "owner-approved-export", "uncommitted_work": "not_checked",
        "window_start": start.isoformat(), "window_end": end.isoformat(),
        "days": [{"date": day.isoformat(), "development": 0, "publication": 0, "automation": 0, "unclassified": counts[day]}
                 for day in (start + timedelta(days=offset) for offset in range(DAYS))],
    }
    files = {ACTIVITY: json.dumps(report, indent=2) + "\n"}
    check_activity(files)
    return files


def check_activity(files: dict[str, str]) -> None:
    report = json.loads(files[ACTIVITY])
    if set(report) != ACTIVITY_KEYS or report["project_id"] != PROJECT:
        raise HubError("The activity report doesn't have exactly the agreed fields.")
    first = date.fromisoformat(report["window_start"])
    for offset, row in enumerate(report["days"]):
        if set(row) != {"date", *CATEGORIES} or row["date"] != (first + timedelta(days=offset)).isoformat():
            raise HubError("The activity report's days aren't complete.")
        if any(type(row[key]) is not int or row[key] < 0 for key in CATEGORIES) or any(row[key] for key in CATEGORIES[:3]):
            raise HubError("Every commit has to be counted as unclassified.")


# Both

def prepare(kind: str, root: Path = ROOT, api: Api = gh, now: datetime | None = None) -> dict[str, str]:
    now = now or datetime.now(timezone.utc)
    try:
        files = release_files(root, api, now) if kind == "release" else activity_files(api, now)
    except (KeyError, TypeError, ValueError) as exc:
        raise HubError(f"GitHub's answer or a project file wasn't what was expected ({type(exc).__name__}).") from None
    check_paths(kind, files)
    for path, text in files.items():
        if found := PRIVATE.search(text):
            raise HubError(f"{path} has something private-looking in it at character {found.start()}.")
    return files


def check_paths(kind: str, paths: Any) -> None:
    if not set(paths) <= MAY_WRITE[kind]:
        raise HubError(f"The {kind} export may only write {', '.join(sorted(MAY_WRITE[kind]))}.")


def unchanged(kind: str, hub: Path, files: dict[str, str]) -> bool:
    """Whether the hub already says this, apart from when it was measured. It never goes back to an older commit or check."""
    path = hub / (MANIFEST if kind == "release" else ACTIVITY)
    if not path.exists():
        return False
    old, new = json.loads(path.read_text()), json.loads(files[path.relative_to(hub).as_posix()])
    order, own = ("source_commit_at", {"status_generated_at"}) if kind == "release" else ("checked_at", {"generated_at", "checked_at"})
    if old.get(order) and moment(old[order]) > moment(new[order]):
        raise HubError("The hub already has something newer, so it was left as it is.")
    if {key: value for key, value in old.items() if key not in own} != {key: value for key, value in new.items() if key not in own}:
        return False
    if kind == "activity":  # The hub calls a report old after 48 hours, so an unchanged one is renewed once a day.
        return moment(new[order]) - moment(old[order]) < timedelta(hours=20)
    then = html.escape(str(old["status_generated_at"])), html.escape(str(new["status_generated_at"]))
    return (hub / PAGE).exists() and (hub / PAGE).read_text() == files[PAGE].replace(then[1], then[0])


def publish(kind: str, files: dict[str, str], *, root: Path = ROOT, hub_url: str = HUB, push: bool = False, trailer: str = "",
            validate: bool = True) -> str:
    """Put the files on the hub's main branch from a fresh clone. Without `push`, it only shows what would change."""
    author = run("git", "show", "-s", "--format=%an <%ae>", "HEAD", cwd=root)
    name, email = author[:-1].split(" <")
    message = f"Update {'public status manifest' if kind == 'release' else 'working activity report'} for Drive Auditor"
    with tempfile.TemporaryDirectory(prefix="drive-auditor-hub-") as folder:
        hub = Path(folder) / "public"
        run("git", "clone", "--quiet", "--depth", "1", "--branch", "main", hub_url, str(hub))

        def git(*args: str) -> str:
            return run("git", "-c", f"user.name={name}", "-c", f"user.email={email}", *args, cwd=hub)
        for attempt in range(3):
            if unchanged(kind, hub, files):
                return "The hub already has this. Nothing was published."
            for path, text in files.items():
                (hub / path).parent.mkdir(parents=True, exist_ok=True)
                (hub / path).write_text(text, encoding="utf-8")
            if validate and kind == "activity":
                run(sys.executable, "tools/working_activity.py", "--check-file", ACTIVITY, cwd=hub)
            elif validate:
                run(sys.executable, "-c", "import sys; sys.path.insert(0, 'tools'); import render_index, pathlib;"
                    f" render_index.load_project(pathlib.Path({MANIFEST!r}).resolve())", cwd=hub)
            git("add", "--", *sorted(files))
            staged = git("diff", "--cached", "--name-only").splitlines()
            check_paths(kind, staged)
            if not push:
                return git("diff", "--cached", "--stat") + "\n\nThis is only a check. Nothing was published."
            git("commit", "--quiet", "-m", message, *(["-m", trailer] if trailer else []))
            check_paths(kind, git("show", "--format=", "--name-only", "HEAD").splitlines())
            try:
                git("push", "--quiet", "origin", "HEAD:main")
                return f"Pushed {git('rev-parse', 'HEAD')} to the hub. Run `verify` once its workflow has finished."
            except HubError:
                # Someone else pushed first. Start again from what is there now, and never force.
                before = git("rev-parse", "origin/main")
                git("fetch", "--quiet", "--depth", "1", "origin", "+main:refs/remotes/origin/main")
                if attempt == 2 or git("rev-parse", "origin/main") == before:
                    raise
                git("reset", "--quiet", "--hard", "origin/main")
    raise AssertionError("unreachable")


def certificates() -> ssl.SSLContext:
    """Python from python.org starts with no root certificates on a Mac, so use the system's. Checks always stay on."""
    context = ssl.create_default_context()
    if not context.cert_store_stats()["x509_ca"] and MAC_CERTIFICATES.exists():
        context.load_verify_locations(MAC_CERTIFICATES)
    return context


def fetch(path: str) -> str:
    request = urllib.request.Request(f"{SITE}/{path}?fresh={int(time.time())}", headers={"User-Agent": "hub-check"})
    try:
        with urllib.request.urlopen(request, timeout=30, context=certificates()) as answer:
            return str(answer.read().decode())
    except OSError as exc:
        if "CERTIFICATE_VERIFY_FAILED" in str(exc):
            raise HubError("This Python can't check the site's certificate. If it came from python.org, run Install Certificates.command"
                           " in its folder under Applications, then try again.") from None
        raise HubError(f"{SITE}/{path} couldn't be opened ({exc}).") from None


def verify(get: Callable[[str], str] = fetch, api: Api = gh) -> list[str]:
    """Check what the public site is really serving. A push alone doesn't prove anything is live."""
    status, page, activity, index = json.loads(get(MANIFEST)), get(PAGE), json.loads(get(ACTIVITY)), get("index.html")
    check_release({MANIFEST: json.dumps(status), PAGE: page})
    check_activity({ACTIVITY: json.dumps(activity)})
    if f'data-working-chart="{PROJECT}"' not in index or f'data-working-project="{PROJECT}"' not in index:
        raise HubError("The hub's home page doesn't show this project's working-activity chart yet.")
    main = api(f"repos/{REPO}/commits/main")["sha"]
    return [f"Live version: {status['status_value']}", f"Released commit: {status['source_commit']}",
            "GitHub's main branch is the same commit." if main == status["source_commit"]
            else "GitHub's main branch has moved on since, so a new release export is due.",
            f"Activity: {sum(row['unclassified'] for row in activity['days'])} commits from {activity['window_start']}"
            f" up to {activity['checked_at']}"]


def main(arguments: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("export", choices=("release", "activity", "verify"))
    parser.add_argument("step", nargs="?", choices=("prepare", "check", "publish"), default="check",
                        help="prepare writes the files to --out, check compares them with the hub (the default), publish pushes them")
    parser.add_argument("--out", type=Path, help="where prepare writes, outside this repository")
    parser.add_argument("--trailer", default="", help="extra last lines for the hub commit message")
    chosen = parser.parse_args(arguments)
    try:
        if chosen.export == "verify":
            print("\n".join(verify()))
            return
        if chosen.step == "prepare" and (not chosen.out or chosen.out.resolve().is_relative_to(ROOT)):
            raise HubError("Choose a folder outside this repository with --out.")
        files = prepare(chosen.export)
        if chosen.step == "prepare":
            for path, text in files.items():
                (chosen.out / path).parent.mkdir(parents=True, exist_ok=True)
                (chosen.out / path).write_text(text, encoding="utf-8")
                print(chosen.out / path)
        else:
            print(publish(chosen.export, files, push=chosen.step == "publish", trailer=chosen.trailer))
    except HubError as exc:
        raise SystemExit(f"{exc} The public files were left as they were.") from None


if __name__ == "__main__":
    main()
