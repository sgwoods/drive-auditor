"""Plan, carry out and record changes to sharing, own copies and leaving files. This is the only module that changes Google Drive.

A plan is worked out from the last sync and saved as a dry run. Nothing reaches Drive until the owner confirms that plan.
Each item is read again from Drive just before it is changed, so an old sync can't cause a wrong change.
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from typing import Any

from . import copies, date_repair, dates, filing, folder_names, held, moves, names, own, photo_details, score, search, sync
from .config import Settings
from .drive_client import DriveError

RANK = {"reader": 0, "commenter": 1, "writer": 2}
ACTIVE = ("delete_permission", "update_permission", "check")
MOVING = ("move", "gather", "file_group", "move_back")
DONE = ("succeeded", "removed_via_parent", "changed_via_parent")
RECHECK_AFTER = (2, 5, 15, 30)
STOPS_THE_JOB = {"rateLimitExceeded", "userRateLimitExceeded", "sharingRateLimitExceeded", "dailyLimitExceeded"}
FULL = "storageQuotaExceeded"
LOOK_MOVES = 200  # The same for files that are moved to end hidden access, where it has to ask.
LOOK = 20  # How many places a preview asks Drive about, because somebody is waiting for it.
REFUSED = "Google refused"


class JobError(Exception):
    """A change can't be planned or started."""


class JobNotFound(JobError):
    """There is no such job."""


class Paused(Exception):
    """The job stopped early and can be continued."""


# Sharing on other people's things stays as it is, except for one of these. The tool can't tell for sure, so the owner says which.
REASONS = ("personal", "family", "direct")


@dataclass
class Request:
    """Whose access to change, and where. One of link, emails, domain or permission_id says whose."""
    action: str  # remove | change_role | copy | leave | copy_leave | abandon | add_me | move | gather | file_group | move_back | rename | rename_back | restore_dates
    new_role: str | None = None
    link: bool = False
    emails: list[str] = field(default_factory=list)
    domain: str | None = None
    permission_id: str | None = None
    file_ids: list[str] | None = None  # None means everywhere.
    owned_only: bool = False  # Only where the access starts on something this account owns.
    group: str | None = None  # Only for copies: everyone in one of the owner's own groups.
    reach: bool = False  # Only for copies: everything these people or this domain can open, not only what they own.
    skip_owners: list[str] = field(default_factory=list)  # Only for copies: leave out what these addresses own, unless it was ticked itself.
    others_reason: str | None = None  # Why sharing on other people's things may change: one of REASONS, confirmed by the owner for these items.

    to_folder: str | None = None  # Only for moves: a folder of this account's own.
    to_new: str | None = None  # Only for moves and file_group: the name of a new private folder.
    end_hidden: bool = False  # Only for move and file_group: also files that may be in a folder this account can't see, to end the access it gives.
    keep: dict[str, str] | None = None  # Only for move and file_group: who gets back the access that the move ends, by permission id, and up to what.
    any_date: bool = False  # Only for sharing changes: go on where the modified date can't be read first, so it may be lost.
    guesses: bool = False  # Only for restore_dates: only dates the owner has to judge: the day an item was created, or the one before an interrupted change.
    undo_job: str | None = None  # Only for move_back and rename_back: the run to put back.
    names: dict[str, str] | None = None  # Only for rename: the new name for each folder.

    def job_type(self) -> str:
        if self.action == "copy":
            return "copy_files"
        if self.action == "leave":
            return "leave_files"
        if self.action in ("add_me", "copy_leave", "abandon", "move", "gather", "file_group", "move_back", "rename", "rename_back", "restore_dates"):
            return self.action
        if self.action == "change_role":
            return "change_role"
        return "revoke_anyone" if self.link else "remove_domain" if self.domain else "remove_user"


def _check(request: Request) -> None:
    if request.action in ("rename", "rename_back"):
        wanted = Request("rename", names=request.names) if request.action == "rename" else Request("rename_back", undo_job=request.undo_job)
        if request != wanted or not (request.names or request.undo_job) or any(not name.strip() or len(name) > 200 for name in (request.names or {}).values()):
            raise JobError("Choose which folders to rename, and a name for each.")
        return
    if request.action in MOVING:
        wanted = {"move": Request("move", file_ids=request.file_ids, to_folder=request.to_folder, to_new=request.to_new, end_hidden=request.end_hidden, keep=request.keep), "gather": Request("gather"),
                  "file_group": Request("file_group", file_ids=request.file_ids, to_new=request.to_new, end_hidden=request.end_hidden, keep=request.keep),
                  "move_back": Request("move_back", undo_job=request.undo_job)}[request.action]
        if request != wanted or request.action == "move" and (not request.file_ids or bool(request.to_folder) == bool((request.to_new or "").strip())) \
                or request.action == "file_group" and not (request.file_ids and (request.to_new or "").strip()) \
                or request.action == "move_back" and not request.undo_job:
            raise JobError("Choose what to move, and where to.")
        if set((request.keep or {}).values()) - {"reader", "writer"}:
            raise JobError("Choose whether each person stays as a viewer or an editor.")
        return
    if request.action == "restore_dates":
        if not request.file_ids or request != Request("restore_dates", file_ids=request.file_ids, guesses=request.guesses):
            raise JobError("Choose which dates to put back.")
        return
    if request.to_folder or request.to_new or request.undo_job or request.names or request.end_hidden or request.guesses or request.keep:
        raise JobError("Choose what to change.")
    if request.action == "copy":
        chosen = (request.emails, request.domain) if request.reach else (request.emails, request.group, request.file_ids)
        if sum(map(bool, chosen)) != 1 or sum(map(bool, (request.emails, request.group, request.file_ids, request.domain))) != 1 or request.link \
                or request.domain and not request.reach \
                or request.permission_id or request.new_role or request.owned_only:
            raise JobError("Choose whose files to copy, or which files.")
        return
    if request.action in ("leave", "copy_leave", "abandon"):
        if not request.file_ids or request != Request(request.action, file_ids=request.file_ids):
            raise JobError("Choose which files to leave.")
        return
    if request.action == "add_me":
        if not request.file_ids or request != Request("add_me", file_ids=request.file_ids):
            raise JobError("Choose which files to add yourself to.")
        return
    if request.group or request.reach or request.skip_owners:
        raise JobError("Choose whose access to change.")
    if request.action not in ("remove", "change_role"):
        raise JobError("Choose what to change.")
    if (request.action == "change_role") != (request.new_role in RANK):
        raise JobError("Choose what they should still be able to do.")
    if sum(map(bool, (request.link, request.emails, request.domain, request.permission_id))) != 1:
        raise JobError("Choose whose access to change.")
    if request.others_reason and (request.others_reason not in REASONS or not request.file_ids):
        raise JobError("Choose which files or folders this reason is for.")
    if request.file_ids is not None and not request.file_ids:
        raise JobError("Choose at least one file or folder.")
    if request.file_ids is None and (request.link or request.permission_id):
        raise JobError("Choose which files or folders to change.")


def _matching(conn: sqlite3.Connection, request: Request) -> dict[str, dict[str, sqlite3.Row]]:
    """Every permission that gives this person or link access, except an owner's: file, then permission."""
    if request.link:
        where, values = "p.type = 'anyone'", []
    elif request.permission_id:
        where, values = "p.permission_id = ?", [request.permission_id]
    elif request.domain:
        where, values = "p.domain = ?", [request.domain.strip().lower()]
    else:
        emails = sorted({email.strip().lower() for email in request.emails})
        where, values = f"p.email_address IN ({', '.join('?' * len(emails))})", emails
    found: dict[str, dict[str, sqlite3.Row]] = defaultdict(dict)
    for row in conn.execute(
            "SELECT p.*, f.name, f.full_path, f.depth, f.owned_by_me, f.can_share, f.drive_id FROM permissions p"
            f" JOIN files f ON f.id = p.file_id WHERE p.role != 'owner' AND {where}", values):
        found[row["file_id"]][row["permission_id"]] = row
    return found


def _links(conn: sqlite3.Connection) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    parents: dict[str, list[str]] = defaultdict(list)
    children: dict[str, list[str]] = defaultdict(list)
    for file_id, parent_id in conn.execute("SELECT file_id, parent_id FROM file_parents"):
        parents[file_id].append(parent_id)
        children[parent_id].append(file_id)
    return parents, children


