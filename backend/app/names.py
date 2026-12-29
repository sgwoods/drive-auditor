"""What to call someone. Google often shows only the first part of an address, so the best name wins."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable

NAMES = """
SELECT email_address AS email, display_name AS name, 0 AS chosen FROM permissions
    WHERE email_address IN (SELECT value FROM json_each(:emails)) AND display_name IS NOT NULL
UNION SELECT owner_email, owner_display_name, 0 FROM files
    WHERE owner_email IN (SELECT value FROM json_each(:emails)) AND owner_display_name IS NOT NULL
UNION SELECT email, name, 0 FROM linked_addresses WHERE email IN (SELECT value FROM json_each(:emails)) AND name IS NOT NULL
UNION SELECT email, name, chosen FROM person_names WHERE email IN (SELECT value FROM json_each(:emails))
"""


def _quality(email: str, name: str, chosen: int) -> tuple[int, bool, bool, int]:
    """Your own choice first, then a full name over a single word, and never just the address again."""
    return chosen, " " in name, name != name.lower(), len(name)


def best(conn: sqlite3.Connection, people: dict[str, Iterable[str]]) -> dict[str, str]:
    """The best name for each person, given all of their addresses. Someone with no real name is left out."""
    whose = {address: person for person, addresses in people.items() for address in addresses}
    found: dict[str, tuple[tuple[int, bool, bool, int], str]] = {}
    for email, name, chosen in conn.execute(NAMES, {"emails": json.dumps(list(whose))}):
        name = " ".join(name.split())
        if not name or not chosen and ("@" in name or name.lower() == email.partition("@")[0]):
            continue
        ranked = (_quality(email, name, chosen), name)
        if ranked > found.get(whose[email], ((-1, False, False, 0), "")):
            found[whose[email]] = ranked
    return {person: name for person, (_, name) in found.items()}
