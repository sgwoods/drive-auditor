"""Moving this account's own files into a folder of its own, and putting them back.

Google gives a file the sharing of the folder it is in. So a move ends the access that came from the old folder, adds what the new folder
gives, and keeps what was given on the file itself. Only things this account owns are ever moved. A folder that holds anything of someone
else's stays where it is, because that would move with it. Only remediation.py runs this.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from . import copies, dates, filing, held, names, own, sync
from .drive_client import DriveError
from .sync import FOLDER

SHORT = {"reader": "can view", "commenter": "can comment", "writer": "can edit"}
STILL = "Check this one."
LOOSE = "Orphaned"  # The owner's own name for the folder that gathers files which are in none.
STOPS = dates.STOPS
LATER = f"{STILL} It moved, but Drive hadn't been asked again who can open it. Refresh it to check."


@dataclass
class Move:
    """One thing to move. With `to` empty it goes to the new folder, below the folders in `trail`."""
    row: Any
    old: str | None
    to: str | None = None
    trail: list[tuple[str, str]] = field(default_factory=list)
    reason: str | None = None  # Why it stays, if it does.
    about: dict[str, Any] = field(default_factory=dict)
    roles: dict[str, str] = field(default_factory=dict)  # See Looked.roles.


@dataclass
class Looked:
    """What Drive just said about everyone on some files that are in no known folder."""
    direct: set[str] = field(default_factory=set)  # Everyone was added to the file itself, so it isn't in a folder that isn't shown.
    unclear: set[str] = field(default_factory=set)  # Drive doesn't say where some of the access comes from.
    roles: dict[str, dict[str, str]] = field(default_factory=dict)  # For each file, what people added to the file itself can do without its folder.


def _from_folder(entry: dict[str, Any]) -> bool | None:
    """Whether any of this access comes from a folder. None if Drive doesn't say."""
    details = entry.get("permissionDetails") or []
    return any(detail.get("inherited") for detail in details) if details else None


def on_the_file(permissions: list[dict[str, Any]]) -> dict[str, str]:
    """What each person added to the file itself was given there, which may be less than what a folder gives them."""
    found = {}
    for entry in permissions:
        given = [detail["role"] for detail in entry.get("permissionDetails") or [] if not detail.get("inherited") and detail.get("role")]
        if given:
            found[entry["id"]] = max(given, key=lambda role: own.RANK.get(role, 0))
    return found


def where_from(permissions: list[dict[str, Any]]) -> str:
    """Where the access of everyone but the owner comes from: `direct`, `folder` or `unclear`. The owner of a folder always gets in through it."""
    answers = [_from_folder(entry) for entry in permissions if entry["role"] != "owner" and not entry.get("deleted")]
    return "folder" if True in answers else "unclear" if None in answers or not permissions else "direct"


