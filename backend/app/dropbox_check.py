"""The read-only Dropbox check: what is shared, with whom, worst first. Each Dropbox account has its own folder and database."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
from collections import defaultdict
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from . import config, private_words, secret_store
from .auth import now_utc
from .dropbox_client import DropboxClient, DropboxError, Refused, finish

VERSION = 1
SCHEMA = """
CREATE TABLE state (
    id INTEGER PRIMARY KEY CHECK (id = 1), account_id TEXT NOT NULL, checked_at TEXT, team INTEGER NOT NULL DEFAULT 0,
    listed INTEGER NOT NULL DEFAULT 0, asked INTEGER NOT NULL DEFAULT 0, to_ask INTEGER NOT NULL DEFAULT 0, every_item INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE items (
    id TEXT PRIMARY KEY, path_lower TEXT NOT NULL, path TEXT NOT NULL, name TEXT NOT NULL, is_folder INTEGER NOT NULL, size INTEGER,
    modified TEXT, content_hash TEXT, shared_folder_id TEXT, has_members INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX items_path ON items (path_lower);
CREATE TABLE links (
    url TEXT PRIMARY KEY, item_id TEXT, path_lower TEXT, name TEXT NOT NULL, is_folder INTEGER NOT NULL, audience TEXT NOT NULL,
    password INTEGER NOT NULL, can_edit INTEGER NOT NULL, expires TEXT, created TEXT, left_out INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE shares (
    id TEXT PRIMARY KEY, item_id TEXT, path TEXT, name TEXT NOT NULL, is_folder INTEGER NOT NULL, my_access TEXT, owners TEXT NOT NULL,
    parent_id TEXT, people_known INTEGER NOT NULL
);
CREATE TABLE people (
    share_id TEXT NOT NULL REFERENCES shares (id) ON DELETE CASCADE, kind TEXT NOT NULL, account_id TEXT, email TEXT, name TEXT,
    access TEXT NOT NULL, from_above INTEGER NOT NULL
)
"""
QUICK = 500  # How many things an ordinary check asks about one by one.
OPEN = {"public", "signed_in", "unknown"}
EDITS = {"editor", "owner"}
Progress = Callable[[str, int, int], None]


def root() -> Path:
    return config.home() / "dropbox"


def _folder(slug: str) -> Path:
    return root() / config.validate_slug(slug)


def accounts() -> list[dict[str, Any]]:
    if not root().exists():
        return []
    return [json.loads(path.read_text(encoding="utf-8")) for path in sorted(root().glob("*/meta.json"))]


def get(slug: str) -> dict[str, Any]:
    path = _folder(slug) / "meta.json"
    if not path.exists():
        raise DropboxError("This Dropbox account isn't connected.")
    return json.loads(path.read_text(encoding="utf-8"))


def connect(slug: str) -> sqlite3.Connection:
    path = _folder(slug) / "dropbox.db"
    os.close(os.open(path, os.O_RDWR | os.O_CREAT, config.FILE_MODE))
    path.chmod(config.FILE_MODE)
    conn = sqlite3.connect(path, timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version > VERSION:
            raise DropboxError("This Dropbox list was made by a newer version of Drive Auditor.")
        if version < VERSION:
            conn.executescript(f"BEGIN IMMEDIATE; {SCHEMA}; PRAGMA user_version = {VERSION}; COMMIT")
    except BaseException:
        conn.close()
        raise
    return conn


def add_account(app_key: str, verifier: str, code: str) -> dict[str, Any]:
    """Save a finished sign-in. The same Dropbox account always lands in the same place."""
    saved = finish(app_key, verifier, code)
    account = DropboxClient(saved).account()
    slug = "d" + hashlib.sha256(account["account_id"].encode()).hexdigest()[:16]
    config.ensure_home()
    config.ensure_dir(root())
    config.ensure_dir(_folder(slug))
    secret_store.set_dropbox(slug, saved)
    conn = connect(slug)
    try:
        conn.execute("INSERT OR IGNORE INTO state (id, account_id) VALUES (1, ?)", (account["account_id"],))
    finally:
        conn.close()
    meta = {"slug": slug, "email": account["email"].lower(), "name": account["name"]["display_name"], "added_at": now_utc()}
    config.write_private_json(_folder(slug) / "meta.json", meta)
    return meta


def forget(slug: str) -> None:
    """Remove the sign-in and the local list. Dropbox itself isn't touched."""
    get(slug)
    secret_store.forget_dropbox(slug)
    shutil.rmtree(_folder(slug))


# Reading

def _tag(value: Any) -> str:
    return value.get(".tag", "") if isinstance(value, dict) else ""


def _link(found: dict[str, Any], left_out: bool = False) -> tuple[Any, ...]:
    allowed = found.get("link_permissions") or {}
    audience, visible = _tag(allowed.get("effective_audience")), _tag(allowed.get("resolved_visibility"))
    said = audience or visible
    who = {"public": "public", "password": "public", "public_logged_in_only": "signed_in", "team": "team", "team_only": "team", "team_and_password": "team",
           "members": "members", "shared_folder_only": "members", "no_one": "members", "only_you": "members"}.get(said, "unknown")
    locked = bool(allowed.get("require_password")) or "password" in (audience, visible) or visible == "team_and_password"
    return (found["url"], found.get("id"), found.get("path_lower"), found["name"], _tag(found) == "folder", who, locked,
            _tag(allowed.get("link_access_level")) == "editor", found.get("expires"), found.get("created_timestamp"), left_out)


def _people(pages: Any) -> list[tuple[Any, ...]]:
    result = []
    for page in pages:
        for entry in page.get("users", []):
            user = entry["user"]
            result.append(("user", user["account_id"], user["email"].lower(), user.get("display_name"), _tag(entry["access_type"]), bool(entry.get("is_inherited"))))
        for entry in page.get("groups", []):
            result.append(("group", entry["group"]["group_id"], None, entry["group"]["group_name"], _tag(entry["access_type"]), bool(entry.get("is_inherited"))))
        for entry in page.get("invitees", []):
            invited, user = entry["invitee"], entry.get("user") or {}
            address = (invited.get("email") or user.get("email") or "").lower() or None
            result.append(("invited", user.get("account_id"), address, user.get("display_name"), _tag(entry["access_type"]), bool(entry.get("is_inherited"))))
    return result


def _ask_people(pages: Callable[[], Any]) -> list[tuple[Any, ...]] | None:
    try:
        return _people(pages())
    except Refused:
        return None  # Its owner doesn't let this account see who else is on it.


def _share(entry: dict[str, Any], is_folder: bool, item_id: str | None, people: Any) -> tuple[Any, ...]:
    return ((entry["shared_folder_id"] if is_folder else entry["id"]), item_id, entry.get("path_display") or None, entry["name"], is_folder,
            _tag(entry.get("access_type")) or None, json.dumps(entry.get("owner_display_names") or []), entry.get("parent_shared_folder_id"), people is not None)


def run(slug: str, every_item: bool, progress: Progress, stopped: Callable[[], bool]) -> dict[str, Any]:
    """Read the whole account, save it in one step, then ask about links item by item."""
    get(slug)
    client = DropboxClient.for_account(slug)
    conn = connect(slug)
    try:
        account = client.account()
        if account["account_id"] != conn.execute("SELECT account_id FROM state").fetchone()[0]:
            raise DropboxError("This sign-in belongs to a different Dropbox account. Nothing was saved.")
        links: dict[str, tuple[Any, ...]] = {}
        for page in client.links():
            links.update((found["url"], _link(found)) for found in page)
            progress("shared links", len(links), 0)
        items: dict[str, tuple[Any, ...]] = {}
        for page in client.files():
            for found in page:
                if _tag(found) in ("file", "folder"):
                    items[found["id"]] = (found["id"], found.get("path_lower") or "", found.get("path_display") or found.get("path_lower") or "", found["name"],
                                          _tag(found) == "folder", found.get("size"), found.get("server_modified"), found.get("content_hash"),
                                          (found.get("sharing_info") or {}).get("shared_folder_id"), bool(found.get("has_explicit_shared_members")))
            progress("files and folders", len(items), 0)
        shares: dict[str, tuple[Any, ...]] = {}
        people: list[tuple[Any, ...]] = []

        def keep(entry: dict[str, Any], is_folder: bool, item_id: str | None, found: Any) -> None:
            row = _share(entry, is_folder, item_id, found)
            if row[0] not in shares:
                shares[row[0]] = row
                people.extend((row[0], *person) for person in found or [])
            progress("shared folders and files", len(shares), 0)
        mounted = {row[8]: row[0] for row in items.values() if row[8]}
        folders = [entry for page in client.folders() for entry in page]
        for entry in folders:
            if stopped():
                return {"stopped": True}
            number = entry["shared_folder_id"]
            keep(entry, True, entry.get("folder_id") or mounted.get(number), _ask_people(lambda number=number: client.folder_members(number)))
        for row in [row for row in items.values() if row[9] and not row[4]]:
            if stopped():
                return {"stopped": True}
            found = _ask_people(lambda row=row: client.file_members(row[0]))
            mine = next((person[4] for person in found or [] if person[1] == account["account_id"]), None)
            owners = [person[3] for person in found or [] if person[4] == "owner"]
            keep({"id": row[0], "path_display": row[2], "name": row[3], "access_type": {".tag": mine or ""}, "owner_display_names": owners}, False, row[0], found)
        for page in client.received():
            for entry in page:
                keep(entry, False, entry["id"], None)
        shared = {row[1] for row in shares.values() if row[1]}
        order = [row for row in items.values() if row[0] in shared] + sorted(
            (row for row in items.values() if row[0] not in shared and (row[4] or every_item)), key=lambda row: (not row[4], row[1].count("/"), row[1]))
        ask = [row[0] for row in (order if every_item else order[:QUICK])]
        conn.execute("BEGIN IMMEDIATE")
        try:
            for table in ("people", "shares", "links", "items"):
                conn.execute(f"DELETE FROM {table}")
            conn.executemany("INSERT INTO items VALUES (?,?,?,?,?,?,?,?,?,?)", items.values())
            conn.executemany("INSERT INTO links VALUES (?,?,?,?,?,?,?,?,?,?,?)", links.values())
            conn.executemany("INSERT INTO shares VALUES (?,?,?,?,?,?,?,?,?)", shares.values())
            conn.executemany("INSERT INTO people VALUES (?,?,?,?,?,?,?)", people)
            conn.execute("UPDATE state SET checked_at = ?, team = ?, listed = ?, asked = 0, to_ask = ?, every_item = ?",
                         (now_utc(), account.get("team") is not None, len(links), len(ask), every_item))
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        return {"stopped": _ask_links(conn, client, ask, set(links), progress, stopped)}
    finally:
        conn.close()


def _ask_links(conn: sqlite3.Connection, client: DropboxClient, ask: list[str], known: set[str], progress: Progress, stopped: Callable[[], bool]) -> bool:
    """Dropbox's full list may leave out newer links that allow editing, so ask about things directly. Found links are saved as it goes."""
    for number, item in enumerate(ask, start=1):
        if stopped():
            return True
        try:
            found = [link for link in client.links_to(item) if link["url"] not in known]
        except Refused:
            found = []  # Moved or removed since the listing, or not this account's to see.
        conn.executemany("INSERT OR IGNORE INTO links VALUES (?,?,?,?,?,?,?,?,?,?,?)", [_link(link, True) for link in found])
        known.update(link["url"] for link in found)
        conn.execute("UPDATE state SET asked = ?", (number,))
        progress("things checked for links", number, len(ask))
    return False


# What the page shows

def trust_from(drive: sqlite3.Connection | None) -> dict[tuple[str, str], str]:
    """The trust levels set for a Google account. They are looked up for the page and never copied here."""
    if drive is None:
        return {}
    return {(row["match_type"], row["value"]): row["level"] for row in drive.execute("SELECT match_type, value, level FROM trusted_identities")}


def _level(email: str | None, trust: dict[tuple[str, str], str]) -> str | None:
    if not email:
        return None
    return trust.get(("email", email)) or trust.get(("domain", email.rpartition("@")[2]))


def _ended(expires: str | None) -> bool:
    return bool(expires) and datetime.fromisoformat(expires) <= datetime.now(timezone.utc)


def _where(path: str | None, is_folder: bool) -> str:
    """The item's own page on Dropbox, where the owner can change its sharing by hand."""
    if not path:
        return "https://www.dropbox.com/share"
    if is_folder:
        return f"https://www.dropbox.com/home{quote(path)}"
    folder, _, name = path.rpartition("/")
    return f"https://www.dropbox.com/home{quote(folder)}?preview={quote(name, safe='')}"


def _judge(place: dict[str, Any], words: Any) -> None:
    points: list[tuple[int, str]] = []
    live = [link for link in place["links"] if not link["ended"] and link["audience"] in OPEN]
    bare = [link for link in live if not link["password"]]
    if any(link["can_edit"] for link in bare):
        points.append((50, "link_edit"))
    elif bare:
        points.append((20, "link_view"))
    elif live:
        points.append((10, "link_password"))
    others = [person for person in place["people"] if not person["me"] and person["access"] != "no_access"]
    if any(person["level"] == "untrusted" for person in others):
        points.append((30, "untrusted"))
    if place["mine"]:  # On other people's things, who else can edit is theirs to decide.
        levels = {person["level"] for person in others if person["access"] in EDITS}
        if levels - {"trusted", "mostly"}:
            points.append((20, "unmarked_editor"))
        elif "mostly" in levels:
            points.append((10, "mostly_editor"))
    if (live or (others and place["mine"])) and words and words.search(private_words.text(place["path"], place["name"])):
        points.append((25, "private_name"))
    place["score"], place["reasons"] = min(100, sum(value for value, _ in points)), [name for _, name in points]


def places(conn: sqlite3.Connection, me: str, trust: dict[tuple[str, str], str]) -> list[dict[str, Any]]:
    """Everything shared, one entry for each folder or file, with its links and people together."""
    found: dict[str, dict[str, Any]] = {}
    known = {row["id"]: row for row in conn.execute("SELECT id, path, path_lower, is_folder FROM items WHERE id IN (SELECT item_id FROM links UNION SELECT item_id FROM shares)")}
    by_path = {row["path_lower"]: row for row in conn.execute("SELECT id, path, path_lower, is_folder FROM items WHERE path_lower IN (SELECT path_lower FROM links)")}

    def place(item_id: str | None, path: str | None, fallback: str, name: str, is_folder: bool) -> dict[str, Any]:
        item = known.get(item_id or "") or by_path.get((path or "").lower())
        shown = item["path"] if item else path
        key = (shown or fallback).lower() if shown else fallback
        return found.setdefault(key, {"key": hashlib.sha256(key.encode()).hexdigest()[:16], "name": name, "path": shown, "is_folder": bool(is_folder), "mine": True, "owners": [],
                                      "my_access": None, "shared": False, "people_known": True, "links": [], "people": [], "inside": 0, "open_url": _where(shown, bool(is_folder))})
    people, my_id = defaultdict(list), conn.execute("SELECT account_id FROM state").fetchone()[0]
    for row in conn.execute("SELECT * FROM people"):
        people[row["share_id"]].append({
            "kind": row["kind"], "email": row["email"], "name": row["name"], "access": row["access"], "from_above": bool(row["from_above"]),
            "me": row["email"] == me or row["account_id"] == my_id, "level": _level(row["email"], trust)})
    for row in conn.execute("SELECT * FROM shares"):
        entry = place(row["item_id"], row["path"], row["id"], row["name"], row["is_folder"])
        entry.update(shared=True, mine=row["my_access"] == "owner", my_access=row["my_access"], owners=json.loads(row["owners"]), people=people[row["id"]], people_known=bool(row["people_known"]))
    for row in conn.execute("SELECT * FROM links ORDER BY created"):
        entry = place(row["item_id"], row["path_lower"], row["item_id"] or row["url"], row["name"], row["is_folder"])
        entry["links"].append({"audience": row["audience"], "password": bool(row["password"]), "can_edit": bool(row["can_edit"]), "expires": row["expires"],
                               "ended": _ended(row["expires"]), "created": row["created"], "left_out": bool(row["left_out"])})
    words = private_words.pattern(config.load_settings())
    for entry in found.values():
        if entry["is_folder"] and entry["path"]:
            low = entry["path"].lower()
            entry["inside"] = conn.execute("SELECT COUNT(*) FROM items WHERE is_folder = 0 AND path_lower > ? AND path_lower < ?", (f"{low}/", f"{low}0")).fetchone()[0]
        _judge(entry, words)
    return sorted(found.values(), key=lambda entry: (-entry["score"], -entry["inside"], entry["name"].lower()))


def is_open(place: dict[str, Any]) -> bool:
    return any(link["audience"] in OPEN and not link["ended"] for link in place["links"])


def summary(conn: sqlite3.Connection, found: list[dict[str, Any]]) -> dict[str, Any]:
    state = conn.execute("SELECT * FROM state").fetchone()
    files, folders = conn.execute("SELECT COALESCE(SUM(NOT is_folder), 0), COALESCE(SUM(is_folder), 0) FROM items").fetchone()
    return {
        "checked_at": state["checked_at"], "team": bool(state["team"]), "files": files, "folders": folders, "listed": state["listed"],
        "asked": state["asked"], "to_ask": state["to_ask"], "every_item": bool(state["every_item"]),
        "left_out": conn.execute("SELECT COUNT(*) FROM links WHERE left_out = 1").fetchone()[0],
        "open": sum(is_open(place) for place in found),
        "open_edit": sum(any(link["can_edit"] and link["audience"] in OPEN and not link["ended"] for link in place["links"]) for place in found),
        "shared_mine": sum(place["shared"] and place["mine"] for place in found), "shared_theirs": sum(place["shared"] and not place["mine"] for place in found),
        "people": len(everyone(found)), "hidden": sum(not place["people_known"] for place in found)}


def everyone(found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each person or group once, with how much they are on."""
    result: dict[str, dict[str, Any]] = {}
    for place in found:
        for person in place["people"]:
            if person["me"] or person["access"] == "no_access":
                continue
            key = person["email"] or f"{person['kind']} {person['name']}"
            entry = result.setdefault(key, {"key": key, "kind": person["kind"], "email": person["email"], "name": person["name"], "level": person["level"], "places": 0, "can_edit": 0, "on_mine": 0})
            entry["name"] = entry["name"] or person["name"]
            if person["kind"] != "invited":
                entry["kind"] = person["kind"]
            entry["places"] += 1
            entry["on_mine"] += place["mine"]
            entry["can_edit"] += person["access"] in EDITS
    return sorted(result.values(), key=lambda entry: (entry["level"] != "untrusted", -entry["on_mine"], -entry["places"], entry["key"]))
