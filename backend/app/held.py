"""Access that can't be taken off an item, because a folder somebody else owns gives it.

Google passes a folder's sharing down to everything in it, including other people's files. The folder's own owner shows up on those
files as an editor. Neither can be removed on the file, so a change would fail there every time.
"""

import json
import sqlite3
from collections import defaultdict
from collections.abc import Iterable
from typing import Any, NamedTuple

RANK = {"reader": 0, "commenter": 1, "writer": 2, "fileOrganizer": 3, "organizer": 4}


class Holder(NamedTuple):
    folder_id: str | None  # None when Google doesn't show the folder.
    role: str  # What the folder gives. Its owner counts as an editor.
    whole: bool  # The folder gives at least as much as the item shows, so nothing would change here.

    def blocks(self, wanted: str | None) -> bool:
        """Whether lowering to `wanted`, or removing when it is None, can't do anything on the item itself."""
        return self.whole and self.keeps_more(wanted)

    def keeps_more(self, wanted: str | None) -> bool:
        return wanted is None or RANK.get(self.role, 9) > RANK[wanted]


class Folders:
    """The folders above each item, and what they give. Made once for many lookups."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.parents: dict[str, list[str]] = defaultdict(list)
        for file_id, parent_id in conn.execute("SELECT file_id, parent_id FROM file_parents ORDER BY parent_id"):
            self.parents[file_id].append(parent_id)
        self.about = {row[0]: (bool(row[1]), row[2]) for row in conn.execute("SELECT id, owned_by_me, owner_email FROM files WHERE is_folder = 1 AND drive_id IS NULL")}
        self.gives = {(row[0], row[1]): row[2] for row in conn.execute(
            "SELECT p.file_id, p.permission_id, p.role FROM permissions p JOIN files f ON f.id = p.file_id WHERE f.is_folder = 1 AND p.deleted = 0")}

    def holder(self, row: Any) -> Holder | None:
        """Who holds the access in `row`, which is a permission where it seems to start. None when it can be changed there."""
        nearest = mine_above = None
        level, seen = [row["file_id"]], {row["file_id"]}
        while level:
            level = [parent for item in level for parent in self.parents.get(item, ()) if parent not in seen]
            seen.update(level)
            for folder in level:
                mine, owner = self.about.get(folder, (True, None))
                role = self.gives.get((folder, row["permission_id"]))
                if mine:
                    if role and RANK.get(role, 9) >= RANK.get(row["role"], 9):
                        mine_above = mine_above or folder  # Changing that folder settles it.
                    continue
                nearest = nearest or folder
                if role is None and row["type"] == "user" and owner and owner == row["email_address"]:
                    role = "owner"
                if role:
                    role = "writer" if role == "owner" else role
                    return Holder(folder, role, bool(row["inherited"]) or RANK.get(role, 9) >= RANK.get(row["role"], 9))
        # Google says it comes from above, but doesn't show who is on that folder, or not even the folder.
        return Holder(nearest, row["role"], True) if row["inherited"] and not mine_above else None

    def unsure(self, row: Any, root: str | None) -> bool:
        """Whether the last sync can't rule out that the access in `row` comes from above: a folder isn't shown, isn't yours, or has the same person on it."""
        level, seen = [row["file_id"]], {row["file_id"]}
        while level:
            above = []
            for item in level:
                parents = self.parents.get(item, [])
                if not parents or any(parent != root and parent not in self.about for parent in parents):
                    return True
                above += [parent for parent in parents if parent != root and parent not in seen]
            seen.update(above)
            if any((folder, row["permission_id"]) in self.gives or not self.about[folder][0] for folder in above):
                return True
            level = above
        return False


def places(conn: sqlite3.Connection, rows: Iterable[Any] | None = None) -> set[tuple[str, str]]:
    """Every (item, permission) that seems to start at an item but can't be removed there."""
    folders = Folders(conn)
    if rows is None:
        rows = conn.execute("SELECT p.* FROM permissions p JOIN files f ON f.id = p.file_id WHERE p.deleted = 0 AND p.role != 'owner' AND f.drive_id IS NULL"
                            " AND COALESCE(p.source_file_id, p.file_id) = p.file_id AND EXISTS (SELECT 1 FROM file_parents x WHERE x.file_id = p.file_id)")
    return {(row["file_id"], row["permission_id"]) for row in rows if (holder := folders.holder(row)) and holder.whole}


def listed(conn: sqlite3.Connection) -> str:
    """The same as one JSON value, for a query that compares it with HELD."""
    return json.dumps([" ".join(pair) for pair in places(conn)])


# Whether the access in `p` starts at a place in the list given as a parameter.
HELD = "COALESCE(p.source_file_id, p.file_id) || ' ' || p.permission_id IN (SELECT value FROM json_each(?))"
