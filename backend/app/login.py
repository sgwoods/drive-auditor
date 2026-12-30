"""Starting Drive Auditor when the owner logs in to the Mac. It is off until they choose it.

macOS reads one small file in ~/Library/LaunchAgents at login. Turning this on writes the file, and turning it off removes it. Neither starts or stops
anything now, so a sync or a change that is running is never disturbed.
"""

from __future__ import annotations

import os
import plistlib
import sys
from pathlib import Path
from typing import Any

from . import config

LABEL = "io.github.sgwoods.drive-auditor"


class LoginError(Exception):
    """The setting couldn't be changed."""


def _file() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def _program() -> str:
    return str(Path(sys.executable).with_name("drive-auditor"))


def _wanted() -> dict[str, Any]:
    log = str(config.home() / "server.log")
    place = os.environ.get("DRIVE_AUDITOR_HOME")
    return {
        "Label": LABEL, "ProgramArguments": [_program(), "serve", "--background"], "RunAtLoad": True, "ProcessType": "Interactive",
        "StandardOutPath": log, "StandardErrorPath": log, "Umask": 0o077,  # What it writes is only for its owner.
        **({"EnvironmentVariables": {"DRIVE_AUDITOR_HOME": place}} if place else {}),
    }


def status() -> dict[str, bool]:
    if sys.platform != "darwin":
        return {"available": False, "on": False, "elsewhere": False}
    try:
        found = plistlib.loads(_file().read_bytes())
    except FileNotFoundError:
        return {"available": True, "on": False, "elsewhere": False}
    except (OSError, plistlib.InvalidFileException, ValueError):
        found = {}
    # The folder may have moved since, and then nothing would start.
    return {"available": True, "on": True, "elsewhere": found.get("ProgramArguments") != _wanted()["ProgramArguments"]}


def turn_on() -> None:
    if sys.platform != "darwin":
        raise LoginError("Starting at login only works on a Mac.")
    path = _file()
    config.ensure_home()
    log = config.home() / "server.log"
    os.close(os.open(log, os.O_WRONLY | os.O_CREAT, config.FILE_MODE))
    temp = path.with_name(f".{path.name}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp.write_bytes(plistlib.dumps(_wanted()))
        temp.chmod(0o644)  # macOS ignores the file if others could change it.
        os.replace(temp, path)
    except OSError as exc:
        raise LoginError(f"{path} couldn't be written ({exc.strerror}).") from exc
    finally:
        temp.unlink(missing_ok=True)


def turn_off() -> None:
    try:
        _file().unlink(missing_ok=True)
    except OSError as exc:
        raise LoginError(f"{_file()} couldn't be removed ({exc.strerror}).") from exc