def _row(conn: sqlite3.Connection, file_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM files WHERE id = ? AND trashed = 0", (file_id,)).fetchone()


def _parent(conn: sqlite3.Connection, file_id: str) -> str | None:
    row = conn.execute("SELECT parent_id FROM file_parents WHERE file_id = ? ORDER BY parent_id LIMIT 1", (file_id,)).fetchone()
    return row[0] if row else None


def _root(conn: sqlite3.Connection) -> str:
    return conn.execute("SELECT root_folder_id FROM sync_state").fetchone()[0]


def outside(row: sqlite3.Row) -> bool:
    """Whether this is a folder of the owner's that's in no folder, or something inside one.

    Google keeps what it backs up from computers and USB drives in folders like these, and has no documented way to tell them from others.
    Moving or renaming anything there could upset the backup, so all of it is left alone.
    """
    return not row["drive_id"] and (row["full_path"] or "").startswith("[Orphaned]/") and (bool(row["is_folder"]) or row["depth"] > 1)


class Outside:
    """Whether something is outside My Drive right now, as Drive sees it. An old preview or sync can't tell."""

    def __init__(self, conn: sqlite3.Connection, client: Any):
        self._root, self._client = _root(conn), client
        self._known: dict[str, bool] = {}  # For each folder, for the length of one run.

    def holds(self, folder_id: str) -> bool:
        """Whether this folder is one of the owner's that's in no folder, or is inside one."""
        seen: list[str] = []
        place, answer = folder_id, False
        while place != self._root and place not in seen:
            if place in self._known:
                answer = self._known[place]
                break
            seen.append(place)
            try:
                found = self._client.move_details(place)
            except DriveError as exc:
                if exc.status in (403, 404) and not exc.reasons & STOPS:
                    break  # Somebody else's folder, which this account can't see.
                raise
            above = found.get("parents") or []
            if found.get("driveId") or not above:
                answer = bool(found.get("ownedByMe")) and not found.get("driveId")
                break
            place = above[0]
        self._known.update(dict.fromkeys(seen, answer))
        return answer


OUTSIDE = "This is in a folder outside My Drive, which may be a backup of a computer, so it was left "


def _holds_others(conn: sqlite3.Connection, row: sqlite3.Row) -> bool:
    return bool(row["is_folder"]) and any(not inside["owned_by_me"] for inside in copies.contents(conn, [row["id"]]))


def _maybe_hidden(conn: sqlite3.Connection, row: sqlite3.Row) -> str | None:
    """Why something with no known folder may really be in one that this account can't open. Google doesn't say when that is so."""
    if row["depth"] != 1 or not (row["full_path"] or "").startswith("[Orphaned]/"):
        return None
    if _parent(conn, row["id"]):
        return "hidden_folder"
    others = conn.execute("SELECT 1 FROM permissions WHERE file_id = ? AND role != 'owner' AND deleted = 0 LIMIT 1", (row["id"],)).fetchone()
    return "maybe_hidden" if others or not row["permissions_known"] else None


def _ends(conn: sqlite3.Connection, row: sqlite3.Row) -> str | None:
    """Why moving a file wouldn't end anybody's access. What Drive said about each person just now is in `inherited`."""
    if row["is_folder"]:
        return "hidden_folder"
    others = [bool(one[0]) for one in conn.execute("SELECT inherited FROM permissions WHERE file_id = ? AND role != 'owner' AND deleted = 0", (row["id"],))]
    return None if any(others) else "added_directly"


def choose(conn: sqlite3.Connection, file_ids: list[str], end_hidden: bool = False, looked: Looked | None = None) -> list[Move]:
    """What was ticked, where this account owns it, and what it owns inside other people's folders that were ticked.

    A loose file that others can open moves only if Drive said that they were all added to the file itself. With `end_hidden`, files that may be
    in a folder this account can't see are moved too, which ends the access that folder gives.
    """
    looked = looked or Looked()
    found: dict[str, Move] = {}
    seen: set[str] = set()

    def visit(row: sqlite3.Row, trail: list[tuple[str, str]], ticked: bool) -> None:
        if row["id"] in seen:
            return
        seen.add(row["id"])
        move = Move(row, _parent(conn, row["id"]), trail=trail)
        if row["drive_id"]:
            move.reason = "in_shared_drive"
        elif outside(row):
            move.reason = "outside_my_drive"
        elif row["owned_by_me"]:
            move.reason = _maybe_hidden(conn, row)
            if move.reason == "maybe_hidden" and not row["is_folder"] and row["id"] in looked.direct:
                move.reason, move.about["direct"] = None, True
            elif move.reason and end_hidden and not row["is_folder"]:
                move.reason, move.about["ending"], move.about["unclear"] = None, True, row["id"] in looked.unclear
                move.roles = looked.roles.get(row["id"], {})
            if move.old is None:
                move.about["loose"] = True
            move.reason = move.reason or ("holds_others" if _holds_others(conn, row) else None)
        elif not row["is_folder"]:
            move.reason = "not_yours"
        else:
            below = trail if ticked else [*trail, (row["id"], row["name"])]
            for child in conn.execute("SELECT f.* FROM file_parents p JOIN files f ON f.id = p.file_id WHERE p.parent_id = ? AND f.trashed = 0"
                                      " ORDER BY f.name, f.id", (row["id"],)).fetchall():
                if child["owned_by_me"] or child["is_folder"]:
                    visit(child, below, False)
            return
        found[row["id"]] = move

    rows = [row for file_id in file_ids if (row := _row(conn, file_id))]
    for row in sorted(rows, key=lambda row: (row["depth"], row["full_path"] or "")):
        visit(row, [], True)
    # Something inside a folder that moves goes along with it.
    moving = [move.row["id"] for move in found.values() if move.row["is_folder"] and not move.reason]
    along = {row["id"] for row in copies.contents(conn, moving)} if moving else set()
    return [move for file_id, move in found.items() if file_id not in along]


def loose(conn: sqlite3.Connection) -> list[Move]:
    """What this account owns that is in no folder. Google also hides a folder this account can't open, so anything that may be in one stays."""
    twins: dict[tuple[str, int], str] = {}
    for row in conn.execute("SELECT f.name, f.size_bytes, f.full_path FROM files f WHERE f.owned_by_me = 1 AND f.trashed = 0 AND f.size_bytes > 0"
                            " AND f.full_path LIKE '/%' ORDER BY f.full_path DESC"):
        twins[row["name"], row["size_bytes"]] = row["full_path"]
    found = []
    for row in conn.execute("SELECT f.* FROM files f"
                            " WHERE f.owned_by_me = 1 AND f.trashed = 0 AND f.drive_id IS NULL AND f.depth = 1 AND f.full_path LIKE '[Orphaned]/%'"
                            " ORDER BY f.name, f.id").fetchall():
        reason = "outside_my_drive" if outside(row) else _maybe_hidden(conn, row)
        found.append(Move(row, None, reason=reason, about={"twin": twins.get((row["name"], row["size_bytes"]))}))
    return found


def leave_hidden(conn: sqlite3.Connection, move: Move, looked: Looked | None = None) -> None:
    """Let a loose file move although it may be in a folder this account can't see, if that ends the access the folder gives."""
    if move.reason == "maybe_hidden":
        move.reason = _ends(conn, move.row)
        move.about["ending"] = True
        move.roles = looked.roles.get(move.row["id"], {}) if looked else {}


def maybe_hidden(conn: sqlite3.Connection, file_ids: list[str]) -> list[str]:
    """Which of these have to be asked about in Drive before they can leave a folder this account can't see."""
    return [file_id for file_id in file_ids if (row := _row(conn, file_id)) and _maybe_hidden(conn, row)]


def undo(conn: sqlite3.Connection, job_id: str) -> list[Move]:
    """Everything an earlier run moved, back to where it was."""
    found = []
    for past in conn.execute("SELECT m.*, i.status FROM job_moves m JOIN job_items i ON i.job_id = m.job_id AND i.file_id = m.file_id"
                             " WHERE m.job_id = ? AND i.status IN ('succeeded', 'started') AND i.action = 'move_file' ORDER BY i.id", (job_id,)).fetchall():
        row = _row(conn, past["file_id"])
        if row is None:
            continue
        old = _parent(conn, row["id"])
        folder = _row(conn, past["old_parent"]) if past["old_parent"] else None
        at_root = past["old_parent"] == _root(conn)
        reason = ("unconfirmed" if past["status"] == "started" else "outside_my_drive" if outside(row) or folder is not None and outside(folder) else "no_old_folder" if not past["old_parent"] else "moved_since" if old != past["new_parent"]
                  else None if at_root else "old_folder_gone" if folder is None else "old_folder_hidden" if not folder["permissions_known"]
                  else "not_yours" if not row["owned_by_me"] else "holds_others" if _holds_others(conn, row) else None)
        found.append(Move(row, old, to=past["old_parent"], reason=reason))
    return found


def why_not_into(conn: sqlite3.Connection, folder_id: str) -> str | None:
    """Why something can't be moved to a folder the owner chose."""
    if folder_id == _root(conn):
        return None
    row = _row(conn, folder_id)
    if row is None or not row["is_folder"]:
        return "This folder isn't in your last sync. Press Update, then choose it again."
    if not row["owned_by_me"] or not (row["full_path"] or "").startswith("/"):
        return "Choose a folder of your own in My Drive."
    return None


def check_target(conn: sqlite3.Connection, moves: list[Move], folder_id: str) -> None:
    """Mark what is already in the chosen folder, and any folder that would end up inside itself."""
    above, current = set(), folder_id
    while current and current not in above:
        above.add(current)
        current = _parent(conn, current) or ""
    for move in moves:
        move.to = folder_id
        if move.reason is None:
            move.reason = "inside_itself" if move.row["id"] in above else "already_there" if move.old == folder_id and not move.trail else None


def _gives(conn: sqlite3.Connection, folder_id: str | None) -> dict[str, dict[str, Any]]:
    """Who gets access to whatever is put in a folder."""
    if not folder_id:
        return {}
    given = {row["permission_id"]: dict(row) for row in conn.execute("SELECT * FROM permissions WHERE file_id = ? AND deleted = 0", (folder_id,))}
    folder = _row(conn, folder_id)
    for entry in list(given.values()):
        if entry["role"] == "owner":
            if folder is None or folder["owned_by_me"]:
                del given[entry["permission_id"]]
            else:
                entry["role"] = "writer"  # A folder's owner can edit what others put in it.
    return given


def access(conn: sqlite3.Connection, moves: Iterable[Move], keep: dict[str, str] | None = None) -> None:
    """`keep` says who gets access back after the move, and up to what. Work out who loses, gains and keeps access to each thing, and what has to be true of the new folder when it runs."""
    stuck, me = held.places(conn), own.load(conn)
    cache: dict[str | None, dict[str, dict[str, Any]]] = {}
    lists: list[list[dict[str, Any]]] = []

    def person(entry: dict[str, Any], role: str) -> dict[str, Any]:
        return {"id": entry["permission_id"], "type": entry["type"], "role": role, "email": entry["email_address"], "domain": entry["domain"],
                "name": entry["display_name"], "me": me.is_this_account(entry["permission_id"], entry["email_address"]), "items": 0}

    for move in moves:
        if move.reason:
            continue
        given = cache.setdefault(move.to, _gives(conn, move.to))
        file_id = move.row["id"]
        loses, keeps, losing, on = [], [], [], set()
        for row in conn.execute("SELECT * FROM permissions WHERE file_id = ? AND deleted = 0 AND role != 'owner'", (file_id,)):
            entry, key = dict(row), row["permission_id"]
            on.add(key)
            above = bool(row["inherited"]) or move.old is not None and (row["source_file_id"] not in (None, file_id) or (file_id, key) in stuck)
            new = given.get(key)
            less = above and (new is None or own.RANK.get(new["role"], 0) < own.RANK.get(row["role"], 0))
            if less and row["type"] in ("user", "group") and row["email_address"]:
                losing.append({**person(entry, row["role"]), "to": new["role"] if new else None, "expires": row["expiration_time"]})
                # Adding someone back can't keep an end date, and would make their access permanent.
                role = _up_to(keep[key], row["role"]) if keep and key in keep and not row["expiration_time"] else None
                if role and (new is None or own.RANK[role] > own.RANK.get(new["role"], 0)):
                    keeps.append({**person(entry, role), "kept": True, **({"was": row["role"]} if role != row["role"] else {})})
                    continue
            if above and new is None:
                loses.append(person(entry, row["role"]))
            else:
                stays = None if above else move.roles.get(key, row["role"])
                role = max((one for one in (stays, new["role"] if new else None) if one), key=lambda one: own.RANK.get(one, 0))
                keeps.append({**person(entry, role), **({"was": row["role"]} if role != row["role"] else {})})
        gains = [person(entry, entry["role"]) for key, entry in given.items() if key not in on]
        gains, keeps, loses, losing = ([one for one in people if not one["me"]] for people in (gains, keeps, loses, losing))
        lists += [gains, keeps, loses, losing]
        move.about |= {"losing": losing, "gains": gains, "keeps": keeps, "loses": loses, "known": bool(move.row["permissions_known"]), "allowed": {key: entry["role"] for key, entry in given.items()}}
    emails = {one["email"] for people in lists for one in people if one["email"]}
    called = names.best(conn, {email: [email] for email in emails})
    for people in lists:
        for one in people:
            one["name"] = called.get(one["email"]) or one["name"]
        people.sort(key=lambda one: (one["type"] == "user", -own.RANK.get(one["role"], 0), (one["name"] or one["email"] or "").lower()))


def _called(people: list[dict[str, Any]]) -> str:
    names = [one["email"] or one["domain"] or "anyone with the link" for one in people]
    text = ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
    return text[0].upper() + text[1:] if text.startswith("anyone") else text


def _up_to(role: str, had: str) -> str:
    """What the owner chose, but never more than they had."""
    return min(role, "writer" if own.RANK.get(had, 0) > own.RANK["writer"] else had, key=lambda one: own.RANK[one])


def _less(keeps: list[dict[str, Any]], now: dict[str, str], before: dict[str, str]) -> list[dict[str, Any]]:
    """Who can do less now than just before the move, and than the preview said."""
    return [one for one in keeps if one["id"] in now and own.RANK.get(now[one["id"]], 0) < min(own.RANK.get(one["role"], 0), own.RANK.get(before[one["id"]], 0))]


class Mover:
    """Moves the things of one run, one at a time, after looking at each in Drive itself."""

    def __init__(self, conn: sqlite3.Connection, client: Any, target: dict[str, Any]):
        self._conn, self._client, self._target = conn, client, target
        self._outside = Outside(conn, client)
        self._fresh: set[str] = set()  # What this run moved without stopping since, so nobody had time to change its sharing by hand.
        self._gives: dict[str, str] = {}  # What the new folder gave each person, just before the move.
        self._placed = False  # Whether this run has its folder yet.
        self._unsure = False  # Drive never said how adding a description ended.
        self._people: set[str] | None = None
        self._copier = copies.Copier(conn, client)  # It finds or makes folders, and adds what is new to the local list.

    def _ended(self, file_id: str, about: dict[str, Any]) -> str:
        """Ask Drive who can open this now, and say where that differs from the preview. Only those who could open it just before the move count."""
        added = about.get("add") or []
        try:
            now = {entry["id"]: entry["role"] for entry in self._client.current_access(file_id)[2] if not entry.get("deleted")}
        except DriveError:
            missing = [{"email": one["emailAddress"]} for one in added if one.get("problem") or not one.get("done")]
            return (f"{STILL} It moved, but Drive couldn't be asked who can open it now. Refresh it to check."
                    + (f" {_called(missing)} couldn't be added back, so share it with them in Drive if they should have it." if missing else ""))
        before = about.get("before")
        if before is None:
            before = {one["id"]: one.get("was") or one["role"] for one in (*about["keeps"], *about["loses"])}
        keeps, loses = ([one for one in about[part] if one["id"] in before] for part in ("keeps", "loses"))
        still, gone = [one for one in loses if one["id"] in now], [one for one in keeps if one["id"] not in now]
        less = _less(keeps, now, before)
        said = []
        for one in added:
            if one.get("problem"):
                said.append(f"{one['emailAddress']} couldn't be added back. {one['problem']}")
        stopped = [{"email": one["emailAddress"]} for one in added if not one.get("done")]
        if stopped:
            said.append(f"{_called(stopped)} can't open this unless the new folder lets them in, because this was stopped before they were added back.")
        def with_role(one: dict[str, Any]) -> dict[str, str]:
            return {"email": f"{one['emailAddress']} ({SHORT.get(now.get(one['id'], ''), 'no access')})"}
        left = [with_role(one) for one in added if one.get("left") and one.get("why") != "unknown"]
        lower = [with_role(one) for one in added if one.get("left") and one.get("why") == "unknown"]
        if lower:
            said.append(f"{_called(lower)} can do less now than you chose. Drive doesn't say whether someone changed that after the move, so it was left alone. Change it in Drive if they should have more.")
        if left:
            said.append(f"{_called(left)} kept the lower access they have now, because it was changed after this run began.")
        unsure = [{"email": one["emailAddress"]} for one in added if one.get("shown") and not one.get("sure") and one["id"] in now]
        if unsure:
            said.append(f"Drive still shows {_called(unsure)} with the access they had, so nothing was added. Google may need a moment, so refresh this later to be sure.")
        explained = {one["id"] for one in added if one.get("problem") or not one.get("done") or one.get("left")}
        gone, less = ([one for one in people if one["id"] not in explained] for people in (gone, less))
        late = [one for one in gone if one.get("kept")]
        gone = [one for one in gone if not one.get("kept")]
        if late:
            said.append(f"{_called(late)} can't open this yet, although Drive accepted adding them back. Google may need a moment, so refresh it to check.")
        if gone:
            said.append(f"{_called(gone)} can't open this any more, because that came from the folder it was in. Share it with them again in Drive if they should.")
        if less:
            said.append(f"{_called(less)} can do less with this now, because the rest came from the folder it was in.")
        if still:
            said.append(f"{_called(still)} can still open this. Google may need a moment, so refresh it, then remove them there.")
        if said:
            return " ".join((STILL, *said))
        if about.get("unclear") and keeps and all(now.get(key) == role for key, role in before.items()):
            # Either everyone was added to the file itself, or Drive hasn't caught up. Nothing in the answer tells which.
            return "Drive still shows the same people as before the move. Google may need a moment, so refresh this later to be sure."
        if loses:
            return "Checked in Drive: the access you wanted to end is gone."
        return "Checked in Drive: everyone you meant to keep can still open it." if keeps else ""

    def _place(self, planned: sqlite3.Row) -> str:
        """The folder this goes in, made now if needed."""
        place = planned["to_id"]
        if place is None:
            place = self._copier._folder(self._target["new"], self._target["tag"], None)
        for folder_id, name in json.loads(planned["trail"]):
            place = self._copier._folder(name, copies._short("moved", place, folder_id), place)
        return str(place)

    def _why_not_here(self, place: str, allowed: dict[str, str]) -> str | None:
        """The new folder can't be in the trash, and can't give anyone more than the preview showed. A new folder must be shared with nobody."""
        self._gives = {}
        if place == _root(self._conn):
            return None
        try:
            if self._client.move_details(place).get("trashed"):
                return "The folder to move this into is in Drive's trash, or inside a folder that is. Google deletes what's in the trash after 30 days, so nothing was moved into it."
            owned, _, permissions = self._client.current_access(place)
        except DriveError as exc:
            if exc.status in (403, 404) and not exc.reasons & STOPS:
                return "The folder to move this into is gone, or Google doesn't show who can open it."
            raise

        def more(entry: dict[str, Any]) -> bool:
            if entry.get("deleted") or owned and entry["role"] == "owner":
                return False
            role = "writer" if entry["role"] == "owner" else entry["role"]  # What a folder's owner can do with other people's files in it.
            shown = allowed.get(entry["id"])
            return shown is None or own.RANK.get(role, 9) > own.RANK.get(shown, -1)
        self._gives = {entry["id"]: entry["role"] for entry in permissions if not entry.get("deleted")}
        extra = [entry for entry in permissions if more(entry)]
        if not extra:
            return None
        who = extra[0].get("emailAddress") or ("anyone with the link" if extra[0]["type"] == "anyone" else "someone else")
        if extra[0]["id"] in allowed:
            return f"{who[0].upper()}{who[1:]} can do more in the new folder now than your preview showed, so nothing was moved into it."
        return f"The new folder is now shared with {who}, which your preview didn't show, so nothing was moved into it."

    def _holds_others(self, folder_id: str) -> bool:
        seen, queue = {folder_id}, [folder_id]
        while queue:
            for child in self._client.inside(queue.pop()):
                if not child.get("ownedByMe"):
                    return True
                if child["mimeType"] == FOLDER and child["id"] not in seen:
                    seen.add(child["id"])
                    queue.append(child["id"])
        return False

    def apply(self, item: sqlite3.Row, before_change: Callable[[], None]) -> tuple[str, str | None, dict[str, Any]]:
        status, message, live = self._move(item, before_change)
        kept = self._kept(item) if status == "succeeded" else None
        if kept:
            message = " ".join(filter(None, (message, self._describe(item["file_id"], kept)))) or None
        return status, message, live

    def _kept(self, item: sqlite3.Row) -> dict[str, Any] | None:
        """Save what is known about a file that was just filed with a suggested group."""
        row = self._conn.execute("SELECT about FROM job_moves WHERE job_id = ? AND file_id = ?", (item["job_id"], item["file_id"])).fetchone()
        kept: dict[str, Any] | None = json.loads(row[0]).get("kept")
        if kept:
            filing.record(self._conn, item["file_id"], kept, sync._now())
        return kept

    def _not_as_shown(self, file_id: str, about: dict[str, Any], old: str | None) -> str | None:
        """Why a file that may be in a folder nobody can see stays, judged by who can open it in Drive right now."""
        if not about.get("ending") and not about.get("direct"):
            return self._opened_by_others(file_id) if old is None else None
        try:
            permissions = self._client.current_access(file_id)[2]
        except DriveError as exc:
            if exc.status in (403, 404) and not exc.reasons & STOPS:
                return "Google doesn't show who can open this, so it was left where it is."
            raise
        shown = {one["id"] for one in (*about["loses"], *about["keeps"])}
        about["before"] = {entry["id"]: entry["role"] for entry in permissions if entry["role"] != "owner" and not entry.get("deleted")}
        new = [entry for entry in permissions if entry["role"] != "owner" and not entry.get("deleted") and entry["id"] not in shown
               and not own.load(self._conn).is_this_account(entry["id"], entry.get("emailAddress"))]
        if not permissions or new:
            return "Someone your preview didn't show can open this now, so it was left where it is. Press Update, then open the preview again."
        if about.get("direct") and where_from(permissions) != "direct":
            return "This may be in a folder you can't see now, which lets other people in, so it was left where it is. Press Update, then open the preview again."
        return None

    def _opened_by_others(self, file_id: str) -> str | None:
        """Why a file that is meant to be private isn't, as Drive sees it now. An old sync can't tell."""
        try:
            _, _, permissions = self._client.current_access(file_id)
        except DriveError as exc:
            if exc.status in (403, 404) and not exc.reasons & STOPS:
                return "Google doesn't show who can open this, so it was left where it is."
            raise
        if not permissions:
            return "Google doesn't show who can open this, so it was left where it is."
        if any(entry["role"] != "owner" and not entry.get("deleted") for entry in permissions):
            return ("Other people can open this now, so it may be in a folder of someone else's that you can't see. It was left where it is."
                    " Press Update, remove their access if you don't need it, then try again.")
        return None

    def _describe(self, file_id: str, kept: dict[str, Any]) -> str | None:
        """Put the same details in Drive, if nobody wrote a description there. The file has moved either way, so a problem here is only a note."""
        if self._unsure or self._conn.execute("SELECT no_descriptions FROM sync_state").fetchone()[0]:
            return None
        if self._people is None:
            self._people = filing.known_people(self._conn)
        text = filing.description(kept, self._people)
        failed = "Its original details are saved on this Mac, but couldn't be added to its description in Drive."
        try:
            if self._opened_by_others(file_id):
                return "Other people may be able to open this now, so its original details are saved only on this Mac."
            now = self._client.described(file_id)
            if now.get("description") == text:
                self._conn.execute("UPDATE filed SET in_drive = 1 WHERE file_id = ?", (file_id,))
                return None
            if (now.get("description") or "").strip() or not now.get("ownedByMe") or not (now.get("capabilities") or {}).get("canEdit"):
                return None
        except DriveError:
            return failed
        try:
            after = self._client.describe(file_id, text, now["modifiedTime"])
        except DriveError:
            # It may have worked without an answer, so the date still has to be compared before another file gets one.
            try:
                again = self._client.described(file_id)
            except DriveError:
                self._unsure = True
                return failed
            if again.get("description") != text:
                return failed
            after = again["modifiedTime"]
        self._conn.execute("UPDATE filed SET in_drive = 1 WHERE file_id = ?", (file_id,))
        if copies._moment(after) == copies._moment(now["modifiedTime"]):
            return None
        self._conn.execute("UPDATE sync_state SET no_descriptions = 1")
        return "Adding a description changed this file's date in Drive, so Drive Auditor won't add any more. Original details are still saved on this Mac."

    def _move(self, item: sqlite3.Row, before_change: Callable[[], None]) -> tuple[str, str | None, dict[str, Any]]:
        file_id = item["file_id"]
        planned = self._conn.execute("SELECT * FROM job_moves WHERE job_id = ? AND file_id = ?", (item["job_id"], file_id)).fetchone()
        about = json.loads(planned["about"])
        try:
            found = self._client.move_details(file_id)
        except DriveError as exc:
            if exc.status == 404:
                return "skipped", "This is gone, or you can no longer open it." + self._left_out(item, about), {}
            raise
        parents = found.get("parents") or []
        if item["status"] == "started" and planned["new_parent"] and planned["new_parent"] in parents:
            self._keep(item, planned["id"], about)
            return self._moved(file_id, about, "Confirmed after an interruption. ")
        if not found.get("ownedByMe") or found.get("driveId"):
            return "skipped", "You don't own this any more, so it was left where it is." + self._left_out(item, about), {}
        if found.get("trashed"):
            return "skipped", "This is in Drive's trash now." + self._left_out(item, about), {}
        if parents != ([planned["old_parent"]] if planned["old_parent"] else []):
            return "skipped", "This has been moved since your last sync. Press Update, then try again." + self._left_out(item, about), {}
        if self._outside.holds(file_id if found["mimeType"] == FOLDER else parents[0] if parents else _root(self._conn)):
            return "skipped", f"{OUTSIDE}where it is.", {}
        if planned["to_id"] and self._outside.holds(planned["to_id"]):
            return "skipped", "The folder to move this into is outside My Drive now, and may be a backup of a computer, so nothing was moved into it.", {}
        if not (found.get("capabilities") or {}).get("canMoveItemWithinDrive"):
            return "skipped", "Google doesn't let you move this.", {}
        if found["mimeType"] == FOLDER and self._holds_others(file_id):
            return "skipped", "Someone else has files in this folder, and they would move with it, so it was left where it is.", {}
        if not self._placed and (problem := self._not_as_shown(file_id, about, planned["old_parent"])):
            return "skipped", problem, {}  # Before a new folder is made, so a run that moves nothing leaves no empty one.
        place = self._place(planned)
        self._placed = True
        problem = self._why_not_here(place, about["allowed"])
        if problem is None:  # Last, so as little time as possible passes before the move.
            problem = self._not_as_shown(file_id, about, planned["old_parent"])
        if problem:
            return "skipped", problem, {}
        # Saved before Drive is asked, so an interrupted move can be recognised, and any move can be undone.
        if item["status"] == "started" and about.get("modified") and found.get("modifiedTime") and copies._moment(about["modified"]) != copies._moment(found["modifiedTime"]):
            about["unsure"] = found["modifiedTime"]  # An earlier try got no answer. That or an edit altered the date, and nothing here can tell which.
        else:
            about["modified"] = found.get("modifiedTime")
        self._conn.execute("UPDATE job_moves SET new_parent = ?, about = ? WHERE id = ?", (place, json.dumps(about), planned["id"]))
        kept = {one["id"]: one["role"] for one in about["keeps"] if one.get("kept")}
        if kept:
            live = {entry["id"]: entry for entry in self._client.current_access(file_id)[2] if not entry.get("deleted")}
            about["before"] = {key: entry["role"] for key, entry in live.items() if entry["role"] != "owner"}
            # Someone taken off since the preview stays off.
            about["add"] = [{**{name: live[key][name] for name in ("id", "type", "role", "emailAddress")}, "give": _up_to(role, live[key]["role"]),
                             "to": self._gives.get(key), "own": on_the_file([live[key]]).get(key), "told": _from_folder(live[key]) is not None,
                             "expires": live[key].get("expirationTime")}
                            for key, role in kept.items() if key in live and live[key]["type"] in ("user", "group") and live[key].get("emailAddress")]
        about["check"] = bool(about.get("ending") or about.get("direct") or kept)
        self._conn.execute("UPDATE job_moves SET about = ? WHERE id = ?", (json.dumps(about), planned["id"]))
        before_change()
        about["window"] = self._client.move_item(file_id, place, planned["old_parent"])
        about["moved"] = True
        self._fresh.add(file_id)
        about["look"] = bool(kept) or found["mimeType"].startswith("application/vnd.google-apps.") and found["mimeType"] != FOLDER
        self._conn.execute("UPDATE job_moves SET about = ? WHERE id = ?", (json.dumps(about), planned["id"]))
        self._keep(item, planned["id"], about)
        return self._moved(file_id, about)

    def _keep(self, item: sqlite3.Row, planned_id: int, about: dict[str, Any], last: bool = False) -> None:
        """Give people back the access that the owner chose to keep, unless they have it, or it was changed since. Each answer is saved at once, so a run
        that stops here goes on with the next person."""
        waiting = [one for one in about.get("add") or [] if not one.get("done")]
        if not waiting:
            return
        def save() -> None:
            self._conn.execute("UPDATE job_moves SET about = ? WHERE id = ?", (json.dumps(about), planned_id))
        try:
            live = {entry["id"]: entry for entry in self._client.current_access(item["file_id"])[2] if not entry.get("deleted")}
        except DriveError as exc:
            if exc.status not in (403, 404) or exc.reasons & STOPS:
                raise
            about["unread"] = not last  # `finish` tries once more.
            for one in waiting if last else ():
                one |= {"done": True, "problem": "Drive didn't show who could open this after it moved, so nobody was added."}
                self._log_kept(item, one)
            save()
            return
        about["unread"] = False
        first = item["file_id"] in self._fresh and not any("seen" in one for one in waiting)
        if first:
            for one in waiting:  # What the move left them with. A later change is one that differs from this.
                one["seen"] = live[one["id"]]["role"] if one["id"] in live else None
            save()
        for one in waiting:
            problem, now = None, live.get(one["id"])
            if now and own.RANK.get(now["role"], 9) >= own.RANK[one["give"]]:
                # Added to the file itself, or Drive hasn't caught up with the move. Asking could lower them, so `finish` looks again instead.
                one |= {"done": True, "shown": True, "sure": where_from([now]) == "direct"}
            elif now and not first and now["role"] not in (one.get("seen"), one.get("to"), one.get("own")):
                # Neither what the move left them with, nor what the new folder or the file itself gave. Without those, nobody can tell.
                one |= {"done": True, "left": now["role"], "why": "changed" if one.get("told") or own.RANK.get(one.get("seen"), -1) < own.RANK[one["give"]] and "seen" in one else "unknown"}
            if one.get("done"):
                save()
                continue
            try:
                if one.get("expires"):
                    raise DriveError("Their access had an end date, and adding them back would have made it permanent.", 400)
                about.setdefault("spans", []).append(self._client.add_back(item["file_id"], {key: one[key] for key in ("id", "type", "role", "emailAddress")}, one["give"])[1])
            except DriveError as exc:
                if exc.status is None or exc.status == 429 or exc.status >= 500 or exc.reasons & STOPS:
                    raise  # The run pauses, and tries this person again when it goes on.
                problem = ("Google won't add this address without sending an email, perhaps because it has no Google account." if "invalidSharingRequest" in exc.reasons else str(exc))
            one |= {"done": True, "problem": problem}
            save()
            self._log_kept(item, one)

    def _log_kept(self, item: sqlite3.Row, one: dict[str, Any]) -> None:
        self._conn.execute("INSERT INTO audit_log (job_id, timestamp, action, file_id, file_name, file_path, permission_id, target_type, target_email, old_role, new_role, status, error_message)"
                           " VALUES (?, ?, 'keep_access', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                           (item["job_id"], sync._now(), item["file_id"], item["file_name"], item["file_path"], one["id"], one["type"], one["emailAddress"], one["role"], one["give"],
                            "failed" if one.get("problem") else "succeeded", one.get("problem")))

    def _left_out(self, item: sqlite3.Row, about: dict[str, Any]) -> str:
        """Who an interrupted run had still to add back, when the file is no longer where the run put it."""
        waiting = [{"email": one["emailAddress"]} for one in about.get("add") or [] if not one.get("done")]
        if item["status"] != "started" or not waiting:
            return ""
        return (f" This run {'moved it' if about.get('moved') else 'may have moved it'} first, and then stopped before {_called(waiting)} could be added back, so they may have lost access."
                " Share it with them in Drive if they should have it.")

    def _still_missing(self, item: sqlite3.Row, move_id: int, about: dict[str, Any]) -> None:
        """Add back anyone who only seemed to have access because Drive hadn't caught up with the move, or whom it wouldn't show right after it."""
        seemed = [one for one in about.get("add") or [] if one.get("shown") and not one.get("sure")]
        if not seemed and not about.get("unread"):
            return
        try:
            if seemed:
                now = {entry["id"]: entry["role"] for entry in self._client.current_access(item["file_id"])[2] if not entry.get("deleted")}
                for one in seemed:
                    if own.RANK.get(now.get(one["id"]), -1) < own.RANK[one["give"]]:
                        one |= {"done": False, "shown": False}
            self._keep(item, move_id, about, last=True)
        except DriveError as exc:
            for one in about["add"]:
                if not one.get("done"):
                    one |= {"done": True, "problem": str(exc)}

    def settle(self, item: sqlite3.Row) -> tuple[str, str | None, dict[str, Any]] | None:
        """How a move that was interrupted and then stopped really ended. Only reads. Nothing while Drive can't say."""
        planned = self._conn.execute("SELECT * FROM job_moves WHERE job_id = ? AND file_id = ?", (item["job_id"], item["file_id"])).fetchone()
        about = json.loads(planned["about"])
        try:
            parents = self._client.move_details(item["file_id"]).get("parents") or []
            if planned["new_parent"] in parents:
                ended = self._moved(item["file_id"], about, "This had already moved when you stopped. ", reading=True)
                self._kept(item)
                return ended
        except DriveError as exc:
            return ("skipped", "This is gone, or you can no longer open it." + self._left_out(item, about), {}) if exc.status == 404 else None
        if parents != ([planned["old_parent"]] if planned["old_parent"] else []):
            return "skipped", "This is in another folder now." + self._left_out(item, about), {}
        return "skipped", "This hadn't moved when you stopped, so it's where it was.", {}

    def finish(self, job_id: str, sleep: Callable[[float], None]) -> None:
        """Look once more when everything has moved, because Google may need a moment: at who can open what left a folder nobody can see, and at the date of
        Docs, Sheets and Slides, which a move can change. A paused run does this when it ends."""
        waiting = [(row["id"], row["file_id"], json.loads(row["about"])) for row in self._conn.execute(
            "SELECT id, file_id, about FROM job_moves WHERE job_id = ? AND (json_extract(about, '$.look') OR json_extract(about, '$.check'))"
            " AND file_id IN (SELECT file_id FROM job_items WHERE job_id = ? AND status = 'succeeded')", (job_id, job_id))]
        if waiting:
            sleep(5)
        for move_id, file_id, about in waiting:
            if about.get("check"):
                self._still_missing(self._conn.execute("SELECT * FROM job_items WHERE job_id = ? AND file_id = ?", (job_id, file_id)).fetchone(), move_id, about)
                found = self._ended(file_id, about)
                for table in ("job_items", "audit_log"):
                    self._conn.execute(f"UPDATE {table} SET error_message = NULLIF(TRIM(REPLACE(error_message, ?, ?)), '') WHERE job_id = ? AND file_id = ? AND error_message IS NOT NULL",
                                       (LATER, found, job_id, file_id))
            note = self._same_date(file_id, about) if about.get("look") else ""
            self._conn.execute("UPDATE job_moves SET about = ? WHERE id = ?", (json.dumps({**about, "look": False, "check": False}), move_id))
            if note and note.strip() not in (self._conn.execute("SELECT error_message FROM job_items WHERE job_id = ? AND file_id = ?", (job_id, file_id)).fetchone()[0] or ""):
                self._conn.execute("UPDATE job_items SET error_message = TRIM(COALESCE(error_message, '') || ' ' || ?) WHERE job_id = ? AND file_id = ?",
                                   (note.strip(), job_id, file_id))
            self._copier._show(file_id, again=True)

    def _same_date(self, file_id: str, about: dict[str, Any], reading: bool = False) -> str:
        """Put the changed date back, but only if the move itself altered it. A later date is somebody's edit, and stays."""
        old = about.get("modified")
        if about.get("unsure"):
            return dates.unsure(old, about["unsure"])
        return dates.put_back(self._client, file_id, old, [about.get("window"), *about.get("spans", [])], reading)[1] if old else ""

    def _moved(self, file_id: str, about: dict[str, Any], note: str = "", reading: bool = False) -> tuple[str, str | None, dict[str, Any]]:
        """Read it again, so the lists show where it is and who can open it now. With `reading`, nothing in Drive is changed."""
        note += self._same_date(file_id, about, reading)
        self._copier._show(file_id, again=True)
        row = self._conn.execute("SELECT is_folder FROM files WHERE id = ?", (file_id,)).fetchone()
        if row is None or row[0]:  # Not listed here means it couldn't be read just now, so the next sync has to.
            self._conn.execute("UPDATE sync_state SET needs_full_sync = 1")  # Everything inside has new sharing too.
        if about.get("ending") or about.get("direct") or about.get("add") is not None:
            return "succeeded", (note + (self._ended(file_id, about) if reading else LATER)).strip() or None, {}
        on = {row[0] for row in self._conn.execute("SELECT permission_id FROM permissions WHERE file_id = ? AND deleted = 0", (file_id,))}
        still = [one["email"] or one["domain"] or "anyone with the link" for one in about["loses"] if one["id"] in on]
        if still:
            note += (f"Still open to {', '.join(still[:3])}{f' and {len(still) - 3} more' if len(still) > 3 else ''}. They may have been added to this directly,"
                     " or Google may need a moment. Refresh it, and remove them there if you want them out.")
        now = {row[0]: row[1] for row in self._conn.execute("SELECT permission_id, role FROM permissions WHERE file_id = ? AND deleted = 0", (file_id,))}
        less = _less(about.get("keeps", []), now, {one["id"]: one.get("was") or one["role"] for one in about.get("keeps", [])})
        if less:
            note += f"{' ' if still else ''}{_called(less)} can do less with this now, because the rest came from the folder it was in."
        return "succeeded", note.strip() or None, {}