def _walk(start: Iterable[str], links: dict[str, list[str]], follow: Callable[[str], bool]) -> set[str]:
    seen = set(start)
    queue = list(seen)
    while queue:
        for other in links.get(queue.pop(), ()):
            if other not in seen and follow(other):
                seen.add(other)
                queue.append(other)
    return seen


def _selected(conn: sqlite3.Connection, request: Request, found: dict[str, dict[str, sqlite3.Row]]) -> list[sqlite3.Row]:
    if request.file_ids is None:
        return [row for rows in found.values() for row in rows.values()]
    parents, children = _links(conn)
    # Access that comes from a folder can only be changed there, so go up for as long as the folders carry it.
    above = _walk(request.file_ids, parents, lambda folder: folder in found)
    origins = {(row["source_file_id"], row["permission_id"]) for item in above for row in found.get(item, {}).values()}
    inside = _walk(request.file_ids, children, lambda item: True)
    return [row for file_id, rows in found.items() for row in rows.values()
            if file_id in inside or (row["source_file_id"], row["permission_id"]) in origins]


def who_has_access(conn: sqlite3.Connection, file_ids: list[str]) -> dict[str, Any]:
    """Everyone but the owner of this account with access to these items or anything inside them, as of the last sync. Only what this account owns counts."""
    me, (_, children) = own.load(conn), _links(conn)
    inside = _walk(file_ids, children, lambda item: True)
    people: dict[tuple[str, str], dict[str, Any]] = {}
    mine: set[str] = set()
    for row in conn.execute("SELECT f.id, f.owned_by_me, f.can_share, p.permission_id, p.type, p.email_address, p.domain, p.role, p.deleted, p.source_file_id,"
                            " COALESCE(n.name, p.display_name) AS name FROM files f LEFT JOIN permissions p ON p.file_id = f.id AND p.role != 'owner'"
                            " LEFT JOIN person_names n ON n.email = p.email_address WHERE f.id IN (SELECT value FROM json_each(?))", (json.dumps(sorted(inside)),)):
        if not (row["owned_by_me"] and row["can_share"]):
            continue
        mine.add(row["id"])
        value = {"domain": row["domain"], "anyone": "anyone"}.get(row["type"], row["email_address"])
        if not value or me.is_mine(row["permission_id"], row["email_address"]):
            continue
        entry = people.setdefault((row["type"], value), {"type": row["type"], "value": value, "name": None, "items": set(), "can_lower": False, "above": False, "closed": True})
        entry["items"].add(row["id"])
        entry["name"] = entry["name"] or row["name"]
        entry["closed"] = entry["closed"] and bool(row["deleted"])
        entry["can_lower"] = entry["can_lower"] or not row["deleted"] and row["role"] != "reader"
        entry["above"] = entry["above"] or row["source_file_id"] not in (None, *inside)
    found = sorted(({**entry, "items": len(entry["items"])} for entry in people.values()), key=lambda entry: (-entry["items"], entry["value"]))
    return {"people": found, "not_yours": sum(1 for item in set(file_ids) if item not in mine), "inside": len(inside) > len(set(file_ids))}


def _starts_on_own(found: dict[str, dict[str, sqlite3.Row]], row: sqlite3.Row) -> bool:
    origin = found.get(row["source_file_id"], {}).get(row["permission_id"])
    return origin is not None and bool(origin["owned_by_me"])


def _why_not(row: sqlite3.Row, me: own.Own, conn: sqlite3.Connection) -> str | None:
    """Why the access that starts at this item can't be changed, if it can't."""
    if row["drive_id"] and row["inherited"]:
        return "shared_drive"
    if not row["can_share"]:
        return "not_allowed"
    others = conn.execute("SELECT permission_id, type, email_address, role FROM permissions WHERE file_id = ? AND permission_id != ? AND deleted = 0",
                          (row["file_id"], row["permission_id"]))
    return me.risk((row["permission_id"], row["type"], row["email_address"]), map(tuple, others), bool(row["owned_by_me"]))


def _kept(conn: sqlite3.Connection, found: dict[str, dict[str, sqlite3.Row]]) -> dict[tuple[str, str], str]:
    """Where links start that the owner marked as public on purpose, or that something marked depends on."""
    kept = {row[0] for row in conn.execute(search.KEPT)}
    return {(row["source_file_id"], row["permission_id"]): "kept" if row["source_file_id"] in kept else "holds_kept"
            for file_id in kept for row in found.get(file_id, {}).values() if row["type"] == "anyone"}


def plan(conn: sqlite3.Connection, request: Request, looked: moves.Looked | None = None) -> str:
    """Save a dry run and return its id. Older dry runs that were never confirmed are cleared."""
    _check(request)
    if request.action == "copy":
        return _plan_copies(conn, request)
    if request.action == "leave":
        return _plan_leaving(conn, request)
    if request.action == "copy_leave":
        return _plan_copy_and_leave(conn, request)
    if request.action == "abandon":
        return _plan_abandoning(conn, request)
    if request.action == "add_me":
        return _plan_adding_me(conn, request)
    if request.action in MOVING:
        return _plan_moving(conn, request, looked)
    if request.action in ("rename", "rename_back"):
        return _plan_renaming(conn, request)
    if request.action == "restore_dates":
        return _plan_dates(conn, request)
    found = _matching(conn, request)
    rows = _selected(conn, request, found)
    if request.owned_only:
        rows = [row for row in rows if row["owned_by_me"] or _starts_on_own(found, row)]
    if request.new_role:
        rows = [row for row in rows if RANK.get(row["role"], 9) > RANK[request.new_role]]
    if not rows:
        raise JobError("There's nothing to change. This access isn't there any more, or it's already that limited.")
    job_id = str(uuid.uuid4())
    who = request.emails or [request.domain or rows[0]["email_address"] or rows[0]["domain"]]
    me = own.load(conn)
    items, active = [], 0
    blocked: dict[tuple[str, str], str | None] = {**_kept(conn, found)}
    folders, holders, partly = held.Folders(conn), {}, {}
    for row in sorted(rows, key=lambda row: (row["depth"], row["full_path"] or "")):
        key = (row["source_file_id"], row["permission_id"])
        if key not in blocked:
            origin = found.get(key[0], {}).get(key[1])
            blocked[key] = ("not_allowed" if origin is None else "others_folder" if request.owned_only and not origin["owned_by_me"]
                            else _why_not(origin, me, conn) or (None if origin["owned_by_me"] or request.others_reason else "others"))
            holder = folders.holder(origin) if origin is not None and not origin["drive_id"] and blocked[key] is None else None
            if holder and holder.blocks(request.new_role):
                blocked[key], holders[key] = "held_above", holder.folder_id
            elif holder and holder.keeps_more(request.new_role):
                partly[" ".join(key)] = {"folder": holder.folder_id, "role": holder.role}
        reason = blocked[key]
        action = "skip" if reason else "check" if row["source_file_id"] != row["file_id"] else (
            "update_permission" if request.new_role else "delete_permission")
        active += action != "skip"
        items.append((job_id, row["file_id"], row["name"], row["full_path"], row["depth"], row["permission_id"], row["type"],
                      row["email_address"] or row["domain"], row["role"], None if action == "skip" else request.new_role,
                      action, reason, "skipped" if action == "skip" else "pending", holders.get(key) or row["source_file_id"]))
    return _save(conn, job_id, request, {"who": who, "partly": partly}, items, active)


def unsure_places(conn: sqlite3.Connection, job_id: str) -> list[tuple[str, str]]:
    """The (item, permission) places of a dry run where the local lists can't tell whether the access really starts there.

    That includes what was left out because of a folder nobody can name. Such a mark can be out of date, so it is asked about each time.
    """
    rows = conn.execute("SELECT p.*, i.action = 'skip' AS left_out FROM job_items i JOIN permissions p ON p.file_id = i.file_id AND p.permission_id = i.permission_id"
                        " WHERE i.job_id = ? AND (i.action IN ('delete_permission', 'update_permission')"
                        " OR i.skip_reason = 'held_above' AND i.origin_id = i.file_id) ORDER BY i.depth, i.id", (job_id,)).fetchall()
    if not rows:
        return []
    folders, root = held.Folders(conn), conn.execute("SELECT root_folder_id FROM sync_state").fetchone()[0]
    return [(row["file_id"], row["permission_id"]) for row in rows if row["left_out"] or folders.unsure(row, root)]


