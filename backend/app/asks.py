"""Asking the owner of something to fix its sharing, by handing them a protected file.

Nothing is sent from here. One person saves a request file and passes it on themselves, and the owner opens it in Drive Auditor under their own
account. A file that comes in is only a suggestion from outside: it can name a few known fixes and nothing else, it is checked against
what this account owns, and each fix still goes through the usual preview and confirmation. The answer is a file too.

A request is locked with a code that the owner has to be given separately. The answer needs no code, because the request holds a key for it.
"""

from __future__ import annotations

import secrets
import sqlite3
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any, Literal

from cryptography.exceptions import InvalidTag
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError

from . import backup, own, sync

REQUEST, ANSWER = b"DriveAuditorRequest1\n", b"DriveAuditorAnswer1\n"
CODE_BYTES = 15
MOST_ITEMS = 500
MOST_BYTES = 2_000_000
EDITS = ("writer", "fileOrganizer", "organizer")
Wish = Literal["close", "view", "remove"]
FileId = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,200}$")]
HIDDEN = ("Cc", "Cf", "Cs", "Co", "Zl", "Zp")
CLOCKS_DIFFER = timedelta(minutes=10)


def _no_hidden(text: str) -> str:
    if any(unicodedata.category(char) in HIDDEN for char in text):
        raise ValueError("An address can't hold hidden characters.")
    return text


def _real_moment(text: str) -> str:
    """A real time that isn't in the future, always written the same way so that times can be compared."""
    when = datetime.fromisoformat(text)
    if when.year < 2000:
        raise ValueError("That time can't be right.")
    if when.tzinfo is None or when > datetime.now(timezone.utc) + CLOCKS_DIFFER:
        raise ValueError("That time can't be right.")
    return when.astimezone(timezone.utc).isoformat(timespec="seconds")


Address = Annotated[str, Field(max_length=254, pattern=r"^[^\s@,;<>\"]+@[^\s@,;<>\"]+$"), AfterValidator(_no_hidden)]
Moment = Annotated[str, Field(max_length=40, pattern=r"^\d{4}-\d\d-\d\dT[0-9:.+Z-]+$"), AfterValidator(_real_moment)]


class AskError(Exception):
    """A request can't be made or opened."""


