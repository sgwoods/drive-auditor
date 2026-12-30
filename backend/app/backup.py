"""Encrypted backups of each account's database, and restoring them.

A backup holds the change history, trust levels, groups, collections and fix list, plus the last sync. It never holds a
sign-in. The recovery code is the only key: it is kept in the Keychain, and the owner keeps a copy somewhere else.
"""

from __future__ import annotations

import base64
import json
import os
import re
import secrets
import sqlite3
import struct
import tempfile
import zlib
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from . import config, db, secret_store

MAGIC = b"DriveAuditorBackup1\n"
SUFFIX = ".dabackup"
KEEP_BACKUPS = 30
KEEP_DAYS = 60  # Also the last backup of each of these days, so a busy day can't push out all the older ones.
KEEP_BYTES = 2 * 1024 ** 3  # Older daily ones go first once all backups of an account pass this. The newest 30 always stay.
KEEP_SNAPSHOTS = 10
CODE_BYTES = 20


class BackupError(Exception):
    """A backup could not be made, read or restored."""


def new_code(size: int = CODE_BYTES) -> str:
    text = base64.b32encode(secrets.token_bytes(size)).decode()
    return "-".join(text[i:i + 4] for i in range(0, len(text), 4))


def _cipher(code: str) -> AESGCM:
    raw = read_code(code, CODE_BYTES)
    if raw is None:
        raise BackupError("That isn't a complete recovery code.")
    return code_cipher(raw, b"drive-auditor backup")


def code_cipher(raw: bytes, purpose: bytes) -> AESGCM:
    # The code is random, not a password someone chose, so it needs no slow hashing.
    return AESGCM(HKDF(hashes.SHA256(), 32, None, purpose).derive(raw))


def read_code(code: str, size: int) -> bytes | None:
    """What a code from `new_code` stands for, forgiving the letters people mix up."""
    text = re.sub(r"[\s-]", "", code).upper().replace("0", "O").replace("1", "I").replace("8", "B")
    try:
        raw = base64.b32decode(text)
    except ValueError:
        return None
    return raw if len(raw) == size else None


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def _write_new(path: Path, data: bytes) -> None:
    """Write a whole file or nothing, readable only by its owner."""
    temp = path.with_name(f".{path.name}.tmp")
    try:
        with os.fdopen(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, config.FILE_MODE), "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _copy(source: Path, target: Path) -> None:
    """A consistent copy, even while the database is in use."""
    os.close(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, config.FILE_MODE))
    with closing(db.connect_readonly(source)) as old, closing(sqlite3.connect(target)) as new:
        old.backup(new)
        new.execute("PRAGMA journal_mode = DELETE")


def _prune(files: list[Path], keep: int) -> None:
    for path in sorted(files, reverse=True)[keep:]:
        path.unlink(missing_ok=True)


def _prune_backups(files: list[Path]) -> None:
    newest_first = sorted(files, reverse=True)
    recent, older = newest_first[:KEEP_BACKUPS], newest_first[KEEP_BACKUPS:]
    size, days = sum(path.stat().st_size for path in recent), {_day(path) for path in recent}
    oldest = date.today() - timedelta(days=KEEP_DAYS)
    for path in older:
        day = _day(path)
        # Newest first, so the first one seen for a day is that day's last.
        if day not in days and day >= oldest and size + path.stat().st_size <= KEEP_BYTES:
            days.add(day)
            size += path.stat().st_size
        else:
            path.unlink(missing_ok=True)


def _day(path: Path) -> date:
    """The day here, not in UTC, when a backup was made."""
    stamp = path.name.removesuffix(SUFFIX).rsplit("-", 1)[1]
    return datetime.strptime(stamp, "%Y%m%dT%H%M%S%fZ").replace(tzinfo=timezone.utc).astimezone().date()


def snapshot(slug: str, name: str) -> Path:
    """A local copy, for going back quickly. It does not protect against losing this Mac."""
    folder = config.ensure_dir(config.profile_dir(slug) / "snapshots")
    target = folder / f"{_stamp()}_{name}.db"
    _copy(config.db_path(slug), target)
    _prune(list(folder.glob("*.db")), KEEP_SNAPSHOTS)
    return target