def look(conn: sqlite3.Connection, client: Any, places: list[tuple[str, str]]) -> bool:
    """Ask Drive whether the access at these places comes from a folder above, and save what it says now. Returns whether anything was different."""
    answers = []
    for file_id, permission_id in places[:LOOK]:
        try:
            answers.append((file_id, permission_id, _find(client.list_permissions(file_id, patient=False), permission_id)))
        except DriveError as exc:
            if exc.status in (403, 404) and not exc.reasons & STOPS_THE_JOB:
                continue
            break  # Drive can't be reached just now. The preview still shows what is known here.
    else:
        # Nobody asked about the rest, so nothing is left out because of an old mark. The run looks at each one in Drive.
        answers += [(*place, {}) for place in places[LOOK:]]
    with sync.exclusive(conn):
        changed = [_save_live(conn, *answer) for answer in answers]
        if any(changed):
            sync.rebuild_sources(conn)
    return any(changed)


def _save_live(conn: sqlite3.Connection, file_id: str, permission_id: str, live: dict[str, Any] | None) -> bool:
    """Make the local copy of one person's access match what Drive just said. An empty answer only clears the mark. Returns whether it was different."""
    row = conn.execute("SELECT role, inherited FROM permissions WHERE file_id = ? AND permission_id = ?", (file_id, permission_id)).fetchone()
    if row is None:
        return False
    if live is None:
        _remember_name(conn, file_id, permission_id)
        conn.execute("DELETE FROM permissions WHERE file_id = ? AND permission_id = ?", (file_id, permission_id))
        return True
    now = (live.get("role", row["role"]), int(bool(live) and _only_inherited(live)))
    conn.execute("UPDATE permissions SET role = ?, inherited = ? WHERE file_id = ? AND permission_id = ?", (*now, file_id, permission_id))
    return now != (row["role"], row["inherited"])


def look_at_people(conn: sqlite3.Connection, client: Any, file_ids: list[str]) -> moves.Looked:
    """Ask Drive about everyone on these files, and save whether their access comes from a folder above. Without an answer there is no honest preview."""
    looked = moves.Looked()
    for file_id in file_ids:
        try:
            permissions = client.list_permissions(file_id, patient=False)
        except DriveError as exc:
            if exc.status in (403, 404) and not exc.reasons & STOPS_THE_JOB:
                continue
            raise JobError("Drive couldn't be asked who can open these files. Check your connection, then try again.") from exc
        with sync.exclusive(conn):
            for (permission_id,) in conn.execute("SELECT permission_id FROM permissions WHERE file_id = ? AND role != 'owner'", (file_id,)).fetchall():
                _save_live(conn, file_id, permission_id, _find(permissions, permission_id))
            listed = {row[0] for row in conn.execute("SELECT permission_id FROM permissions WHERE file_id = ?", (file_id,))}
        where, looked.roles[file_id] = moves.where_from(permissions), moves.on_the_file(permissions)
        # Someone the local list doesn't have couldn't be shown, so that isn't an answer.
        if where == "direct" and all(entry["id"] in listed for entry in permissions if not entry.get("deleted")):
            looked.direct.add(file_id)
        elif where == "unclear":
            looked.unclear.add(file_id)
    return looked


def _plan_copies(conn: sqlite3.Connection, request: Request) -> str:
    rows, already = (copies.choose_reached(conn, request.emails, request.domain, request.skip_owners) if request.reach
                     else copies.choose(conn, request.emails, request.group, request.file_ids, request.skip_owners))
    if not rows:
        raise JobError("These files already have a copy in your archive folder." if already
                       else "There are no files here that someone else owns, so there's nothing to copy.")
    job_id = str(uuid.uuid4())
    who = sorted({row["owner_email"] for row in rows if row["owner_email"]})
    items = [(job_id, row["id"], row["name"], row["full_path"], row["depth"], None, None, row["owner_email"], None, None,
              "copy_file", None, "pending", row["id"]) for row in rows]
    return _save(conn, job_id, request, {"who": who, "already": already}, items, len(items))


def _plan_leaving(conn: sqlite3.Connection, request: Request) -> str:
    chosen = copies.choose_to_leave(conn, request.file_ids or [])
    if not chosen:
        raise JobError("These files aren't in your last sync any more, so there's nothing to leave.")
    job_id = str(uuid.uuid4())
    account = conn.execute("SELECT account_email FROM sync_state").fetchone()[0]
    items = [(job_id, row["id"], row["name"], row["full_path"], row["depth"], row["permission_id"], "user", account, row["role"], None,
              "skip" if reason else "leave_file", reason, "skipped" if reason else "pending", row["id"]) for row, reason in chosen]
    return _save(conn, job_id, request, {"who": []}, items, sum(reason is None for _, reason in chosen))


def _plan_copy_and_leave(conn: sqlite3.Connection, request: Request) -> str:
    """Copy everything in what was chosen, then leave it. The leaving runs last, and checks every copy in Drive first."""
    chosen = copies.named_on(conn, request.file_ids or [])
    if not chosen:
        raise JobError("These aren't in your last sync any more, so there's nothing to copy or leave.")
    account = conn.execute("SELECT account_email FROM sync_state").fetchone()[0]
    job_id = str(uuid.uuid4())
    to_copy: dict[str, sqlite3.Row] = {}
    skipped: dict[str, tuple[sqlite3.Row, str]] = {}
    leave, already, mine = [], set(), set()
    for top in chosen:
        reason = copies.why_named_on(top)
        if reason:
            skipped[top["id"]] = (top, reason)
            continue
        inside = [row for row in copies.contents(conn, [top["id"]]) if not row["is_folder"]] if top["is_folder"] else \
            conn.execute(f"SELECT f.*, {copies.HAS_COPY} AS has_copy FROM files f WHERE f.id = ?", (top["id"],)).fetchall()
        roles = copies.my_roles(conn, [row["id"] for row in inside])
        blocked = False
        for row in inside:
            if row["owned_by_me"]:
                mine.add(row["id"])
            elif row["has_copy"]:
                already.add(row["id"])
            elif why := copies.why_no_copy(row, roles.get(row["id"])):
                skipped[row["id"]] = (row, why)
                blocked |= why == "no_copying" or not top["is_folder"]  # A shortcut in a folder only points somewhere else.
            else:
                to_copy[row["id"]] = row
        if not blocked:
            leave.append(top)
        elif top["is_folder"]:
            skipped[top["id"]] = (top, "not_all_copied")
    items = [(job_id, row["id"], row["name"], row["full_path"], row["depth"], None, None, row["owner_email"], None, None, "copy_file", None,
              "pending", row["id"]) for row in to_copy.values()]
    items += [(job_id, row["id"], row["name"], row["full_path"], row["depth"], row["permission_id"], "user", account, row["role"], None,
               "leave_file", None, "pending", row["id"]) for row in leave]
    active = len(items)
    items += [(job_id, row["id"], row["name"], row["full_path"], row["depth"], None, "user", account, None, None, "skip", why, "skipped", row["id"])
              for row, why in skipped.values()]
    return _save(conn, job_id, request, {"who": [], "already": len(already), "mine_inside": len(mine)}, items, active)


def _plan_abandoning(conn: sqlite3.Connection, request: Request) -> str:
    """Leave without a copy. Only for exactly what was chosen."""
    chosen = [(row, copies.why_named_on(row)) for row in copies.named_on(conn, request.file_ids or [])]
    if not chosen:
        raise JobError("These aren't in your last sync any more, so there's nothing to leave.")
    account = conn.execute("SELECT account_email FROM sync_state").fetchone()[0]
    job_id = str(uuid.uuid4())
    items = [(job_id, row["id"], row["name"], row["full_path"], row["depth"], row["permission_id"], "user", account, row["role"], None,
              "skip" if reason else "abandon_file", reason, "skipped" if reason else "pending", row["id"]) for row, reason in chosen]
    inside = [row for row in copies.contents(conn, [row["id"] for row, reason in chosen if not reason and row["is_folder"]]) if not row["is_folder"]]
    extra = {"who": [], "inside": sum(not row["owned_by_me"] and not row["has_copy"] for row in inside), "mine_inside": sum(row["owned_by_me"] for row in inside)}
    return _save(conn, job_id, request, extra, items, sum(reason is None for _, reason in chosen))


