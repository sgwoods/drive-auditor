"""Read-only questions about one account's database."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from . import copies, filing, lookup, names, own, photo_details, search

ROLE_RANK = ("CASE p.role WHEN 'owner' THEN 6 WHEN 'organizer' THEN 5 WHEN 'fileOrganizer' THEN 4"
             " WHEN 'writer' THEN 3 WHEN 'commenter' THEN 2 ELSE 1 END")
ROLES = {6: "owner", 5: "organizer", 4: "fileOrganizer", 3: "writer", 2: "commenter", 1: "reader"}
SECTIONS = {
    "root": ("My Drive", "f.depth = 1 AND f.full_path LIKE '/%'"),
    "~shared": ("Shared with me", "f.depth = 1 AND f.full_path LIKE '[Shared with Me]/%'"),
    "~drives": ("Shared drives", "f.depth = 1 AND f.full_path LIKE '[Shared Drive]/%'"),
    "~orphaned": ("Not in any folder Drive Auditor can see", "f.depth = 1 AND f.is_folder = 0 AND f.full_path LIKE '[Orphaned]/%'"),
    "~outside": ("Computers and other folders outside My Drive", "f.depth = 1 AND f.is_folder = 1 AND f.full_path LIKE '[Orphaned]/%'"),
}
SORTS = {
    "name": "fold(f.name)", "risk": "f.risk_score", "modified": "f.modified_time",
    "path": "fold(f.full_path)", "size": "f.size_bytes", "owner": "f.owner_email",
    "people": search.OPEN_TO,
}
BELOW = ("WITH RECURSIVE below(id) AS ({start} UNION"
         " SELECT c.file_id FROM below JOIN file_parents c ON c.parent_id = below.id)")


def scalar(conn: sqlite3.Connection, sql: str, values: tuple = ()) -> int:
    return conn.execute(sql, values).fetchone()[0] or 0


REMOVED = ("a.target_email LIKE '%@%' AND a.new_role IS NULL AND a.status IN ('succeeded', 'removed_via_parent')"
           " AND a.action IN ('delete_permission', 'check')")


def dashboard(conn: sqlite3.Connection) -> dict[str, Any]:
    def count(state: str) -> int:
        return scalar(conn, f"SELECT COUNT(*) FROM files f WHERE {search.STATES[state]}")

    state = conn.execute("SELECT * FROM sync_state WHERE id = 1").fetchone()
    writers = f"SELECT COUNT(DISTINCT p.email_address) FROM permissions p WHERE {search.EXTERNAL_PERMISSION}"
    return {
        "account_email": state["account_email"],
        "last_full_sync_at": state["last_full_sync_at"],
        "last_incremental_sync_at": state["last_incremental_sync_at"],
        "needs_full_sync": bool(state["needs_full_sync"]),
        "total_files": scalar(conn, "SELECT COUNT(*) FROM files"),
        "anyone_count": count("public"),
        "anyone_writer_count": count("public-edit"),
        "findable_count": count("findable"),
        "external_writers": scalar(conn, writers + search.WRITERS),
        "external_people": scalar(conn, writers),
        "high_risk_files": scalar(conn, "SELECT COUNT(*) FROM files WHERE risk_score >= 50"),
        "non_owned_files": count("not-mine"),
        "unknown_files": count("unknown"),
        "fix_list_count": scalar(conn, "SELECT COUNT(*) FROM fix_list"),
    }


def folder_tree(conn: sqlite3.Connection, parent_id: str | None) -> list[dict[str, Any]]:
    """Folders directly inside a parent, with totals for everything below each one."""
    if parent_id is None:
        rows = []
        for section, (name, condition) in SECTIONS.items():
            total = scalar(conn, f"SELECT COUNT(*) FROM files f WHERE {condition}")
            if total or section == "root":
                rows.append({"id": section, "name": name, "item_count": total})
        return rows
    condition, values = _inside(parent_id)
    top = f"SELECT f.id FROM files f WHERE f.is_folder = 1 AND {condition}"
    below = (f"WITH RECURSIVE below(top, id) AS (SELECT id, id FROM ({top}) UNION"
             " SELECT below.top, c.file_id FROM below JOIN file_parents c ON c.parent_id = below.id)")
    totals = conn.execute(
        f"{below} SELECT below.top, COUNT(*) - 1 AS descendant_count, MAX(f.risk_score) AS max_risk,"
        f" SUM({search.STATES['public']}) AS anyone_count,"
        " MAX(f.is_folder AND f.id != below.top) AS has_folders"
        " FROM below JOIN files f ON f.id = below.id GROUP BY below.top", values).fetchall()
    people = dict(conn.execute(
        f"{below} SELECT below.top, COUNT(DISTINCT COALESCE(p.email_address, p.domain)) FROM below"
        f" JOIN permissions p ON p.file_id = below.id WHERE {search.EXTERNAL_PERMISSION} GROUP BY below.top",
        values).fetchall())
    details = {row["id"]: row for row in conn.execute(
        f"SELECT f.id, f.name, f.owned_by_me, {search.STATES['public']} AS is_public"
        f" FROM files f WHERE f.id IN ({top})", values)}
    rows = [{**dict(row), "id": row["top"], "name": details[row["top"]]["name"],
             "is_public": bool(details[row["top"]]["is_public"]),
             "owned_by_me": bool(details[row["top"]]["owned_by_me"]),
             "has_folders": bool(row["has_folders"]),
             "external_user_count": people.get(row["top"], 0)} for row in totals]
    for row in rows:
        del row["top"]
    return sorted(rows, key=lambda row: search.fold(row["name"]))


def _inside(parent_id: str) -> tuple[str, tuple]:
    if parent_id in SECTIONS:
        return SECTIONS[parent_id][1], ()
    return "f.id IN (SELECT file_id FROM file_parents WHERE parent_id = ?)", (parent_id,)


def files(conn: sqlite3.Connection, *, parent_id: str | None = None, under: str | None = None,
          text: str = "", risk_min: int = 0, anyone_only: bool = False, owned_only: bool = False,
          external_only: bool = False, email: str | None = None, domain: str | None = None, people: list[str] | None = None,
          source_id: str | None = None, permission_id: str | None = None,
          only: tuple[str, list[object]] | None = None, sort: str = "risk", descending: bool = True, limit: int = 50, offset: int = 0) -> dict[str, Any]:
    check_groups(conn, text)
    conditions, values = search.parse(text)
    prefix, prefix_values = "", []
    if parent_id:
        condition, found = _inside(parent_id)
        conditions.append(condition)
        values.extend(found)
    if under:
        if under in SECTIONS:
            prefix = BELOW.format(start=f"SELECT f.id FROM files f WHERE {SECTIONS[under][1]}")
        else:
            prefix, prefix_values = BELOW.format(start="SELECT ?"), [under]
        conditions.append("f.id IN (SELECT id FROM below)")
    if only:
        conditions.append(f"f.id IN ({only[0]})")
        values.extend(only[1])
    if people:
        condition, found = search.owned_or_open(people)
        conditions.append(f"({condition})")
        values.extend(found)
    if risk_min:
        conditions.append("f.risk_score >= ?")
        values.append(risk_min)
    if anyone_only:
        conditions.append(search.STATES["public"])
    if external_only:
        conditions.append(search.EXTERNAL)
    if owned_only:
        conditions.append(search.STATES["mine"])
    access = []
    if email:
        access.append(f"+p.email_address IN ({search.SAME_PERSON})")
        values += [email.lower()] * 2
    for column, value in (("domain", domain),
                          ("source_file_id", source_id), ("permission_id", permission_id)):
        if value:
            access.append(f"+p.{column} = ?")  # See search.ANYONE for the +.
            values.append(value.lower() if column == "domain" else value)
    if access:
        conditions.append("EXISTS (SELECT 1 FROM permissions p WHERE p.file_id = f.id"
                          f" AND p.role != 'owner' AND {' AND '.join(access)})")
    where = " AND ".join(conditions) or "1"
    column, order_values = SORTS[sort], []
    domain_counted = search.several_domain(text)
    if sort == "people" and domain_counted:
        column, order_values = search.PEOPLE_AT, [domain_counted]
    order = f"{column} {'DESC' if descending else 'ASC'}, fold(f.full_path), f.id"
    if parent_id:
        order = f"f.is_folder DESC, {order}"
    total = scalar(conn, f"{prefix} SELECT COUNT(*) FROM files f WHERE {where}", (*prefix_values, *values))
    rows = conn.execute(f"{prefix} SELECT f.* FROM files f WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?",
                        (*prefix_values, *values, *order_values, limit, offset)).fetchall()
    items = _with_access(conn, rows)
    if parent_id and parent_id not in SECTIONS:
        parent = conn.execute("SELECT * FROM files WHERE id = ?", (parent_id,)).fetchone()
        if parent:
            folder = _with_access(conn, [parent])[0]
            for item in items:
                item["differs"] = _difference(folder, item)
    return {"total": total, "items": items}


def _difference(folder: dict[str, Any], item: dict[str, Any]) -> dict[str, Any] | None:
    """Access an item has that its folder doesn't, and the reverse. None when they match or Google hides either."""
    if not (folder["permissions_known"] and item["permissions_known"]):
        return None
    # An owner always has access, so owning one of the two is not a difference.
    owners = {p["permission_id"] for side in (folder, item) for p in side["permissions"] if p["role"] == "owner"}
    ours, theirs = ({(p["permission_id"], p["role"]): p for p in side["permissions"]
                     if p["permission_id"] not in owners and not p["closed"]} for side in (item, folder))
    extra = [p for key, p in ours.items() if key not in theirs]
    missing = [p for key, p in theirs.items() if key not in ours]
    return {"extra": extra, "missing": missing} if extra or missing else None


