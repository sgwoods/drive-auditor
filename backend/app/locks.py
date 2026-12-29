"""Keeps a restart and work on Drive or the database apart, across programs."""

from __future__ import annotations

import fcntl
import os

from . import config


def hold(shared: bool) -> int | None:
    """The lock that work shares and a restart needs alone. It ends by itself if the program stops. None when it's taken."""
    handle = os.open(config.ensure_home() / "busy.lock", os.O_RDWR | os.O_CREAT, config.FILE_MODE)
    try:
        fcntl.flock(handle, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(handle)
        return None
    return handle