def _plan_adding_me(conn: sqlite3.Connection, request: Request) -> str:
    """Add the signed-in account by name to files it can already edit. Who is added is never part of the request."""
    me = own.load(conn)
    items, active = [], 0
    job_id = str(uuid.uuid4())
    for row in conn.execute("SELECT * FROM files WHERE id IN (SELECT value FROM json_each(?)) ORDER BY depth, full_path", (json.dumps(request.file_ids),)).fetchall():
        entries = own.entries(conn, row["id"])
        reason = me.why_not_add(entries, bool(row["owned_by_me"]), bool(row["can_share"]), bool(row["drive_id"]))
        active += reason is None
        items.append((job_id, row["id"], row["name"], row["full_path"], row["depth"], me.permission_id, "user", me.account,
                      me.standing(entries, bool(row["owned_by_me"]))[0], None if reason else "writer",
                      "skip" if reason else "add_me", reason, "skipped" if reason else "pending", row["id"]))
    if not items:
        raise JobError("These files aren't in your last sync any more.")
    return _save(conn, job_id, request, {"who": []}, items, active)


def _plan_renaming(conn: sqlite3.Connection, request: Request) -> str:
    if request.undo_job and get_job(conn, request.undo_job)["status"] not in ("completed", "cancelled", "paused"):
        raise JobError("Only a finished change can be put back.")
    chosen = folder_names.undo(conn, request.undo_job) if request.undo_job else folder_names.choose(conn, request.names or {})
    if not chosen:
        raise JobError("These folders aren't in your last sync any more, so there's nothing to rename.")
    job_id = str(uuid.uuid4())
    items = [(job_id, row["id"], row["name"], row["full_path"], row["depth"], None, None, None, None, None, "skip" if reason else "rename_folder", reason,
              "skipped" if reason else "pending", row["id"]) for row, _, reason in chosen]
    renames = [(job_id, row["id"], row["name"], name) for row, name, reason in chosen if not reason]
    return _save(conn, job_id, request, {"who": []}, items, len(renames), renames=renames)


def _plan_dates(conn: sqlite3.Connection, request: Request) -> str:
    """Put back old modified dates. A guess is only used when guesses were asked for, and then nothing else is."""
    ticked, job_id = set(request.file_ids or []), str(uuid.uuid4())
    rows = [row for row in date_repair.altered(conn) if row["id"] in ticked and row["old"] and (row["source"] in ("created", "unclear")) == request.guesses]
    if not rows:
        raise JobError("There's nothing to put back here. These dates are already right, or no old date is known.")
    items = [(job_id, row["id"], row["name"], row["path"], row["depth"], None, row["source"], None, row["altered"], row["old"], "restore_date", None, "pending", row["id"])
             for row in rows]
    return _save(conn, job_id, request, {"who": []}, items, len(items))


def _plan_moving(conn: sqlite3.Connection, request: Request, looked: moves.Looked | None = None) -> str:
    """Move this account's own things. Everything else that was chosen is listed with the reason it stays."""
    job_id = str(uuid.uuid4())
    if request.action == "gather":
        chosen, target = moves.loose(conn), {"new": moves.LOOSE, "tag": "loose"}
        if not chosen:
            raise JobError("Every file you own is in a folder.")
    elif request.action == "file_group":
        group, ticked = (request.to_new or "").strip(), set(request.file_ids or [])
        chosen = [move for move in moves.loose(conn) if move.row["id"] in ticked]
        if not chosen:
            raise JobError("These files are in a folder now, so there's nothing to move.")
        target = {"new": moves.LOOSE, "tag": "loose", "group": group}
        known = photo_details.photos(conn, [move.row["id"] for move in chosen])
        towns = sorted({part for photo in known.values() for part in photo.place or () if part})  # Town, region and country.
        for move in chosen:
            if request.end_hidden:
                moves.leave_hidden(conn, move, looked)
            move.trail = [(job_id, group)]  # Its own folder each time, so two groups with one name stay apart.
            move.about["kept"] = filing.details(known[move.row["id"]], group, towns)
    elif request.action == "move_back":
        if get_job(conn, request.undo_job or "")["status"] not in ("completed", "cancelled", "paused"):
            raise JobError("Only a finished move can be put back.")
        chosen, target = moves.undo(conn, request.undo_job or ""), {"back": True}
        if not chosen:
            raise JobError("There's nothing to put back.")
    else:
        chosen = moves.choose(conn, request.file_ids or [], request.end_hidden, looked)
        if not chosen:
            raise JobError("You don't own anything here, so there's nothing to move.")
        if request.to_folder:
            problem = moves.why_not_into(conn, request.to_folder)
            if problem:
                raise JobError(problem)
            moves.check_target(conn, chosen, request.to_folder)
            row = conn.execute("SELECT name FROM files WHERE id = ?", (request.to_folder,)).fetchone()
            target = {"name": row[0] if row else "My Drive"}
        else:
            name = (request.to_new or "").strip()
            target = {"new": name, "tag": job_id}  # Its own folder each time, so it never lands in one that has been shared since.
    moves.access(conn, chosen, request.keep)
    items = [(job_id, move.row["id"], move.row["name"], move.row["full_path"], move.row["depth"], None, None, None, None, None,
              "skip" if move.reason else "move_file", move.reason, "skipped" if move.reason else "pending", move.row["id"]) for move in chosen]
    planned = [(job_id, move.row["id"], move.old, move.to, json.dumps(move.trail), json.dumps(move.about)) for move in chosen if not move.reason]
    return _save(conn, job_id, request, {"who": [], "target": target}, items, len(planned), planned)


def _save(conn: sqlite3.Connection, job_id: str, request: Request, extra: dict[str, Any], items: list[tuple[Any, ...]], active: int,
          planned: list[tuple[Any, ...]] | None = None, renames: list[tuple[Any, ...]] | None = None) -> str:
    with sync.exclusive(conn):
        # The one before is kept, because a slower preview can be saved after a newer one that is already on screen.
        conn.execute("DELETE FROM jobs WHERE status = 'dry_run' AND rowid NOT IN (SELECT rowid FROM jobs WHERE status = 'dry_run' ORDER BY rowid DESC LIMIT 1)")
        conn.execute("INSERT INTO jobs (id, job_type, status, parameters_json, total_items, actionable_items, skipped_items,"
                     " created_at) VALUES (?, ?, 'dry_run', ?, ?, ?, ?, ?)",
                     (job_id, request.job_type(), json.dumps({**asdict(request), **extra}), len(items), active, len(items) - active, sync._now()))
        conn.executemany(
            "INSERT INTO job_items (job_id, file_id, file_name, file_path, depth, permission_id, target_type, target_email,"
            " old_role, new_role, action, skip_reason, status, origin_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", items)
        conn.executemany("INSERT INTO job_moves (job_id, file_id, old_parent, to_id, trail, about) VALUES (?, ?, ?, ?, ?, ?)", planned or [])
        conn.executemany("INSERT INTO job_renames (job_id, file_id, old_name, new_name) VALUES (?, ?, ?, ?)", renames or [])
    return job_id


# Carrying it out