def check_groups(conn: sqlite3.Connection, text: str) -> None:
    wanted = {term.strip().lower() for _, key, term in search.tokens(text) if key == "group"}
    if wanted:
        names = [row["name"] for row in groups(conn)]
        missing = wanted - {name.lower() for name in names}
        if missing:
            raise search.SearchError(f"There is no group called '{min(missing)}'. Your groups: {', '.join(names) or 'none'}.")


def groups(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return [dict(row) for row in conn.execute(
        "SELECT g.id, g.name, g.family, COUNT(m.value) AS member_count FROM people_groups g"
        " LEFT JOIN group_members m ON m.group_id = g.id GROUP BY g.id ORDER BY fold(g.name)")]


def types(conn: sqlite3.Connection, *, owned_only: bool = False) -> list[dict[str, Any]]:
    """How many files there are of each type, and how many of those are open to anyone."""
    where = search.STATES["mine"] if owned_only else "1"
    return [dict(row) for row in conn.execute(
        f"SELECT {search.KIND} AS kind, COUNT(*) AS file_count, SUM(f.size_bytes) AS size,"
        f" SUM({search.STATES['public']}) AS anyone_count FROM files f WHERE {where} AND f.is_folder = 0"
        " GROUP BY kind ORDER BY file_count DESC, kind")]


def type_folders(conn: sqlite3.Connection, kind: str, *, owned_only: bool = False,
                 limit: int = 50, offset: int = 0) -> dict[str, Any]:
    """The folders that directly hold files of one type, fullest first."""
    sections = " ".join(f"WHEN {condition} THEN '{section}'" for section, (_, condition) in SECTIONS.items())
    condition, values = search.parse(f"type:{kind}")[0][0], search.parse(f"type:{kind}")[1]
    mine = f" AND {search.STATES['mine']}" if owned_only else ""
    body = (f" FROM files f LEFT JOIN file_parents c ON c.file_id = f.id LEFT JOIN files d ON d.id = c.parent_id"
            f" WHERE f.is_folder = 0 AND {condition}{mine} GROUP BY folder_id")
    select = f"SELECT COALESCE(d.id, CASE {sections} END) AS folder_id"
    total = scalar(conn, f"SELECT COUNT(*) FROM ({select}{body})", tuple(values))
    rows = conn.execute(
        f"{select}, d.name, d.full_path AS path, COUNT(*) AS file_count, SUM(f.size_bytes) AS size{body}"
        " ORDER BY file_count DESC, fold(d.full_path), folder_id LIMIT ? OFFSET ?", (*values, limit, offset)).fetchall()
    return {"total": total, "items": [
        {**dict(row), "name": row["name"] or SECTIONS.get(row["folder_id"], ("Elsewhere",))[0]} for row in rows]}


def public_folders(conn: sqlite3.Connection, *, owned_only: bool = False, text: str = "", limit: int = 50, offset: int = 0) -> dict[str, Any]:
    """Folders where public access starts, or that directly hold files with a public link of their own.

    A folder that is only public because of the folder above isn't listed, because it is fixed there.
    """
    parents: dict[str, list[str]] = {}
    for file_id, parent_id in conn.execute("SELECT file_id, parent_id FROM file_parents"):
        parents.setdefault(file_id, []).append(parent_id)
    found: dict[str, dict[str, int]] = {}
    matched = matching(conn, text)
    holds = set(matched or ())  # Folders that match, or that hold a public file that does.

    def entry(folder: str) -> dict[str, int]:
        return found.setdefault(folder, {"starts_here": 0, "own_links": 0, "public_files": 0, "editable": 0})

    for row in conn.execute(
            "SELECT f.id, f.is_folder, f.owned_by_me, MAX(p.source_file_id = f.id) AS starts,"
            " MAX(p.role IN ('writer', 'fileOrganizer', 'organizer')) AS edit FROM permissions p JOIN files f ON f.id = p.file_id"
            f" WHERE p.type = 'anyone' AND p.deleted = 0 AND f.id NOT IN ({search.KEPT}) GROUP BY f.id"):
        if row["is_folder"]:
            if row["starts"]:
                entry(row["id"])["starts_here"] = 1
            continue
        if row["starts"]:
            for parent in parents.get(row["id"], ()):
                entry(parent)["own_links"] += 1
        above, queue = set(), [row["id"]]
        while queue:
            for parent in parents.get(queue.pop(), ()):
                if parent not in above:
                    above.add(parent)
                    queue.append(parent)
        for folder in above:
            entry(folder)["public_files"] += 1
            entry(folder)["editable"] += row["edit"]
        if matched is not None and row["id"] in matched:
            holds |= above
    found = {folder: counts for folder, counts in found.items() if counts["starts_here"] or counts["own_links"]}
    if matched is not None:
        found = {folder: counts for folder, counts in found.items() if folder in holds}
    rows = [{**dict(row), **found[row["id"]], "inside": matched is not None and row["id"] not in matched} for row in conn.execute(
        "SELECT id, name, full_path AS path, mime_type, owned_by_me, owner_email, can_share FROM files"
        " WHERE id IN (SELECT value FROM json_each(?))", (json.dumps(list(found)),)) if row["owned_by_me"] or not owned_only]
    rows.sort(key=lambda row: (-row["public_files"], -row["own_links"], search.fold(row["path"]), row["id"]))
    for row in rows:
        for key in ("starts_here", "owned_by_me", "can_share"):
            row[key] = bool(row[key])
    return {"total": len(rows), "items": rows[offset:offset + limit]}


def file_detail(conn: sqlite3.Connection, file_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
    if row is None:
        return None
    found = _with_access(conn, [row])[0]
    saved = copies.whereabouts(conn, [found["copy_id"]]) if found["copy_id"] else {}
    synced = conn.execute("SELECT MAX(COALESCE(last_full_sync_at, ''), COALESCE(last_incremental_sync_at, '')) FROM sync_state").fetchone()[0]
    return {**found, "checked_at": max(row["synced_at"], synced), "my_access": _my_access(conn, {file_id})[file_id], "breadcrumbs": breadcrumbs(conn, file_id), "copy_path": None, "copy_folder_id": None, **saved.get(found["copy_id"], {}),
            "original": _original(conn, file_id) if found["copy_of"] is not None else None,
            "filed": filing.filed(conn, file_id), "photo": photo_details.shown(conn, file_id)}


def _original(conn: sqlite3.Connection, copy_id: str) -> dict[str, Any] | None:
    """Where a copy came from, and what the last sync says about the original now."""
    row = conn.execute(
        "SELECT c.original_id AS id, COALESCE(f.name, c.name) AS name, c.owner_email AS owner, c.path, c.copied_at, f.modified_time AS modified,"
        f" CASE WHEN {copies.GONE_FROM_YOU} THEN 'left' WHEN f.id IS NULL THEN 'gone' WHEN {copies.CHANGED_SINCE} THEN 'changed'"
        " ELSE 'same' END AS state FROM copies c LEFT JOIN files f ON f.id = c.original_id WHERE c.copy_id = ?", (copy_id,)).fetchone()
    if row is None:
        return None
    called = names.best(conn, {row["owner"]: [row["owner"]]}) if row["owner"] else {}
    return {**dict(row), "owner_name": called.get(row["owner"])}


def notices(conn: sqlite3.Connection, limit: int = 50, offset: int = 0) -> dict[str, Any]:
    """What earlier syncs found and the owner hasn't cleared yet, newest first, losses before anything else."""
    rows = [dict(row) for row in conn.execute(
        "SELECT n.kind, n.file_id AS id, n.name, n.path, n.owner_email AS owner, n.inside, n.found_at,"
        " EXISTS (SELECT 1 FROM files f WHERE f.id = n.file_id) AS there,"
        " (SELECT c.copy_id FROM copies c WHERE c.original_id = n.file_id) AS copy_id FROM notices n"
        " ORDER BY n.found_at DESC, CASE n.kind WHEN 'lost' THEN 0 WHEN 'public_edit' THEN 1 WHEN 'public' THEN 2 ELSE 3 END,"
        " fold(n.name), n.file_id LIMIT ? OFFSET ?", (limit, offset))]
    return {"total": scalar(conn, "SELECT COUNT(*) FROM notices"), "items": [{**row, "there": bool(row["there"])} for row in rows]}


def breadcrumbs(conn: sqlite3.Connection, file_id: str) -> list[dict[str, str]]:
    """The folders above a file, outermost first, starting with its section."""
    trail: list[dict[str, str]] = []
    current = conn.execute("SELECT id, name, depth, full_path FROM files WHERE id = ?", (file_id,)).fetchone()
    while current and current["depth"] > 1 and len(trail) < 200:
        current = conn.execute(
            "SELECT f.id, f.name, f.depth, f.full_path FROM file_parents c JOIN files f ON f.id = c.parent_id"
            " WHERE c.file_id = ? AND f.depth = ? ORDER BY f.id LIMIT 1", (current["id"], current["depth"] - 1)).fetchone()
        if current:
            trail.append({"id": current["id"], "name": current["name"]})
    if current:
        for section, (name, condition) in SECTIONS.items():
            if conn.execute(f"SELECT 1 FROM files f WHERE f.id = ? AND {condition}", (current["id"],)).fetchone():
                trail.append({"id": section, "name": name})
    return trail[::-1]


def _my_access(conn: sqlite3.Connection, file_ids: set[str]) -> dict[str, dict[str, Any]]:
    """What this account can do with each item, and whether that depends on a link, a group or a domain."""
    me, found = own.load(conn), {}
    for row in conn.execute("SELECT id, owned_by_me, can_share, drive_id FROM files WHERE id IN (SELECT value FROM json_each(?))", (json.dumps(list(file_ids)),)).fetchall():
        entries, owned = own.entries(conn, row["id"]), bool(row["owned_by_me"])
        role, via = me.standing(entries, owned)
        found[row["id"]] = {"role": role, "via": via, "can_add": me.why_not_add(entries, owned, bool(row["can_share"]), bool(row["drive_id"])) is None}
    return found


def _with_access(conn: sqlite3.Connection, rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    marks = ",".join("?" * len(rows))
    ids = [row["id"] for row in rows]
    access: dict[str, list[dict[str, Any]]] = {file_id: [] for file_id in ids}
    for p in conn.execute(
            f"SELECT p.*, s.name AS source_name, s.full_path AS source_path, ({search.EXTERNAL_PERMISSION}) AS external,"
            " p.email_address IN (SELECT email FROM old_accounts) AS old,"
            " (p.permission_id = (SELECT my_permission_id FROM sync_state) OR p.email_address IN"
            " (SELECT value FROM trusted_identities WHERE label = 'self')) AS mine,"
            " (p.permission_id = (SELECT my_permission_id FROM sync_state) OR p.email_address = (SELECT account_email FROM sync_state)) AS this_account,"
            f" {search.PERSON} AS person FROM permissions p LEFT JOIN files s ON s.id = p.source_file_id"
            f" WHERE p.file_id IN ({marks}) ORDER BY p.deleted, p.type != 'anyone', {ROLE_RANK} DESC,"
            " p.email_address", ids):
        access[p["file_id"]].append({
            "permission_id": p["permission_id"], "type": p["type"], "role": p["role"],
            "email": p["email_address"], "domain": p["domain"], "name": p["display_name"], "person": p["person"],
            "findable": bool(p["allow_file_discovery"]), "expires": p["expiration_time"],
            "external": bool(p["external"]), "closed": bool(p["deleted"]), "old": bool(p["old"]), "mine": bool(p["mine"]), "this_account": bool(p["this_account"]), "source_id": p["source_file_id"],
            "source_name": p["source_name"], "source_path": p["source_path"],
        })
    kept = {row[0]: "self" if row[1] else "above" for row in conn.execute(
        f"SELECT id, id IN (SELECT file_id FROM kept_public) FROM ({search.KEPT}) WHERE id IN ({marks})", ids)}
    copied = {row[0]: row[1] for row in conn.execute(
        "SELECT c.original_id, c.copy_id FROM copies c JOIN files f ON f.id = c.original_id"
        f" WHERE f.id IN ({marks}) AND {copies.HAS_COPY}", ids)}
    copy_of = {row[0]: row[1] for row in conn.execute(
        f"SELECT copy_id, COALESCE(owner_email, '') FROM copies WHERE copy_id IN ({marks})", ids)}
    marked = {row[0] for row in conn.execute(
        f"SELECT value FROM fix_list WHERE kind = 'file' AND value IN ({marks})", ids)}
    return [{
        "id": row["id"], "name": row["name"], "path": row["full_path"], "is_folder": bool(row["is_folder"]),
        "mime_type": row["mime_type"], "owned_by_me": bool(row["owned_by_me"]), "owner_email": row["owner_email"],
        "owner_name": row["owner_display_name"], "shared": bool(row["shared"]), "can_share": bool(row["can_share"]),
        "permissions_known": bool(row["permissions_known"]), "size": row["size_bytes"],
        "modified": row["modified_time"], "created": row["created_time"], "link": _safe_link(row["web_view_link"]),
        "risk": row["risk_score"], "reasons": json.loads(row["risk_reasons"] or "[]"),
        "on_fix_list": row["id"] in marked, "kept": kept.get(row["id"]),
        "copy_id": copied.get(row["id"]), "copy_of": copy_of.get(row["id"]), "permissions": access[row["id"]],
    } for row in rows]


def _safe_link(link: str | None) -> str | None:
    return link if link and link.startswith("https://") else None


def matching(conn: sqlite3.Connection, text: str) -> set[str] | None:
    """The files and folders a search finds, or nothing to narrow by."""
    check_groups(conn, text)
    conditions, values = search.parse(text)
    if not conditions:
        return None
    return {row[0] for row in conn.execute(f"SELECT f.id FROM files f WHERE {' AND '.join(conditions)}", values)}


def shares(conn: sqlite3.Connection, *, types: list[str], role: str | None = None, owned_only: bool = False,
           external_only: bool = False, email: str | None = None, emails: list[str] | None = None, domain: str | None = None, kept: bool | None = None,
           text: str = "", limit: int = 50, offset: int = 0) -> dict[str, Any]:
    """Shares grouped by where they start, so one shared folder is one row. `kept` picks those public on purpose, or the rest.

    `text` finds rows by where the sharing starts, or by anything it covers."""
    conditions = ["p.role != 'owner'", f"p.type IN ({','.join('?' * len(types))})"]
    values: list[Any] = list(types)
    if emails:
        conditions.append("p.email_address IN (SELECT value FROM json_each(?))")
        values.append(json.dumps([each.strip().lower() for each in emails]))
    elif email:
        conditions.append(f"p.email_address IN ({search.SAME_PERSON})")
        values += [email.lower()] * 2
    for column, value in (("role", role), ("domain", domain)):
        if value:
            conditions.append(f"p.{column} = ?")
            values.append(value if column == "role" else value.lower())
    if external_only:
        conditions.append(search.EXTERNAL_PERMISSION)
    if owned_only:
        conditions.append("s.owned_by_me = 1")
    if kept is not None:
        conditions.append(f"s.id {'' if kept else 'NOT '}IN ({search.KEPT})")
    if (matched := matching(conn, text)) is not None:
        conditions.append("(p.source_file_id, p.permission_id) IN (SELECT m.source_file_id, m.permission_id FROM permissions m"
                          " WHERE m.file_id IN (SELECT value FROM json_each(?)))")
        values.append(json.dumps(list(matched)))
    where = " AND ".join(conditions)
    body = (" FROM permissions p JOIN files f ON f.id = p.file_id JOIN files s ON s.id = p.source_file_id"
            f" WHERE {where} GROUP BY p.source_file_id, p.permission_id")
    total = scalar(conn, f"SELECT COUNT(*) FROM (SELECT 1{body})", tuple(values))
    rows = conn.execute(
        "SELECT p.source_file_id AS source_id, p.permission_id, p.type, p.role, p.email_address AS email,"
        " p.domain, p.display_name AS person, MAX(p.allow_file_discovery) AS findable, s.name, s.full_path AS path,"
        " s.is_folder, s.mime_type, s.owned_by_me, s.can_share, s.owner_email, s.web_view_link,"
        " MAX(p.deleted) AS closed, COUNT(*) AS item_count, MAX(f.risk_score) AS max_risk, SUM(f.risk_score >= 50) AS high_risk_count,"
        " COALESCE(p.email_address IN (SELECT email FROM old_accounts), 0) AS old,"
        " EXISTS (SELECT 1 FROM kept_public k WHERE k.file_id = s.id) AS kept,"
        f" EXISTS (SELECT 1 FROM fix_list x WHERE x.kind = 'file' AND x.value = s.id) AS on_fix_list{body}"
        " ORDER BY max_risk DESC, item_count DESC, fold(s.full_path), p.permission_id LIMIT ? OFFSET ?",
        (*values, limit, offset)).fetchall()
    items = []
    for row in rows:
        item = dict(row)
        item["inside"] = matched is not None and item["source_id"] not in matched
        item["link"] = _safe_link(item.pop("web_view_link"))
        for key in ("findable", "closed", "is_folder", "owned_by_me", "can_share", "on_fix_list", "kept", "old"):
            item[key] = bool(item[key])
        items.append(item)
    mine = _my_access(conn, {item["source_id"] for item in items})
    return {"total": total, "items": [{**item, "my_access": mine[item["source_id"]]} for item in items]}


def people(conn: sqlite3.Connection, *, group_by: str = "email", untrusted_only: bool = False,
           text: str = "", group: str | None = None, level: str | None = None, limit: int = 50, offset: int = 0) -> dict[str, Any]:
    key = search.PERSON if group_by == "email" else "p.domain"
    kinds = "('user', 'group')" if group_by == "email" else "('user', 'group', 'domain')"
    # Your own address has the label 'self' and is never a collaborator.
    conditions = [f"p.type IN {kinds}", "p.role != 'owner'", f"{key} IS NOT NULL",
                  "NOT EXISTS (SELECT 1 FROM trusted_identities t WHERE t.label = 'self' AND t.match_type = 'email'"
                  " AND t.value = p.email_address)"]
    values: list[Any] = []
    if text:
        address = "p.email_address" if group_by == "email" else "p.domain"
        conditions.append(f"{key} IN (SELECT {key} FROM permissions p WHERE instr(fold({address}), ?) > 0"
                          " OR instr(fold(p.display_name), ?) > 0"
                          " OR p.email_address IN (SELECT email FROM person_names WHERE instr(fold(name), ?) > 0))")
        values += [search.fold(search.person(text))] * 3
    if untrusted_only:
        conditions.append(search.EXTERNAL_PERMISSION)
    if level:
        conditions.append(f"{search.TRUST_LEVEL} = ?")
        values.append(level)
    if group:
        conditions.append(search.IN_GROUP)
        values += [group, group]
    body = f" FROM permissions p JOIN files f ON f.id = p.file_id WHERE {' AND '.join(conditions)} GROUP BY {key}"
    total = scalar(conn, f"SELECT COUNT(*) FROM (SELECT 1{body})", tuple(values))
    rows = conn.execute(
        f"SELECT {key} AS value, COUNT(DISTINCT p.file_id) AS file_count,"
        f" COUNT(DISTINCT p.source_file_id) AS source_count, COUNT(DISTINCT {search.PERSON}) AS people_count,"
        f" MAX({ROLE_RANK}) AS rank, MAX(f.risk_score) AS max_risk, MAX(p.type = 'group') AS is_group, MIN(p.deleted) AS closed,"
        f" COUNT(*) AS share_count{body}"
        " ORDER BY file_count DESC, value LIMIT ? OFFSET ?", (*values, limit, offset)).fetchall()
    labels = {(row["match_type"], row["value"]): dict(row) for row in conn.execute("SELECT * FROM trusted_identities")}
    memberships: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in conn.execute("SELECT m.match_type, m.value, g.id, g.name FROM group_members m"
                            " JOIN people_groups g ON g.id = m.group_id ORDER BY fold(g.name)"):
        memberships.setdefault((row["match_type"], row["value"]), []).append({"id": row["id"], "name": row["name"]})
    marked = {row[0] for row in conn.execute("SELECT value FROM fix_list WHERE kind = ?", (group_by,))}
    old = {row[0] for row in conn.execute("SELECT email FROM old_accounts")}
    linked: dict[str, list[str]] = {}
    for row in conn.execute("SELECT email, main FROM linked_addresses ORDER BY email != main, email"):
        linked.setdefault(row["main"], []).append(row["email"])
    called = names.best(conn, {row["value"]: linked.get(row["value"], [row["value"]]) for row in rows}) if group_by == "email" else {}
    items = []
    for row in rows:
        domain = row["value"].rpartition("@")[2]
        trust = labels.get((group_by, row["value"])) or labels.get(("domain", domain))
        items.append({
            "value": row["value"], "kind": group_by, "domain": domain,
            "name": called.get(row["value"]),
            "file_count": row["file_count"], "source_count": row["source_count"], "people_count": row["people_count"],
            "highest_role": ROLES[row["rank"]], "max_risk": row["max_risk"], "is_group": bool(row["is_group"]), "closed": bool(row["closed"]),
            "trust": {"id": trust["id"], "level": trust["level"], "match_type": trust["match_type"]} if trust else None,
            "groups": memberships.get((group_by, row["value"]), []),
            "on_fix_list": row["value"] in marked, "addresses": linked.get(row["value"], [row["value"]]),
            "old_addresses": sorted(old.intersection(linked.get(row["value"], [row["value"]]))), "suggested": [], "near_miss": None,
            "ways": lookup.other_ways(conn, linked.get(row["value"], [row["value"]])) if group_by == "email" and trust and trust["level"] == "untrusted" else None,
        })
    if group_by == "email":
        _suggest_links(conn, items)
    return {"total": total, "items": items}


def past_people(conn: sqlite3.Connection, text: str = "", limit: int = 50, offset: int = 0) -> dict[str, Any]:
    """Everyone whose access this tool has removed somewhere, with how much of it they have again or still have."""
    people: dict[str, dict[str, Any]] = {}
    for row in conn.execute(
            f"SELECT {search.PERSON} AS main, GROUP_CONCAT(DISTINCT p.email_address) AS emails, COUNT(DISTINCT p.file_id) AS files, MAX(p.timestamp) AS last"
            f" FROM (SELECT a.target_email AS email_address, a.file_id, a.timestamp FROM audit_log a WHERE {REMOVED}) p GROUP BY main"):
        people[row["main"]] = {"value": row["main"], "addresses": {row["main"], *row["emails"].split(",")}, "removed": row["files"], "last": row["last"]}
    for row in conn.execute("SELECT email, main FROM linked_addresses"):
        if row["main"] in people:
            people[row["main"]]["addresses"].add(row["email"])
    called = names.best(conn, {main: person["addresses"] for main, person in people.items()})
    wanted, found = search.fold(search.person(text)), []
    for main, person in people.items():
        addresses = sorted(person["addresses"], key=lambda address: (address != main, address))
        if wanted in search.fold(" ".join([called.get(main, ""), *addresses])):
            found.append({**person, "addresses": addresses, "name": called.get(main)})
    found.sort(key=lambda person: person["last"], reverse=True)
    page = found[offset:offset + limit]
    for person in page:
        person["still"] = scalar(conn, "SELECT COUNT(DISTINCT file_id) FROM permissions WHERE role != 'owner' AND deleted = 0"
                                 " AND email_address IN (SELECT value FROM json_each(?))", (json.dumps(person["addresses"]),))
    return {"total": len(found), "items": page}


def past_access(conn: sqlite3.Connection, email: str, limit: int = 50, offset: int = 0) -> dict[str, Any]:
    """What someone could open before this tool removed them, most recent first."""
    email = email.strip().lower()
    body = (f" FROM audit_log a LEFT JOIN files f ON f.id = a.file_id WHERE {REMOVED}"
            f" AND a.target_email IN ({search.SAME_PERSON}) GROUP BY a.file_id, a.target_email")
    rows = conn.execute(
        "SELECT a.file_id, COALESCE(f.name, a.file_name) AS name, COALESCE(f.full_path, a.file_path) AS path, a.target_email AS email,"
        " a.old_role AS role, MAX(a.timestamp) AS ended, a.job_id, f.mime_type, COALESCE(f.is_folder, 0) AS is_folder, f.id IS NOT NULL AS exists_now,"
        " f.owned_by_me, f.owner_email, EXISTS (SELECT 1 FROM permissions p WHERE p.file_id = a.file_id AND p.deleted = 0"
        f"  AND p.email_address = a.target_email) AS has_again{body} ORDER BY ended DESC, fold(path) LIMIT ? OFFSET ?",
        (email, email, limit, offset)).fetchall()
    return {"total": scalar(conn, f"SELECT COUNT(*) FROM (SELECT 1{body})", (email, email)), "items": [
        {**dict(row), **{key: bool(row[key]) for key in ("is_folder", "exists_now", "has_again", "owned_by_me")}} for row in rows]}


SHARED_NAMES = {"info", "admin", "office", "contact", "support", "accounts", "billing", "hello", "sales", "team"}


def _suggest_links(conn: sqlite3.Connection, items: list[dict[str, Any]]) -> None:
    """Other addresses that look like the same person: the same full name, or the same long name before the @."""
    near = lookup.near_misses(conn)
    alike: dict[str, set[str]] = {}
    keys: dict[str, set[str]] = {}
    for row in conn.execute("SELECT DISTINCT p.email_address AS email, p.display_name AS name FROM permissions p"
                            " WHERE p.type = 'user' AND p.role != 'owner' AND p.email_address IS NOT NULL"
                            " AND p.email_address NOT IN (SELECT value FROM trusted_identities WHERE label = 'self')"):
        name, local = " ".join(search.fold(row["name"]).split()), row["email"].partition("@")[0]
        found = {f"name {name}"} if " " in name and "@" not in name else set()
        if len(local) >= 6 and local not in SHARED_NAMES:
            found.add(f"local {local}")
        keys.setdefault(row["email"], set()).update(found)
        for key in found:
            alike.setdefault(key, set()).add(row["email"])
    apart: dict[str, set[str]] = {}
    for row in conn.execute("SELECT email, other FROM not_same UNION SELECT other, email FROM not_same"):
        apart.setdefault(row[0], set()).add(row[1])
    for item in items:
        own = set(item["addresses"])
        item["near_miss"] = next((near[address] for address in item["addresses"] if address in near), None)
        item["suggested"] = sorted({other for address in own for key in keys.get(address, ()) for other in alike[key]}
                                   - own - near.keys() - {other for address in own for other in apart.get(address, ())})[:5]


def fix_list(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    items = []
    for row in conn.execute("SELECT * FROM fix_list ORDER BY id"):
        item = dict(row)
        if item["kind"] == "file":
            item["file"] = file_detail(conn, item["value"])
        else:
            column = "email_address" if item["kind"] == "email" else "domain"
            item["file_count"] = scalar(
                conn, f"SELECT COUNT(DISTINCT file_id) FROM permissions WHERE role != 'owner'"
                      f" AND {column} = ?", (item["value"],))
        items.append(item)
    return items


def own_copies(conn: sqlite3.Connection, text: str = "", state: str | None = None, limit: int = 50, offset: int = 0) -> dict[str, Any]:
    """Every copy this tool made, with its original, who owns that, and whether you have left it."""
    there = f"(c.copied_at >= ({copies.LAST_SYNC}) OR EXISTS (SELECT 1 FROM files mine WHERE mine.id = c.copy_id))"
    where, values = ["1"], []
    for word in text.split():
        where.append("(fold(c.name) LIKE fold(?) OR c.owner_email LIKE ? OR fold(COALESCE(c.path, '')) LIKE fold(?))")
        values += [f"%{word}%", f"%{word.lower()}%", f"%{word}%"]
    if state:
        where.append(copies.GONE_FROM_YOU if state == "left" else f"NOT {copies.GONE_FROM_YOU}")
    body = f" FROM copies c LEFT JOIN files f ON f.id = c.original_id WHERE {' AND '.join(where)}"
    rows = [dict(row) for row in conn.execute(
        "SELECT c.original_id AS id, c.copy_id, c.name, c.path, c.owner_email AS owner, c.copied_at, f.mime_type,"
        f" CASE WHEN {copies.GONE_FROM_YOU} THEN c.left_at END AS left_at, {there} AS copy_there, f.id IS NOT NULL AS original_there,"
        " COALESCE(f.owned_by_me, 0) AS owned_by_me,"
        f" COALESCE({copies.CHANGED_SINCE}, 0) AS changed"
        f"{body} ORDER BY c.copied_at DESC, c.name LIMIT ? OFFSET ?", (*values, limit, offset))]
    called = names.best(conn, {row["owner"]: [row["owner"]] for row in rows if row["owner"]})
    saved = copies.whereabouts(conn, [row["copy_id"] for row in rows])
    for row in rows:
        row.update(saved.get(row["copy_id"], {"copy_path": None, "copy_folder_id": None}))
        row["owner_name"] = called.get(row["owner"])
        for key in ("copy_there", "original_there", "owned_by_me", "changed"):
            row[key] = bool(row[key])
        row["can_leave"] = row["copy_there"] and row["original_there"] and not row["left_at"] and not row["owned_by_me"]
    return {"total": conn.execute(f"SELECT COUNT(*){body}", values).fetchone()[0], "items": rows}