def check_folder(folder: Path) -> Path:
    folder = folder.expanduser().resolve()
    if folder.is_relative_to(config.home()):
        raise BackupError("Choose a folder outside ~/.drive-auditor, so one accident can't take both.")
    for parent in (folder, *folder.parents):
        if (parent / ".git").exists():
            raise BackupError(f"{folder} is inside a git repository. Choose another folder.")
    if not folder.exists():
        if not folder.parent.is_dir():
            raise BackupError(f"{folder.parent} doesn't exist. Check the spelling, or connect the disk.")
        folder.mkdir(mode=config.DIR_MODE)
    return folder


def icloud_folder() -> Path:
    """The default place, so a backup outlives this Mac without anyone having to copy it."""
    drive = Path.home() / "Library" / "Mobile Documents" / "com~apple~CloudDocs"
    if not drive.is_dir():
        raise BackupError("iCloud Drive isn't turned on for this Mac. Turn it on, or give another folder:"
                          " drive-auditor backup setup <folder>")
    return drive / "Drive Auditor Backups"


def leaves_this_mac(folder: Path) -> bool:
    """Whether the folder looks like cloud storage or another disk."""
    return bool({"Mobile Documents", "CloudStorage"} & set(folder.parts)) or any("Dropbox" in part for part in folder.parts) \
        or folder.stat().st_dev != config.home().stat().st_dev


def status(slug: str) -> dict[str, Any]:
    folder = config.load_settings().backup_folder
    record = config.profile_dir(slug) / "backup.json"
    last = json.loads(record.read_text(encoding="utf-8"))["at"] if record.exists() else None
    return {"ready": bool(folder and secret_store.get_backup_code()), "folder": folder, "last_at": last}