def get_job(conn: sqlite3.Connection, job_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if row is None:
        raise JobNotFound("This preview has been replaced by a newer one. Open it again.")
    return row


def set_status(conn: sqlite3.Connection, job_id: str, status: str, message: str = "") -> None:
    ended = sync._now() if status in ("completed", "cancelled") else None
    conn.execute("UPDATE jobs SET status = ?, message = ?, completed_at = ?, started_at = CASE WHEN ? = 'running'"
                 " THEN COALESCE(started_at, ?) ELSE started_at END WHERE id = ?",
                 (status, message, ended, status, sync._now(), job_id))


def note_unconfirmed(conn: sqlite3.Connection, job_id: str) -> None:
    """A stopped run can leave one item that Drive never answered about. It goes in the history, even if nobody can say yet how it ended."""
    for item in conn.execute("SELECT * FROM job_items WHERE job_id = ? AND status = 'started'", (job_id,)).fetchall():
        old = conn.execute("SELECT modified FROM kept_dates WHERE item_id = :id UNION ALL SELECT json_extract(about, '$.modified') FROM job_moves WHERE job_id = :job AND file_id = :file",
                           {"id": item["id"], "job": item["job_id"], "file": item["file_id"]}).fetchone()
        message = "Drive didn't answer before this was stopped, so it may have changed." + (f" Its modified date was {old[0][:10]} before." if old and old[0] else "")
        conn.execute("UPDATE job_items SET error_message = ? WHERE id = ?", (message, item["id"]))
        _log(conn, item, "unconfirmed", message, sync._now())


def settle(conn: sqlite3.Connection, client: Any, settings: Settings) -> None:
    """Find out how moves and renames ended that were interrupted and then stopped, so they can be put back. Only reads from Drive."""
    found = conn.execute("SELECT i.* FROM job_items i JOIN jobs j ON j.id = i.job_id WHERE j.status = 'cancelled' AND i.status = 'started'"
                         " AND i.action IN ('move_file', 'rename_folder')").fetchall()
    ended = [(item, result) for item in found if (result := (
        folder_names.Renamer(conn, client) if item["action"] == "rename_folder" else moves.Mover(conn, client, {})).settle(item))]
    for item, result in ended:
        _finish(conn, item, *result)
    if ended:
        with sync.exclusive(conn):
            sync.rebuild_paths(conn, conn.execute("SELECT root_folder_id FROM sync_state").fetchone()[0])
            _tidy(conn, settings)


def recover(conn: sqlite3.Connection, settings: Settings) -> None:
    """After a crash, leave interrupted work paused so the owner decides whether to go on."""
    if conn.execute("SELECT 1 FROM jobs WHERE status = 'running'").fetchone():
        with sync.exclusive(conn):
            conn.execute("UPDATE jobs SET status = 'paused', message = 'Drive Auditor closed before this finished.'"
                         " WHERE status = 'running'")
            _tidy(conn, settings)


def _tidy(conn: sqlite3.Connection, settings: Settings) -> None:
    sync.rebuild_sources(conn)
    sync.rescore(conn, settings)


def _remember_name(conn: sqlite3.Connection, file_id: str, permission_id: str) -> None:
    """Google only gives a name along with access, so keep the best one before the last access goes."""
    row = conn.execute("SELECT email_address FROM permissions WHERE file_id = ? AND permission_id = ?", (file_id, permission_id)).fetchone()
    if row and row[0]:
        for email, name in names.best(conn, {row[0]: [row[0]]}).items():
            conn.execute("INSERT OR IGNORE INTO person_names (email, name) VALUES (?, ?)", (email, name))


def _log(conn: sqlite3.Connection, item: sqlite3.Row, status: str, message: str | None, now: str) -> None:
    conn.execute(
        "INSERT INTO audit_log (job_id, timestamp, action, file_id, file_name, file_path, permission_id, target_type,"
        " target_email, old_role, new_role, status, error_message) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (item["job_id"], now, item["action"], item["file_id"], item["file_name"], item["file_path"], item["permission_id"],
         item["target_type"], item["target_email"], item["old_role"], item["new_role"], status, message))


def _finish(conn: sqlite3.Connection, item: sqlite3.Row, status: str, message: str | None, live: dict[str, Any] | None) -> None:
    """Record one result everywhere at once: the job, the history and the local copy of Drive."""
    now = sync._now()
    with sync.exclusive(conn):
        conn.execute("UPDATE job_items SET status = ?, error_message = ?, executed_at = ? WHERE id = ?",
                     (status, message, now, item["id"]))
        column = "succeeded_items" if status in DONE else "failed_items" if status == "failed" else "skipped_items"
        conn.execute(f"UPDATE jobs SET {column} = {column} + 1 WHERE id = ?", (item["job_id"],))
        _log(conn, item, status, message, now)
        key = (item["file_id"], item["permission_id"])
        if item["action"] == "add_me":
            if live:
                sync.store_permission(conn, item["file_id"], live)
        elif live is None:
            _remember_name(conn, *key)
            conn.execute("DELETE FROM permissions WHERE file_id = ? AND permission_id = ?", key)
            if item["action"] in ("leave_file", "abandon_file"):
                # What this account reached through a folder it left. Anything shared separately comes back with the next full sync.
                conn.execute("DELETE FROM permissions WHERE source_file_id = ? AND permission_id = ?", key)
            conn.execute("UPDATE files SET shared = EXISTS (SELECT 1 FROM permissions WHERE file_id = files.id"
                         " AND role != 'owner') WHERE id = ? AND owned_by_me = 1", key[:1])
        elif live.get("role"):
            conn.execute("UPDATE permissions SET role = ? WHERE file_id = ? AND permission_id = ?", (live["role"], *key))


def _find(permissions: list[dict[str, Any]], permission_id: str) -> dict[str, Any] | None:
    return next((entry for entry in permissions if entry["id"] == permission_id), None)


def _only_inherited(permission: dict[str, Any]) -> bool:
    details = permission.get("permissionDetails") or []
    return bool(details) and all(entry.get("inherited") for entry in details)


UNKNOWN: dict[str, Any] = {}  # Leaves the local copy as it is.


OWN_RISKS = {
    "own_address": "This is one of your own addresses, so it was left alone.",
    "own_access": "Your own access depends on this, so it was left alone.",
    "own_unclear": "Google doesn't show which of these people is you, so this was left alone.",
}


def _apply(client: Any, item: sqlite3.Row, me: own.Own, others_too: bool, before_change: Callable[[], None],
           changed: Callable[[dates.Window], None]) -> tuple[str, str | None, dict[str, Any] | None]:
    """Change one item if it still needs it. `wait` means Drive hasn't caught up with a change to the folder above."""
    file_id, permission_id, wanted = item["file_id"], item["permission_id"], item["new_role"]
    below = item["action"] == "check"

    def settled(permission: dict[str, Any] | None) -> bool:
        return permission is None or (wanted is not None and RANK.get(permission["role"], 9) <= RANK[wanted])

    try:
        owned, can_share, permissions = client.current_access(file_id)
    except DriveError as exc:
        if exc.status == 404:
            return "skipped", "This item is gone, or you can no longer open it.", UNKNOWN
        if exc.status == 403 and not exc.reasons & STOPS_THE_JOB:
            return "skipped", "Google doesn't show you who can open this, so it couldn't be checked.", UNKNOWN
        raise
    live = _find(permissions, permission_id)
    if settled(live):
        if item["status"] == "started":
            return "succeeded", "Confirmed after an interruption.", live
        if below:
            return ("changed_via_parent" if wanted else "removed_via_parent"), None, live
        return "skipped", "Already done before this ran.", live
    assert live is not None
    if live["role"] == "owner":
        return "skipped", "This person now owns the item.", live
    if _only_inherited(live):
        return "wait", None, live
    if not can_share:
        return "skipped", "Someone else owns this, and only they can change its sharing.", live
    if not owned and not below and not others_too:
        return "skipped", "Someone else owns this now, so its sharing was left alone.", live
    risk = me.risk((permission_id, live["type"], live.get("emailAddress")), (
        (entry["id"], entry["type"], entry.get("emailAddress"), entry["role"]) for entry in permissions
        if entry["id"] != permission_id and not entry.get("deleted")), owned)
    if risk:
        return "skipped", OWN_RISKS[risk], live
    before_change()
    try:
        if wanted:
            changed(client.update_role(file_id, permission_id, wanted))
            return "succeeded", None, {**live, "role": wanted}
        changed(client.delete_permission(file_id, permission_id))
        return "succeeded", None, None
    except DriveError as exc:
        if exc.status == 404:  # Gone, or no longer reachable? Only a fresh look can tell.
            try:
                live = _find(client.current_access(file_id)[2], permission_id)
            except DriveError as again:
                if again.status == 404:
                    return "skipped", "This item is gone, or you can no longer open it.", UNKNOWN
                raise
            if settled(live):
                return ("changed_via_parent" if wanted else "removed_via_parent") if below else "succeeded", None, live
        elif exc.status == 403 and below and not exc.reasons & STOPS_THE_JOB:
            return "wait", str(exc), live
        elif exc.status == 403 and not exc.reasons & {*STOPS_THE_JOB, FULL}:
            try:
                live = _find(client.current_access(file_id)[2], permission_id)
            except DriveError:
                pass  # Then what was there a moment ago is the best answer.
            if settled(live) or live is None:
                return "succeeded", "Google refused this at first, but a second look shows it's done.", live
            what = "close this link, so it's still open" if live["type"] == "anyone" else "change this access, so it's still there"
            return "failed", (f"{REFUSED} to {what}. To change it yourself, open this in Drive and choose Share."
                              f" If that doesn't work either, a folder above may give this access. ({exc})"), live
        raise


