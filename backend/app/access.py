"""The key that lets one browser use the local page. It lasts until Drive Auditor stops."""

from __future__ import annotations

import secrets
import threading
from collections.abc import Callable

COOKIE = "drive_auditor"


class Access:
    def __init__(self, on_used: Callable[[str], None] = lambda link_key: None):
        self.session = secrets.token_urlsafe(32)
        self.link_key = secrets.token_urlsafe(32)
        self._on_used = on_used
        self._lock = threading.Lock()

    def redeem(self, key: str) -> bool:
        """Accept a link once, then replace it, since links end up in browser history."""
        with self._lock:
            if not secrets.compare_digest(key.encode(), self.link_key.encode()):
                return False
            self.link_key = secrets.token_urlsafe(32)
        self._on_used(self.link_key)
        return True

    def allows(self, cookie: str | None) -> bool:
        return cookie is not None and secrets.compare_digest(cookie.encode(), self.session.encode())