def create(slug: str) -> Path:
    """Write an encrypted backup and read it back before calling it done."""
    setting, code = config.load_settings().backup_folder, secret_store.get_backup_code()
    if not setting or not code:
        raise BackupError("Backups aren't set up yet. Run: drive-auditor backup setup")
    folder = Path(setting)
    if not folder.is_dir():
        raise BackupError(f"The backup folder {folder} isn't available. If it's on another disk, connect it.")
    if not config.db_path(slug).exists():
        raise BackupError("This account has nothing to back up yet.")
    meta = json.loads(config.meta_path(slug).read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(dir=config.ensure_dir(config.profile_dir(slug)), prefix=".backup-") as temp:
        _copy(config.db_path(slug), Path(temp) / "copy.db")
        data = (Path(temp) / "copy.db").read_bytes()
    header = json.dumps({"meta": meta, "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}).encode()
    plain = struct.pack(">I", len(header)) + header + zlib.compress(data, 6)
    nonce = secrets.token_bytes(12)
    target = folder / f"drive-auditor-{slug}-{_stamp()}{SUFFIX}"
    try:
        _write_new(target, MAGIC + nonce + _cipher(code).encrypt(nonce, plain, MAGIC))
        if read(target, code)[1] != data:
            raise BackupError("The backup didn't match when it was read back.")
        own = re.compile(rf"drive-auditor-{re.escape(slug)}-\d{{8}}T\d+Z{re.escape(SUFFIX)}")
        _prune_backups([path for path in folder.iterdir() if own.fullmatch(path.name)])
    except OSError as exc:
        raise BackupError(f"The backup couldn't be written to {folder} ({exc.strerror}).") from exc
    config.write_private_json(config.profile_dir(slug) / "backup.json",
                              {"at": json.loads(header)["created_at"], "file": target.name})
    return target


def newest(slug: str) -> Path:
    setting = config.load_settings().backup_folder
    own = re.compile(rf"drive-auditor-{re.escape(slug)}-\d{{8}}T\d+Z{re.escape(SUFFIX)}")
    found = [path for path in Path(setting).iterdir() if own.fullmatch(path.name)] if setting and Path(setting).is_dir() else []
    if not found:
        raise BackupError(f"No backup of '{slug}' was found.")
    return max(found)


def read(path: Path, code: str) -> tuple[dict[str, Any], bytes]:
    """Decrypt a backup. A wrong code and a damaged file look the same, on purpose."""
    try:
        blob = path.read_bytes()
    except OSError as exc:
        raise BackupError(f"{path} couldn't be read ({exc.strerror}).") from exc
    if not blob.startswith(MAGIC):
        raise BackupError(f"{path.name} isn't a Drive Auditor backup.")
    start = len(MAGIC)
    try:
        plain = _cipher(code).decrypt(blob[start:start + 12], blob[start + 12:], MAGIC)
    except (InvalidTag, ValueError) as exc:
        raise BackupError("The recovery code doesn't match this backup, or the file is damaged.") from exc
    size = struct.unpack(">I", plain[:4])[0]
    return json.loads(plain[4:4 + size]), zlib.decompress(plain[4 + size:])


def _open_copy(data: bytes, folder: Path) -> Path:
    path = folder / "restored.db"
    _write_new(path, data)
    with closing(sqlite3.connect(path)) as conn:
        if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise BackupError("The database in this backup is damaged.")
    return path


def inspect(path: Path, code: str) -> dict[str, Any]:
    """Restore into a temporary folder and report what came back. Nothing in use is touched."""
    header, data = read(path, code)
    with tempfile.TemporaryDirectory(dir=config.ensure_home(), prefix=".check-") as temp:
        with closing(db.connect(_open_copy(data, Path(temp)))) as conn:
            email = conn.execute("SELECT account_email FROM sync_state").fetchone()[0]
            if email != header["meta"]["email"]:
                raise BackupError("The database in this backup belongs to another account.")
            counts = {name: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for name, table in (
                ("files", "files"), ("changes", "audit_log"), ("collections", "collections"), ("fix_list", "fix_list"))}
    return {**header, **counts}


def restore(path: Path, code: str) -> dict[str, Any]:
    """Put a backup in place. The database it replaces is kept as a snapshot."""
    found = inspect(path, code)
    meta, slug = found["meta"], config.validate_slug(found["meta"]["slug"])
    existing = config.meta_path(slug)
    if existing.exists() and json.loads(existing.read_text(encoding="utf-8"))["email"] != meta["email"]:
        raise BackupError(f"'{slug}' on this Mac belongs to another account. Nothing was changed.")
    folder = config.ensure_dir(config.profile_dir(slug))
    target = config.db_path(slug)
    if target.exists():
        try:
            with closing(db.connect_readonly(target)) as conn:
                busy = conn.execute("SELECT 1 FROM jobs WHERE status = 'running'").fetchone()
            if busy:
                raise BackupError("Changes are still running. Pause them, or close Drive Auditor and open it again.")
            snapshot(slug, "before_restore")
        except sqlite3.DatabaseError:  # Too damaged to copy, so set the files aside as they are.
            stamp = _stamp()
            for extra in ("", "-wal", "-shm"):
                part = target.with_name(target.name + extra)
                if part.exists():
                    os.replace(part, config.ensure_dir(folder / "snapshots") / f"{stamp}_damaged.db{extra}")
    with tempfile.TemporaryDirectory(dir=folder, prefix=".restore-") as temp:
        source = _open_copy(read(path, code)[1], Path(temp))
        os.close(os.open(target, os.O_RDWR | os.O_CREAT, config.FILE_MODE))
        # SQLite replaces the contents in one step, so a page that is open never sees half of each.
        with closing(sqlite3.connect(source)) as old, closing(sqlite3.connect(target, timeout=10)) as new:
            old.backup(new)
    with closing(db.connect(target)) as conn:
        # Drive has moved on since this backup, so unfinished changes must be planned again.
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE status IN ('dry_run', 'running', 'paused')")
        conn.execute("UPDATE sync_state SET needs_full_sync = 1")
    if not existing.exists():
        config.write_private_json(existing, meta)
    return found