def _add_me(client: Any, item: sqlite3.Row, me: own.Own, before_change: Callable[[], None], changed: Callable[[dates.Window], None]) -> tuple[str, str | None, dict[str, Any]]:
    file_id = item["file_id"]
    try:
        owned, can_share, permissions = client.current_access(file_id)
    except DriveError as exc:
        if exc.status in (403, 404) and not exc.reasons & STOPS_THE_JOB:
            return "skipped", "This item is gone, or Google doesn't show you who can open it.", UNKNOWN
        raise
    active = [entry for entry in permissions if not entry.get("deleted")]
    reason = me.why_not_add([(entry["id"], entry["type"], entry.get("emailAddress"), entry["role"]) for entry in active], owned, can_share, False)
    if reason == "already_named":
        mine = next(entry for entry in active if me.is_this_account(entry["id"], entry.get("emailAddress")))
        return ("succeeded", "Confirmed after an interruption.", mine) if item["status"] == "started" else ("skipped", "You're already on this by name.", mine)
    if reason:
        return "skipped", {"yours": "You own this now.", "not_allowed": "Google no longer lets you change its sharing."}.get(reason, OWN_RISKS["own_unclear"]), UNKNOWN
    before_change()
    added, window = client.add_me(file_id)
    changed(window)
    if added["id"] != me.permission_id:
        raise JobError("Google added a different account than the one signed in. Check this file in Drive.")
    return "succeeded", None, added


def _holding(conn: sqlite3.Connection, item: sqlite3.Row) -> sqlite3.Row | None:
    """The folder of somebody else that gives this access, when Google refuses to take it off the item."""
    row = conn.execute("SELECT * FROM permissions WHERE file_id = ? AND permission_id = ?", (item["file_id"], item["permission_id"])).fetchone()
    # Below a place that was changed, Drive may only need a moment. Where the change itself was refused, it does come from above.
    holder = held.Folders(conn).holder({**dict(row), "inherited": item["action"] != "check"}) if row else None
    return conn.execute("SELECT name, owner_email FROM files WHERE id = ?", (holder.folder_id,)).fetchone() if holder and holder.folder_id else None


def _changing_above(conn: sqlite3.Connection, item: sqlite3.Row) -> bool:
    """Whether the same run changes this access on a folder above, so Drive may only need a moment."""
    return conn.execute("WITH RECURSIVE above(id) AS (SELECT parent_id FROM file_parents WHERE file_id = ? UNION"
                        " SELECT x.parent_id FROM file_parents x JOIN above ON x.file_id = above.id) SELECT 1 FROM job_items i JOIN above ON above.id = i.file_id"
                        " WHERE i.job_id = ? AND i.permission_id IS ? AND i.action != 'skip'", (item["file_id"], item["job_id"], item["permission_id"])).fetchone() is not None


HIDDEN = ("This access comes from a folder above that Drive Auditor can't see, so Google won't change it here. If you own this, moving it into a folder"
          " of your own in Drive ends the access that folder gives. Then press Update.")


def _held_text(folder: sqlite3.Row) -> str:
    owner = folder["owner_email"] or "someone else"
    return (f"This access comes from the folder “{folder['name']}”, owned by {owner}, so it can't be taken off here."
            " Only the folder's owner can change it there. In Drive, you can also move your own files out of that folder.")


def execute(conn: sqlite3.Connection, client: Any, job_id: str, settings: Settings, stop: Callable[[], str | None],
            progress: Callable[[int, int], None] = lambda done, total: None, sleep: Callable[[float], None] = time.sleep) -> str:
    """Run or continue a confirmed job, one item at a time. Returns how it ended."""
    job = get_job(conn, job_id)
    total = job["actionable_items"]
    score.record(conn, only_first=True)  # Something to compare with after the very first change.
    others_too = bool(json.loads(job["parameters_json"]).get("others_reason"))
    me: own.Own | None = None
    copier, leaver = copies.Copier(conn, client), copies.Leaver(conn, client)
    renamer, repairer = folder_names.Renamer(conn, client), date_repair.Repairer(conn, client)
    keeper = dates.Keeper(conn, client, bool(json.loads(job["parameters_json"]).get("any_date")))
    mover = moves.Mover(conn, client, json.loads(job["parameters_json"]).get("target") or {})

    def pending() -> list[sqlite3.Row]:
        return conn.execute("SELECT * FROM job_items WHERE job_id = ? AND status IN ('pending', 'started')"
                            " ORDER BY action IN ('leave_file', 'abandon_file'), depth, action = 'check', id", (job_id,)).fetchall()

    def one(item: sqlite3.Row, last: bool) -> bool:
        nonlocal me
        if stop():
            raise Paused

        def started() -> None:
            # Saved before Drive is asked to change anything, so a crash can't leave a change that nobody knows about.
            conn.execute("UPDATE job_items SET status = 'started' WHERE id = ?", (item["id"],))

        def sharing() -> None:
            keeper.before(item)
            started()

        def changed(window: dates.Window) -> None:
            keeper.changed(item, window)

        if me is None and item["action"] not in ("copy_file", "leave_file", "abandon_file", "move_file", "rename_folder", "restore_date"):
            me = own.load(conn, client.my_permission_id())  # Asked now, so it never rests on an old sync.
        try:
            status, message, live = (copier.apply(item, started) if item["action"] == "copy_file"
                                     else mover.apply(item, started) if item["action"] == "move_file"
                                     else renamer.apply(item, started) if item["action"] == "rename_folder"
                                     else repairer.apply(item, started) if item["action"] == "restore_date"
                                     else leaver.apply(item, started) if item["action"] in ("leave_file", "abandon_file")
                                     else _add_me(client, item, me or own.load(conn), sharing, changed) if item["action"] == "add_me"
                                     else _apply(client, item, me or own.load(conn), others_too, sharing, changed))
        except DriveError as exc:
            if exc.status is None or exc.status == 429 or exc.status >= 500 or exc.reasons & {*STOPS_THE_JOB, FULL}:
                raise
            status, message, live = "failed", str(exc), UNKNOWN
        except dates.Unread:
            status, message, live = "failed", dates.UNREAD, UNKNOWN
        if status == "wait":
            folder = _holding(conn, item)
            if folder:  # Waiting won't help.
                _finish(conn, item, "failed", _held_text(folder), live)
                return True
            if item["action"] != "check" and not _changing_above(conn, item):
                _finish(conn, item, "failed", HIDDEN, live)
                _save_live(conn, item["file_id"], item["permission_id"], live)  # So the next preview knows.
                return True
            if not last:
                conn.execute("UPDATE job_items SET status = 'pending' WHERE id = ?", (item["id"],))
                return False
            status, message = "failed", ("Google still shows this access, which comes from a folder above. That can take a while to catch up. Run Update later, then check it."
                                         + (f" Changing it here was refused. ({message})" if message else ""))
        _finish(conn, item, status, message, live)
        keeper.after(item)  # Last, so a problem with the date can never hide the change.
        return True

    status, message = "completed", ""
    try:
        done = total - len(pending())
        progress(done, total)
        for attempt in range(len(RECHECK_AFTER) + 1):
            items = pending()
            if not items:
                break
            if attempt:
                for _ in range(RECHECK_AFTER[attempt - 1]):
                    if stop():
                        raise Paused
                    sleep(1)
            for item in items:
                done += one(item, last=attempt == len(RECHECK_AFTER))
                progress(done, total)
        mover.finish(job_id, sleep)
        keeper.finish(job_id, sleep)
    except Paused:
        status = stop() or "paused"
        mover.finish(job_id, sleep)
        keeper.finish(job_id, sleep)
    except DriveError as exc:
        status = "paused"
        message = ("Your Google storage is full. Make some room, then continue." if FULL in exc.reasons else
                   "Google is limiting how fast Drive can change. Wait a while, then continue."
                   if exc.status == 429 or exc.reasons & STOPS_THE_JOB else f"{exc} Continue when it's working again.")
    except BaseException:
        status, message = "paused", "This stopped early. Items already changed are in the history."
        raise
    finally:
        with sync.exclusive(conn):
            set_status(conn, job_id, status, message)
            if status == "cancelled":
                note_unconfirmed(conn, job_id)
            if job["job_type"] in ("copy_files", "copy_leave", "rename", "rename_back", *MOVING):
                sync.rebuild_paths(conn, conn.execute("SELECT root_folder_id FROM sync_state").fetchone()[0])
            _tidy(conn, settings)
    if status == "cancelled":
        settle(conn, client, settings)
    return status


