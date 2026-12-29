"""Which access is the owner's own, so it is never taken away.

One Google account can have several addresses, and a file may name any of them. Google gives every address of an account the same
permission id, so that id decides. The owner can also name addresses of their other accounts.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any


RANK = {"reader": 0, "commenter": 1, "writer": 2, "fileOrganizer": 3, "organizer": 4, "owner": 5}
Entry = tuple[str, str, str | None, str]  # Permission id, type, email and role.


@dataclass(frozen=True)
class Own:
    account: str
    permission_id: str | None
    addresses: frozenset[str]  # Every address that is theirs, including those of other accounts.

    def is_mine(self, permission_id: str | None, email: str | None) -> bool:
        return self.is_this_account(permission_id, email) or (email or "").lower() in self.addresses

    def is_this_account(self, permission_id: str | None, email: str | None) -> bool:
        """Access that this sign-in uses. An address of another account doesn't count."""
        return permission_id is not None and permission_id == self.permission_id or (email or "").lower() == self.account

    def standing(self, entries: Iterable[Entry], owned: bool) -> tuple[str | None, str | None]:
        """What this account can do with an item, and how it gets in: by `name`, or through `anyone`, a `domain` or a `group`."""
        if owned:
            return "owner", "name"
        entries = [entry for entry in entries if entry[3] in RANK]
        named = [entry for entry in entries if self.is_this_account(entry[0], entry[2])]
        found = max(named or [entry for entry in entries if entry[1] != "user"], key=lambda entry: (RANK[entry[3]], entry[1] == "anyone"), default=None)
        return (None, None) if found is None else (found[3], "name" if named else found[1])

    def why_not_add(self, entries: Iterable[Entry], owned: bool, can_share: bool, shared_drive: bool) -> str | None:
        """Why this account can't be added by name to an item it can already edit, if it can't."""
        role, via = self.standing(entries, owned)
        if owned:
            return "yours"
        if via == "name":
            return "already_named"
        if shared_drive:
            return "shared_drive"
        if not can_share:
            return "not_allowed"
        # Only editors can share. If nothing open to many explains it, one of the people named may be the owner.
        return None if role is not None and RANK[role] >= RANK["writer"] else "own_unclear"

    def risk(self, target: tuple[str, str, str | None], others: Iterable[tuple[str, str, str | None, str]], owned: bool) -> str | None:
        """Why changing `target`, given as (id, type, email), could lock the owner out. `others` also has each role."""
        permission_id, kind, email = target
        if self.is_mine(permission_id, email):
            return "own_address"
        if owned:
            return None
        others = list(others)
        if any(self.is_this_account(other[0], other[2]) for other in others):
            return None
        if kind != "user":
            return "own_access"  # Losing a link, a group or a domain could be losing the only way in.
        # Able to change the sharing, but not named, and nothing open to many explains it. Then one of these people may be the owner.
        return None if any(other[1] != "user" and other[3] in ("writer", "fileOrganizer", "organizer") for other in others) else "own_unclear"


def load(conn: sqlite3.Connection, permission_id: str | None = None) -> Own:
    state = conn.execute("SELECT account_email, my_permission_id FROM sync_state").fetchone()
    return Own(state["account_email"], permission_id or state["my_permission_id"],
               frozenset(row[0] for row in conn.execute("SELECT value FROM trusted_identities WHERE label = 'self'")))


def entries(conn: sqlite3.Connection, file_id: str) -> list[Entry]:
    """Everyone with access to one item, as of the last sync."""
    return [tuple(row) for row in conn.execute(
        "SELECT permission_id, type, email_address, role FROM permissions WHERE file_id = ? AND deleted = 0", (file_id,))]


def learn(conn: sqlite3.Connection, permission_id: str | None = None) -> bool:
    """Save this account's id, and count every address that uses it as the owner's. Returns whether anything new was found.

    Without an id from Google, the one that owns this account's files is used.
    """
    if permission_id is None:
        row = conn.execute("SELECT p.permission_id FROM permissions p JOIN files f ON f.id = p.file_id WHERE f.owned_by_me = 1 AND p.role = 'owner'"
                           " GROUP BY p.permission_id ORDER BY COUNT(*) DESC LIMIT 1").fetchone()
        permission_id = row[0] if row else None
    if permission_id is None:
        return False
    conn.execute("UPDATE sync_state SET my_permission_id = ?", (permission_id,))
    found = [row[0] for row in conn.execute(
        "SELECT DISTINCT email_address FROM permissions WHERE permission_id = ? AND email_address IS NOT NULL"
        " AND email_address NOT IN (SELECT value FROM trusted_identities WHERE label = 'self')", (permission_id,))]
    for email in found:
        claim(conn, email)
    return bool(found)


def claim(conn: sqlite3.Connection, email: str) -> None:
    """Count an address as the owner's: always trusted, and never part of someone else."""
    from .auth import now_utc
    main = conn.execute("SELECT main FROM linked_addresses WHERE email = ?", (email,)).fetchone()
    if main:
        rest = [row[0] for row in conn.execute("SELECT email FROM linked_addresses WHERE main = ? AND email != ? ORDER BY email", (main[0], email))]
        conn.execute("DELETE FROM linked_addresses WHERE email = ?", (email,))
        if len(rest) == 1:
            conn.execute("DELETE FROM linked_addresses WHERE email = ?", rest)
        elif main[0] == email:
            conn.execute("UPDATE linked_addresses SET main = ? WHERE main = ?", (rest[0], email))
    conn.execute("INSERT INTO trusted_identities (match_type, value, label, level, created_at) VALUES ('email', ?, 'self', 'trusted', ?)"
                 " ON CONFLICT (value) DO UPDATE SET label = 'self', level = 'trusted'", (email, now_utc()))
