"""Replace the Drive Auditor that is running with the version now in this folder, or stop it.

It never interrupts a sync, a sign-in or a change to Drive: it holds a lock that such work also needs, so nothing new can
start between the last check and the stop. It only ever stops a Drive Auditor, never another program on the same port.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from . import config
from .locks import hold
from .main import HOST, PORT, STATIC

NEW_STATIC = STATIC.with_name("static.new")


class RestartError(Exception):
    """Drive Auditor wasn't replaced."""


def _run(*command: str) -> str:
    return subprocess.run(command, capture_output=True, text=True, check=False).stdout.strip()


def _lsof() -> str:
    return shutil.which("lsof") or "/usr/sbin/lsof"


def running() -> int | None:
    """The process that serves the page, if there is one."""
    try:
        found = {int(pid) for pid in _run(_lsof(), "-nP", f"-iTCP:{PORT}", "-sTCP:LISTEN", "-t").split()}
    except FileNotFoundError as exc:
        raise RestartError("The lsof command is needed to find the Drive Auditor that's running.") from exc
    for pid in found:
        if "drive-auditor serve" not in _run("ps", "-ww", "-o", "command=", "-p", str(pid)):
            raise RestartError(f"Another program is using port {PORT}, so it was left alone. Close it, then try again.")
    return min(found, default=None)


def _older_version_busy(pid: int) -> bool:
    """Versions before 0.1.020 don't take the lock. Their syncs and changes show in the database, and a sign-in listens for Google's answer."""
    listening = _run(_lsof(), "-nP", "-a", "-p", str(pid), "-iTCP", "-sTCP:LISTEN", "-Fn").splitlines()
    if len([line for line in listening if line.startswith("n")]) > 1:
        return True
    for path in sorted((config.home() / "profiles").glob("*/drive.db")):
        conn = sqlite3.connect(path, timeout=0, isolation_level=None)
        try:
            conn.execute("BEGIN IMMEDIATE")
            has_jobs = conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'jobs'").fetchone()
            busy = bool(has_jobs and conn.execute("SELECT 1 FROM jobs WHERE status = 'running'").fetchone())
            conn.execute("ROLLBACK")
        except sqlite3.OperationalError:
            busy = True
        finally:
            conn.close()
        if busy:
            return True
    return False


@contextmanager
def _idle(pid: int, wait: float) -> Iterator[None]:
    """Wait until nothing is running, and keep it that way."""
    deadline, told = time.monotonic() + wait, False
    while True:
        handle = hold(shared=False)
        if handle is not None:
            if not _older_version_busy(pid):
                break
            os.close(handle)
        if time.monotonic() >= deadline:
            raise RestartError("A sync, sign-in or change is still running, so the current version was left running. Try again when it ends.")
        if not told:
            print("Waiting for a sync, sign-in or change to finish...", flush=True)
            told = True
        time.sleep(1)
    try:
        yield
    finally:
        os.close(handle)


def _stop(pid: int) -> None:
    os.kill(pid, signal.SIGTERM)
    for _ in range(150):
        if running() is None:
            return
        time.sleep(0.1)
    raise RestartError("The Drive Auditor that's running didn't stop. Press Control-C in its window, then try again.")


def stop(wait: float) -> bool:
    pid = running()
    if pid is None:
        return False
    with _idle(pid, wait):
        _stop(pid)
    return True


def _use_new_page() -> None:
    if NEW_STATIC.exists():
        shutil.rmtree(STATIC, ignore_errors=True)
        NEW_STATIC.rename(STATIC)


def _version() -> str:
    try:
        return str(json.loads((STATIC / "build.json").read_text())["version"])
    except (OSError, ValueError, KeyError):
        raise RestartError("The web page isn't built yet. Run: make build") from None


def _answers(version: str) -> bool:
    try:
        # Never through a proxy, since this is always on this computer.
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://{HOST}:{PORT}/build.json", timeout=2) as reply:
            return bool(json.load(reply)["version"] == version)
    except (OSError, ValueError, KeyError):
        return False


def restart(wait: float, browser: bool = True) -> str:
    """Stop the old version, start this one on its own, and wait until it answers. Returns the version."""
    if not NEW_STATIC.exists():
        _version()  # Don't stop anything unless there is a page to show.
    pid = running()
    if pid is None:
        _use_new_page()
    else:
        with _idle(pid, wait):
            _stop(pid)
            _use_new_page()
    version = _version()
    log = config.ensure_home() / "server.log"
    with os.fdopen(os.open(log, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, config.FILE_MODE), "w") as output:
        # A session of its own, so it keeps running after this command and its window end.
        started = subprocess.Popen([str(Path(sys.executable).with_name("drive-auditor")), "serve", "--background",
                                    *([] if browser else ["--no-browser"])],
                                   stdin=subprocess.DEVNULL, stdout=output, stderr=output, start_new_session=True)
    for _ in range(300):
        if started.poll() is not None:
            break
        if _answers(version):
            return version
        time.sleep(0.1)
    raise RestartError(f"Version {version} didn't start. The reason should be in {log}")