# Showing it

PLACES = "action IN ('delete_permission', 'update_permission', 'copy_file', 'leave_file', 'abandon_file', 'add_me', 'move_file', 'rename_folder', 'restore_date')"


def _reach(conn: sqlite3.Connection, file_id: str, chosen: set[str]) -> str:
    """How a place relates to what the owner picked, so a preview can explain why it's listed."""
    if not chosen or file_id in chosen:
        return "chosen"
    seen, queue = {file_id}, [file_id]
    while queue:
        for (parent,) in conn.execute("SELECT parent_id FROM file_parents WHERE file_id = ?", (queue.pop(),)):
            if parent in chosen:
                return "inside"
            if parent not in seen:
                seen.add(parent)
                queue.append(parent)
    return "above"


def _who_else(conn: sqlite3.Connection, job_id: str, places: list[dict[str, Any]]) -> None:
    """Add to each place its owner's name, who else keeps access to it, and what differs inside it: other owners, and more people."""
    me = own.load(conn)
    touched = {(row[0], row[1]) for row in conn.execute(
        "SELECT file_id, permission_id FROM job_items WHERE job_id = ? AND action != 'skip' AND permission_id IS NOT NULL", (job_id,))}
    columns = "p.file_id, p.permission_id, p.type, p.role, p.email_address AS email, p.domain, p.display_name AS name"
    known = {row[0]: bool(row[1]) for row in conn.execute(
        "SELECT id, permissions_known FROM files WHERE id IN (SELECT value FROM json_each(?))", (json.dumps([place["file_id"] for place in places]),))}
    on: dict[str, dict[str, sqlite3.Row]] = defaultdict(dict)
    for row in conn.execute(f"SELECT {columns} FROM permissions p WHERE p.deleted = 0 AND p.role != 'owner' AND p.file_id IN (SELECT value FROM json_each(?))",
                            (json.dumps(list(known)),)):
        on[row["file_id"]][row["permission_id"]] = row
    inside: dict[tuple[str, str], dict[str, tuple[sqlite3.Row, int]]] = defaultdict(dict)
    for row in conn.execute(f"SELECT b.origin_id, b.permission_id AS changed, {columns} FROM job_items b JOIN permissions p ON p.file_id = b.file_id"
                            " WHERE b.job_id = ? AND b.action = 'check' AND p.deleted = 0 AND p.role != 'owner'", (job_id,)):
        if row["permission_id"] in on[row["origin_id"]] or (row["file_id"], row["permission_id"]) in touched:
            continue
        found = inside[row["origin_id"], row["changed"]]
        best, items = found.get(row["permission_id"], (row, 0))
        found[row["permission_id"]] = (max(best, row, key=lambda one: own.RANK.get(one["role"], 0)), items + 1)
    owners: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in conn.execute("SELECT b.origin_id, b.permission_id, f.owner_email, f.owned_by_me, COUNT(*) AS count FROM job_items b JOIN files f ON f.id = b.file_id"
                            " WHERE b.job_id = ? AND b.action = 'check' GROUP BY 1, 2, 3, 4 ORDER BY 5 DESC", (job_id,)):
        owners[row["origin_id"], row["permission_id"]].append({"owner": row["owner_email"], "mine": bool(row["owned_by_me"]), "count": row["count"]})

    rows = [*(row for found in on.values() for row in found.values()), *(row for found in inside.values() for row, _ in found.values())]
    emails = {row["email"] for row in rows if row["email"]} | {place["owner"] for place in places if place["owner"]}
    called = names.best(conn, {email: [email] for email in emails})

    def person(row: sqlite3.Row, items: int = 0) -> dict[str, Any]:
        return {"id": row["permission_id"], "type": row["type"], "role": row["role"], "email": row["email"], "domain": row["domain"],
                "name": called.get(row["email"]) or (row["name"] if not row["email"] or row["type"] == "group" else None),
                "me": me.is_this_account(row["permission_id"], row["email"]), "items": items}

    def ordered(people: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
        return sorted(people, key=lambda one: (one["type"] == "user", not one["me"], -own.RANK.get(one["role"], 0), search.fold(one["name"] or one["email"] or "")))

    for place in places:
        key = place["file_id"], place["permission_id"]
        place["owner_name"] = called.get(place["owner"])
        place["people_known"] = known.get(place["file_id"], False)
        place["people"] = ordered(person(row) for permission_id, row in on[place["file_id"]].items() if (place["file_id"], permission_id) not in touched)
        place["people_inside"] = ordered(person(row, items) for row, items in inside[key].values())
        place["owners_inside"] = [one for one in owners[key] if (one["mine"], one["owner"]) != (bool(place["owned_by_me"]), place["owner"])]


def _refused_before(conn: sqlite3.Connection, place: dict[str, Any]) -> bool:
    """Whether the last try at this access ended with Google refusing it. Older versions only saved the code."""
    last = conn.execute("SELECT status, error_message FROM job_items WHERE file_id = ? AND permission_id = ? AND action IN ('delete_permission', 'update_permission')"
                        " AND old_role = ? AND executed_at IS NOT NULL ORDER BY executed_at DESC, id DESC LIMIT 1",
                        (place["file_id"], place["permission_id"], place["old_role"])).fetchone()
    return bool(last) and last[0] == "failed" and (last[1] or "").startswith((REFUSED, "Drive returned HTTP 403"))


def done_with(conn: sqlite3.Connection, job: sqlite3.Row, chosen: list[str]) -> list[str]:
    """What was ticked for a run and is done, so the page can untick it. Anything that failed, was left alone or still waits stays, and so does a folder that holds it."""
    if job["status"] == "dry_run":
        return []
    ended: dict[str, bool] = {}
    for file_id, status in conn.execute("SELECT file_id, status FROM job_items WHERE job_id = ?", (job["id"],)):
        ended[file_id] = ended.get(file_id, True) and status in DONE
    if all(ended.values()):
        return chosen
    _, children = _links(conn)

    def done(item: str) -> bool:
        found = [ended[one] for one in _walk([item], children, lambda one: True) if one in ended]
        return bool(found) and all(found)
    return [item for item in chosen if done(item)]


def _losing(planned: Iterable[sqlite3.Row]) -> list[dict[str, Any]]:
    """Everyone by name whose access a move would end or lower, over all its files, before anybody is kept."""
    found: dict[str, dict[str, Any]] = {}
    for row in planned:
        for one in json.loads(row["about"]).get("losing", []):
            entry = found.setdefault(one["id"], {**one, "items": 0, "temporary": 0})
            entry["items"] += 1
            entry["temporary"] += bool(one["expires"])
            entry["role"] = max(entry["role"], one["role"], key=lambda role: RANK.get(role, 0))
            entry["to"] = entry["to"] and one["to"]  # None if anything would be out of reach.
    return sorted(found.values(), key=lambda one: (-one["items"], (one["name"] or one["email"]).lower()))


def describe(conn: sqlite3.Connection, job: sqlite3.Row) -> dict[str, Any]:
    """A job as one row for each place it changes, with a count of everything below that follows."""
    job_id = job["id"]
    places = [dict(row) for row in conn.execute(
        "SELECT i.id, i.file_id, i.file_name AS name, i.file_path AS path, i.permission_id, i.target_type AS type,"
        " i.target_email AS who, i.old_role, i.new_role, i.status, i.error_message AS message, f.mime_type, i.action IN ('leave_file', 'abandon_file') AS leaving,"
        " (SELECT c.copy_id FROM copies c WHERE (i.action = 'leave_file' AND f.is_folder = 0 OR i.action = 'copy_file' AND i.status = 'succeeded') AND c.original_id = i.file_id) AS copy_id,"
        " COALESCE(f.is_folder, 0) AS is_folder, f.owner_email AS owner, COALESCE(f.owned_by_me, 1) AS owned_by_me,"
        " (SELECT COUNT(*) FROM job_items b WHERE b.job_id = i.job_id AND b.origin_id = i.file_id"
        "  AND b.permission_id = i.permission_id AND b.action = 'check') AS below,"
        " (SELECT COUNT(*) FROM job_items b JOIN files o ON o.id = b.file_id AND o.owned_by_me = 0 WHERE b.job_id = i.job_id"
        "  AND b.origin_id = i.file_id AND b.permission_id = i.permission_id AND b.action = 'check') AS below_others"
        f" FROM job_items i LEFT JOIN files f ON f.id = i.file_id WHERE i.job_id = ? AND i.{PLACES}"
        " ORDER BY leaving DESC, below DESC, i.depth, i.file_path LIMIT 500", (job_id,))]
    extra = json.loads(job["parameters_json"])
    chosen = set(extra["file_ids"] or [])
    saved = copies.whereabouts(conn, [place["copy_id"] for place in places if place["copy_id"]])
    for place in places:
        place.update(saved.get(place["copy_id"], {"copy_path": None, "copy_folder_id": None}))
        place["reach"] = _reach(conn, place["file_id"], chosen)
        place["refused"] = job["status"] == "dry_run" and place["permission_id"] is not None and _refused_before(conn, place)
        rest = extra.get("partly", {}).get(f"{place['file_id']} {place['permission_id']}")
        # A later sync may no longer find the folder, and the job must still open in History.
        folder = rest and conn.execute("SELECT name, owner_email AS owner FROM files WHERE id = ?", (rest["folder"],)).fetchone()
        place["remains"] = {**dict(folder), "role": rest["role"]} if folder else None
    planned = {row["file_id"]: row for row in conn.execute("SELECT * FROM job_moves WHERE job_id = ?", (job_id,))}
    for place in places if planned else ():
        move = planned[place["file_id"]]
        back = conn.execute("SELECT full_path FROM files WHERE id = ?", (move["to_id"],)).fetchone() if "back" in extra["target"] else None
        place["move"] = {"to": back[0] if back else "/" if "back" in extra["target"] else None, "inside": "/".join(name for _, name in json.loads(move["trail"])),
                         "folder": move["new_parent"], **{key: value for key, value in json.loads(move["about"]).items() if key not in ("allowed", "kept", "modified", "window", "look", "unsure", "check", "before", "losing", "add", "spans", "moved", "unread")}}
    renamed = {row["file_id"]: row for row in conn.execute("SELECT * FROM job_renames WHERE job_id = ?", (job_id,))}
    for place in places if renamed else ():
        place["rename"] = {"old": renamed[place["file_id"]]["old_name"], "new": renamed[place["file_id"]]["new_name"]}
    unseen = date_repair.without_history(conn, [place["file_id"] for place in places]) if job["job_type"] == "restore_dates" else set()
    for place in places if job["job_type"] == "restore_dates" else ():
        place["date"] = {"altered": place["old_role"], "old": place["new_role"], "source": place["type"],
                         "no_history": place["type"] == "backup" and date_repair.kind(place["mime_type"]) == "google" and place["file_id"] in unseen}
    if job["status"] == "dry_run" and not planned and job["job_type"] != "restore_dates":  # Later, the lists would show today's sharing rather than what was confirmed.
        _who_else(conn, job_id, places)
    skipped = [dict(row) for row in conn.execute(
        "SELECT i.skip_reason AS reason, f.owner_email AS owner, COALESCE(f.owned_by_me, 0) AS owned_by_me,"
        " COUNT(DISTINCT i.file_id) AS count, COUNT(DISTINCT CASE WHEN i.file_id IN (SELECT value FROM json_each(?)) THEN i.file_id END) AS picked,"
        " COALESCE(f.id, i.file_id) AS file_id, COALESCE(f.name, i.file_name) AS name"
        " FROM job_items i LEFT JOIN files f ON f.id = i.origin_id WHERE i.job_id = ? AND i.action = 'skip'"
        " GROUP BY COALESCE(i.origin_id, i.file_id), i.skip_reason ORDER BY f.owner_email, 4 DESC", (json.dumps(list(chosen)), job_id))]
    for item in skipped:
        item["reach"] = _reach(conn, item["file_id"], chosen) if chosen else None
    others = [dict(row) for row in conn.execute(
        "SELECT COALESCE(f.owner_email, '') AS owner, COUNT(DISTINCT f.id) AS count FROM job_items i JOIN files f ON f.id = i.file_id"
        " WHERE i.job_id = ? AND i.action != 'skip' AND f.owned_by_me = 0 GROUP BY 1 ORDER BY 2 DESC", (job_id,))]
    undated = [row[0] for row in conn.execute("SELECT DISTINCT file_id FROM job_items WHERE job_id = ? AND status = 'failed' AND error_message = ?", (job_id, dates.UNREAD))]
    results = dict(conn.execute("SELECT status, COUNT(*) FROM job_items WHERE job_id = ? AND action != 'skip' GROUP BY status",
                                (job_id,)).fetchall())
    problems = [dict(row) for row in conn.execute(
        "SELECT file_id, file_name AS name, file_path AS path, status, error_message AS message FROM job_items"
        " WHERE job_id = ? AND action != 'skip' AND (status IN ('failed', 'skipped', 'started') OR action = 'move_file' AND instr(error_message, ?)) ORDER BY status, depth LIMIT 200", (job_id, moves.STILL))]
    synced = conn.execute("SELECT MAX(COALESCE(last_full_sync_at, ''), COALESCE(last_incremental_sync_at, '')) FROM sync_state")
    return {
        **summary(job), "places": places,
        "place_count": conn.execute(f"SELECT COUNT(*) FROM job_items WHERE job_id = ? AND {PLACES}", (job_id,)).fetchone()[0],
        "size": conn.execute("SELECT COALESCE(SUM(f.size_bytes), 0) FROM job_items i JOIN files f ON f.id = i.file_id"
                             " WHERE i.job_id = ? AND i.action = 'copy_file'", (job_id,)).fetchone()[0],
        "losing": _losing(planned.values()) if job["status"] == "dry_run" and job["job_type"] in ("move", "file_group") else [],
        "done_with": done_with(conn, job, extra["file_ids"] or list(extra.get("names") or {})),
        "already": extra.get("already", 0), "inside": extra.get("inside", 0),
        "undated": {**{key: value for key, value in extra.items() if key in Request.__dataclass_fields__ and value not in (None, [], False)}, "file_ids": undated, "any_date": True} if undated else None,
        "mine_inside": extra.get("mine_inside", 0), "archive": copies.ARCHIVE,
        "copy_count": conn.execute("SELECT COUNT(*) FROM job_items WHERE job_id = ? AND action = 'copy_file'", (job_id,)).fetchone()[0],
        "skipped": skipped, "others": others, "results": results, "problems": problems, "last_sync_at": synced.fetchone()[0] or None,
    }


def summary(job: sqlite3.Row) -> dict[str, Any]:
    request = json.loads(job["parameters_json"])
    return {
        "id": job["id"], "type": job["job_type"], "status": job["status"], "message": job["message"],
        "action": request["action"], "new_role": request["new_role"], "link": request["link"],
        "who": [name for name in request["who"] if name] if not request["link"] else [],
        "everywhere": request["file_ids"] is None, "owned_only": request.get("owned_only", False), "others_reason": request.get("others_reason"),
        "target": {key: value for key, value in (request.get("target") or {}).items() if key != "tag"}, "total": job["actionable_items"], "skipped_count": job["total_items"] - job["actionable_items"],
        "succeeded": job["succeeded_items"], "failed": job["failed_items"],
        "created_at": job["created_at"], "started_at": job["started_at"], "completed_at": job["completed_at"],
    }