class _Sheet(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Item(_Sheet):
    file_id: FileId
    name: Annotated[str, Field(max_length=1000)] = ""
    wish: Wish
    who: Address | None = None


class _Request(_Sheet):
    id: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
    sender: Address
    owner: Address
    note: Annotated[str, Field(max_length=2000)]
    made_at: Moment
    answer_key: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    items: Annotated[list[Item], Field(min_length=1, max_length=MOST_ITEMS)]


class _Answer(_Sheet):
    note: Annotated[str, Field(max_length=2000)]
    made_at: Moment
    states: Annotated[list[Literal["done", "declined", "open", "missing", "not_yours", "hidden"]], Field(min_length=1, max_length=MOST_ITEMS)]


def _plain(text: str) -> str:
    """Without the hidden characters that can make a name look like something else."""
    return "".join(char for char in text if char == "\n" or unicodedata.category(char) not in HIDDEN).strip()


# What is asked for, and whether it is done

def options(conn: sqlite3.Connection, ids: list[str]) -> list[dict[str, Any]]:
    """What could be asked for on each of these things. Only ones other people own are included."""
    me, found = own.load(conn), []
    for file_id in dict.fromkeys(ids):
        row = conn.execute("SELECT id, name, mime_type, is_folder, full_path AS path, LOWER(owner_email) AS owner, owner_display_name AS owner_name, permissions_known"
                           " FROM files WHERE id = ? AND trashed = 0 AND owned_by_me = 0 AND owner_email IS NOT NULL AND drive_id IS NULL", (file_id,)).fetchone()
        if row is None:
            continue
        shares = conn.execute("SELECT permission_id, type, role, LOWER(email_address) AS email, display_name FROM permissions WHERE file_id = ? AND deleted = 0"
                              " ORDER BY email_address", (file_id,)).fetchall()
        found.append({**dict(row), "link": next((share["role"] for share in shares if share["type"] == "anyone"), None),
                      "people": [{"email": share["email"], "name": share["display_name"], "role": share["role"]} for share in shares
                                 if share["email"] and share["role"] != "owner" and share["email"] != row["owner"] and not me.is_mine(share["permission_id"], share["email"])]})
    return found


def _state(conn: sqlite3.Connection, item: sqlite3.Row, incoming: bool) -> str:
    """How things stand as of the last sync and any change since, whatever either person says."""
    row = conn.execute("SELECT owned_by_me, permissions_known FROM files WHERE id = ? AND trashed = 0", (item["file_id"],)).fetchone()
    if row is None:
        return "missing"
    if incoming and not row["owned_by_me"]:
        return "not_yours"
    if not row["permissions_known"]:
        return "hidden"
    if item["wish"] == "close":
        left = conn.execute("SELECT 1 FROM permissions WHERE file_id = ? AND deleted = 0 AND type = 'anyone' LIMIT 1", (item["file_id"],))
    else:
        roles = f" AND role IN {EDITS}" if item["wish"] == "view" else ""
        left = conn.execute(f"SELECT 1 FROM permissions WHERE file_id = ? AND deleted = 0 AND LOWER(email_address) = ?{roles} LIMIT 1", (item["file_id"], item["who"]))
    return "open" if left.fetchone() else "done"


def everything(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return [_shown(conn, row) for row in conn.execute("SELECT * FROM asks ORDER BY added_at DESC")]


def _get(conn: sqlite3.Connection, ask_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM asks WHERE id = ?", (ask_id,)).fetchone()
    if row is None:
        raise AskError("This request is gone.")
    return row


def _shown(conn: sqlite3.Connection, ask: sqlite3.Row) -> dict[str, Any]:
    incoming, items = ask["direction"] == "in", []
    for item in conn.execute("SELECT * FROM ask_items WHERE ask_id = ? ORDER BY n", (ask["id"],)):
        state = _state(conn, item, incoming)
        file = conn.execute("SELECT name, mime_type, is_folder, full_path AS path FROM files WHERE id = ? AND trashed = 0", (item["file_id"],)).fetchone()
        # A name from the file is only used, and marked as theirs, for something this account can't look up itself.
        items.append({"n": item["n"], "file_id": item["file_id"], "wish": item["wish"], "who": item["who"], "answer": item["answer"],
                      "state": "declined" if incoming and item["answer"] == "declined" and state == "open" else state,
                      **(dict(file) if file else {"name": item["name"], "mime_type": None, "is_folder": False, "path": None}), "known": file is not None})
    return {**{key: ask[key] for key in ("id", "direction", "person", "note", "made_at", "added_at", "answer", "answered_at")}, "items": items}


def create(conn: sqlite3.Connection, owner: str, note: str, items: list[Item]) -> dict[str, Any]:
    owner, ids = owner.lower(), [item.file_id for item in items]
    choices = {choice["id"]: choice for choice in options(conn, ids)}
    rows: dict[tuple[str, str, str | None], str] = {}
    for item in items:
        choice, who = choices.get(item.file_id), item.who.lower() if item.who else None
        if choice is None or choice["owner"] != owner:
            raise AskError("Someone else owns part of this now. Close this and choose again.")
        if (item.wish == "close") != (who is None) or who and who not in {one["email"] for one in choice["people"]}:
            raise AskError(f"Choose what to ask for on {choice['name']} again.")
        rows[item.file_id, item.wish, who] = choice["name"]
    ask_id, now = secrets.token_hex(16), sync._now()
    conn.execute("INSERT INTO asks (id, direction, person, note, made_at, added_at, answer_key) VALUES (?, 'out', ?, ?, ?, ?, ?)",
                 (ask_id, owner, _plain(note), now, now, secrets.token_hex(32)))
    _add_items(conn, ask_id, [(*key, name) for key, name in rows.items()])
    return _shown(conn, _get(conn, ask_id))


def _add_items(conn: sqlite3.Connection, ask_id: str, rows: list[tuple[str, str, str | None, str]]) -> None:
    conn.executemany("INSERT INTO ask_items (ask_id, n, file_id, wish, who, name) VALUES (?, ?, ?, ?, ?, ?)",
                     [(ask_id, n, *row) for n, row in enumerate(rows)])


def decline(conn: sqlite3.Connection, ask_id: str, numbers: list[int], declined: bool) -> None:
    if _get(conn, ask_id)["direction"] != "in":
        raise AskError("Only the person who was asked can say no.")
    conn.executemany("UPDATE ask_items SET answer = ? WHERE ask_id = ? AND n = ?", [("declined" if declined else None, ask_id, n) for n in numbers])


def remove(conn: sqlite3.Connection, ask_id: str) -> None:
    _get(conn, ask_id)
    conn.execute("DELETE FROM asks WHERE id = ?", (ask_id,))


# The files

def _seal(head: bytes, key: bytes, purpose: bytes, sheet: _Sheet) -> bytes:
    nonce = secrets.token_bytes(12)
    return head + nonce + backup.code_cipher(key, purpose).encrypt(nonce, sheet.model_dump_json().encode(), head)


def _unseal(data: bytes, head: bytes, key: bytes, purpose: bytes) -> bytes:
    body = data[len(head):]
    return backup.code_cipher(key, purpose).decrypt(body[:12], body[12:], head)


def save(conn: sqlite3.Connection, ask_id: str, note: str = "") -> dict[str, Any]:
    """The file to hand over. A request gets a new code each time, which is shown once and kept nowhere."""
    ask, now = _get(conn, ask_id), sync._now()
    if ask["direction"] == "out":
        items = [Item(file_id=row["file_id"], name=row["name"][:1000], wish=row["wish"], who=row["who"])
                 for row in conn.execute("SELECT * FROM ask_items WHERE ask_id = ? ORDER BY n", (ask_id,))]
        code = backup.new_code(CODE_BYTES)
        sheet = _Request(id=ask_id, sender=own.load(conn).account, owner=ask["person"], note=ask["note"], made_at=ask["made_at"], answer_key=ask["answer_key"], items=items)
        return {"data": _seal(REQUEST, backup.read_code(code, CODE_BYTES) or b"", b"drive-auditor request", sheet), "code": code, "file_name": f"Drive Auditor request {now[:10]}.darequest"}
    note = _plain(note)
    conn.execute("UPDATE asks SET answer = ?, answered_at = ? WHERE id = ?", (note, now, ask_id))
    answer = _Answer(note=note, made_at=now, states=[item["state"] for item in _shown(conn, ask)["items"]])
    return {"data": _seal(ANSWER + bytes.fromhex(ask_id), bytes.fromhex(ask["answer_key"]), b"drive-auditor answer", answer), "code": None,
            "file_name": f"Drive Auditor answer {now[:10]}.daanswer"}


def open_file(conn: sqlite3.Connection, data: bytes, code: str) -> dict[str, Any]:
    """Take in a request for this account, or the answer to one it made. Nothing in Drive is read or changed."""
    if len(data) > MOST_BYTES:
        raise AskError("This file is too large to be a request.")
    try:
        if data.startswith(REQUEST):
            return _open_request(conn, data, code)
        if data.startswith(ANSWER):
            return _open_answer(conn, data)
    except ValidationError:
        raise AskError("This file holds something Drive Auditor doesn't expect, so it wasn't opened. A newer version may have made it.") from None
    raise AskError("This isn't a request or an answer from Drive Auditor.")


def _open_request(conn: sqlite3.Connection, data: bytes, code: str) -> dict[str, Any]:
    key = backup.read_code(code, CODE_BYTES)
    if key is None:
        raise AskError("That isn't a complete code. It has six groups of four letters and numbers.")
    try:
        sheet = _Request.model_validate_json(_unseal(data, REQUEST, key, b"drive-auditor request"))
    except (InvalidTag, ValueError) as exc:
        if isinstance(exc, ValidationError):
            raise
        raise AskError("The code doesn't open this file. Each time a request is saved it gets a new code, so check that they belong together.") from None
    me, owner = own.load(conn), sheet.owner.lower()
    if not me.is_mine(None, owner):
        raise AskError(f"This request is for {owner}, not for the account you're using here. Switch accounts, then open it again.")
    if any((item.wish == "close") != (item.who is None) or item.who and me.is_mine(None, item.who) for item in sheet.items):
        raise AskError("This request asks for something Drive Auditor doesn't do, so it wasn't opened.")
    old = conn.execute("SELECT direction FROM asks WHERE id = ?", (sheet.id,)).fetchone()
    if old is None:
        conn.execute("INSERT INTO asks (id, direction, person, note, made_at, added_at, answer_key) VALUES (?, 'in', ?, ?, ?, ?, ?)",
                     (sheet.id, sheet.sender.lower(), _plain(sheet.note), sheet.made_at, sync._now(), sheet.answer_key))
        rows = {(item.file_id, item.wish, item.who.lower() if item.who else None): _plain(item.name) for item in sheet.items}
        _add_items(conn, sheet.id, [(*key, name) for key, name in rows.items()])
    return {**_shown(conn, _get(conn, sheet.id)), "again": old is not None}


def _open_answer(conn: sqlite3.Connection, data: bytes) -> dict[str, Any]:
    head = data[:len(ANSWER) + 16]
    ask = conn.execute("SELECT * FROM asks WHERE id = ? AND direction = 'out'", (head[len(ANSWER):].hex(),)).fetchone()
    if ask is None:
        raise AskError("This answers a request that isn't here. Open it in the account that made the request.")
    try:
        sheet = _Answer.model_validate_json(_unseal(data, head, bytes.fromhex(ask["answer_key"]), b"drive-auditor answer"))
    except (InvalidTag, ValueError) as exc:
        if isinstance(exc, ValidationError):
            raise
        raise AskError("This answer is damaged or was changed on the way. Ask for it again.") from None
    if len(sheet.states) != conn.execute("SELECT COUNT(*) FROM ask_items WHERE ask_id = ?", (ask["id"],)).fetchone()[0]:
        raise AskError("This answer doesn't fit the request. Ask for it again.")
    older = ask["answered_at"] is not None and sheet.made_at < ask["answered_at"]
    if not older:
        conn.execute("UPDATE asks SET answer = ?, answered_at = ? WHERE id = ?", (_plain(sheet.note), sheet.made_at, ask["id"]))
        conn.executemany("UPDATE ask_items SET answer = ? WHERE ask_id = ? AND n = ?", [(state, ask["id"], n) for n, state in enumerate(sheet.states)])
    return {**_shown(conn, _get(conn, ask["id"])), "again": older}
