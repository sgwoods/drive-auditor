#!/usr/bin/env python3
"""Check and publish one version: this repository, then its status and activity on the public hub.

  check     Look for private details and secrets in what isn't on GitHub yet, then install, build and test a clean copy
  publish   Do all of that, push, and publish both hub exports

Commit first. Nothing here changes a file or a commit, and nothing is pushed unless every check passes. See docs/RELEASING.md.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORDS = Path(os.environ.get("DRIVE_AUDITOR_PRIVATE_WORDS", "~/.drive-auditor/private-words.txt")).expanduser()
NO_DOCS = "Docs: no change needed"
ALWAYS_PRIVATE = {
    "a home folder": re.compile(r"/(?:Users|home)/[a-z]", re.I),
    "a sign-in or key": re.compile(r"ya29\.[\w-]{10}|GOCSPX-\w|AIza[\w-]{20}|gh[opsu]_\w{20}"),
    "a link to a Drive file": re.compile(r"(?:drive|docs)\.google\.com/\S*(?:/d/|id=)[\w-]{20}"),
    "a private chat link": re.compile(r"claude\.ai/(?:code|chat)/\w"),
}
ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}", re.I)
MADE_UP = re.compile(r"\.example$|@example\.(?:com|org|net)$|^noreply@anthropic\.com$", re.I)


class ReleaseError(Exception):
    """Nothing was published, and this says why."""


def git(*args: str) -> str:
    done = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=False)
    if done.returncode:
        raise ReleaseError(f"git {args[0]} failed: {done.stderr.strip()[-400:]}")
    return done.stdout.strip()


def step(title: str, *command: str, cwd: Path = ROOT) -> None:
    print(f"- {title}", flush=True)
    try:
        done = subprocess.run(command, cwd=cwd, capture_output=True, text=True, check=False)
    except FileNotFoundError:
        raise ReleaseError(f"{command[0]} isn't installed.") from None
    if done.returncode:
        raise ReleaseError(f"{title} failed:\n{(done.stdout + done.stderr).strip()[-3000:]}")


def private_words(path: Path) -> list[re.Pattern[str]]:
    """The owner's own list, one pattern on each line. It is private, so it can't be in this repository."""
    try:
        lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()]
    except FileNotFoundError:
        raise ReleaseError(f"The list of private words is missing: {path}. Put a name or word that must never be public on each"
                           " line. See docs/RELEASING.md.") from None
    found = [re.compile(line, re.I) for line in lines if line and not line.startswith("#")]
    if not found:
        raise ReleaseError(f"The list of private words is empty: {path}")
    return found


def private_details(text: str, words: list[re.Pattern[str]]) -> list[str]:
    """What is private in some text, with its line number but never the words themselves, since this may be logged."""
    found = []
    for number, line in enumerate(text.splitlines(), start=1):
        kinds = [kind for kind, pattern in ALWAYS_PRIVATE.items() if pattern.search(line)]
        kinds += ["an address that isn't made up"] * any(not MADE_UP.search(address) for address in ADDRESS.findall(line))
        kinds += ["one of your private words"] * any(word.search(line) for word in words)
        found += [f"line {number}: {kind}" for kind in kinds]
    return found


def new_text() -> dict[str, str]:
    """Everything the next push would add: each commit's message, file names and added lines."""
    texts = {}
    for commit in git("rev-list", "--reverse", "origin/main..HEAD").split():
        name = commit[:7]
        texts[f"{name} message"] = git("log", "-1", "--format=%B", commit)
        path, added = "", dict[str, list[str]]()
        for line in git("show", "--format=", "--unified=0", "--no-ext-diff", commit).splitlines():
            if line.startswith("+++ "):
                path = line[4:].removeprefix("b/")
                added.setdefault(f"{name} {path}", [path])
            elif line.startswith("+"):
                added[f"{name} {path}"].append(line[1:])
        texts.update({where: "\n".join(lines) for where, lines in added.items()})
    return texts


def docs_considered(files: list[str], messages: str) -> bool:
    return NO_DOCS.lower() in messages.lower() or any(name.endswith(".md") for name in files)


def check() -> None:
    if git("rev-parse", "--abbrev-ref", "HEAD") != "main":
        raise ReleaseError("Releases are made from the main branch.")
    if git("status", "--porcelain", "--untracked-files=all"):
        raise ReleaseError("There are uncommitted changes. Commit or remove them first.")
    git("fetch", "--quiet", "origin", "main")
    if git("rev-list", "--count", "HEAD..origin/main") != "0":
        raise ReleaseError("GitHub has commits that aren't here. Pull them first.")
    texts = new_text()
    print("- Looking for private details in what's new", flush=True)
    words = private_words(WORDS)
    problems = [f"{where}, {problem}" for where, text in texts.items() for problem in private_details(text, words)]
    if problems:
        raise ReleaseError("Private details found. Remove them and amend the commit:\n  " + "\n  ".join(problems[:40]))
    if texts and not docs_considered(git("diff", "--name-only", "origin/main..HEAD").splitlines(), git("log", "--format=%B", "origin/main..HEAD")):
        raise ReleaseError(f"No document changed. Update the ones this affects, or say '{NO_DOCS}' in the commit message.")
    step("Scanning the whole history for secrets", "gitleaks", "git", ".", "--redact", "--no-banner")
    with tempfile.TemporaryDirectory() as folder:
        clean = Path(folder) / "drive-auditor"
        step("Making a clean copy", "git", "clone", "--quiet", "--no-hardlinks", str(ROOT), str(clean))
        for target, title in (("setup", "Installing"), ("build", "Building"), ("test", "Testing")):
            step(title, "make", target, cwd=clean)


def version() -> str:
    facts = json.loads((ROOT / "tools/version.json").read_text())
    return f"{facts['series']}.{int(git('rev-list', '--count', 'HEAD')) - facts['commits_before']:03} {facts['label']}".strip()


def publish(trailer: str) -> None:
    new = git("log", "--reverse", "--format=%s", "origin/main..HEAD")
    if new:
        step("Pushing to GitHub", "git", "push", "origin", "main")
    for export in ("release", "activity"):
        step(f"Publishing the {export} export to the hub", sys.executable, "tools/hub.py", export, "publish",
             *(["--trailer", trailer] if trailer else []))
    print(f"\nPublished version {version()}, commit {git('rev-parse', 'HEAD')}\n{new or 'No new commits.'}")
    print("Now check the hub's workflow runs, then run make update on the Mac.")


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check and publish one version of Drive Auditor.")
    parser.add_argument("step", choices=("check", "publish"))
    parser.add_argument("--trailer", default="", help="extra last lines for the hub commit messages")
    args = parser.parse_args(arguments)
    try:
        check()
        if args.step == "publish":
            publish(args.trailer)
        else:
            print(f"\nVersion {version()} is ready to publish.")
    except ReleaseError as exc:
        print(f"\n{exc}\nNothing more was published.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
