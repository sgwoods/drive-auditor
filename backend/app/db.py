"""SQLite setup, migrations and connections. One database per Google account."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from . import config

# Kept in step with docs/DESIGN.md section 4. Additions are explained in docs/OPEN-CHANGES.md.
SCHEMA_V1 = """
CREATE TABLE sync_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    account_email TEXT NOT NULL,
    root_folder_id TEXT,
    start_page_token TEXT,
    last_full_sync_at TEXT,
    last_incremental_sync_at TEXT,
    total_files INTEGER DEFAULT 0,
    needs_full_sync INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE files (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    is_folder INTEGER NOT NULL DEFAULT 0,
    drive_id TEXT,
    owned_by_me INTEGER NOT NULL DEFAULT 0,
    owner_email TEXT,
    owner_display_name TEXT,
    shared INTEGER NOT NULL DEFAULT 0,
    trashed INTEGER NOT NULL DEFAULT 0,
    can_share INTEGER NOT NULL DEFAULT 0,
    copy_requires_writer_permission INTEGER NOT NULL DEFAULT 0,
    size_bytes INTEGER,
    created_time TEXT,
    modified_time TEXT,
    web_view_link TEXT,
    full_path TEXT,
    depth INTEGER DEFAULT 0,
    risk_score INTEGER DEFAULT 0,
    risk_reasons TEXT,
    synced_at TEXT NOT NULL,
    permissions_known INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE file_parents (
    file_id TEXT NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    parent_id TEXT NOT NULL,
    PRIMARY KEY (file_id, parent_id)
);
CREATE TABLE permissions (
    file_id TEXT NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    permission_id TEXT NOT NULL,
    type TEXT NOT NULL,
    role TEXT NOT NULL,
    email_address TEXT,
    domain TEXT,
    display_name TEXT,
    allow_file_discovery INTEGER DEFAULT 0,
    deleted INTEGER DEFAULT 0,
    expiration_time TEXT,
    inherited INTEGER DEFAULT 0,
    inherited_from TEXT,
    PRIMARY KEY (file_id, permission_id)
);
CREATE TABLE trusted_identities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    match_type TEXT NOT NULL CHECK (match_type IN ('email', 'domain')),
    value TEXT NOT NULL UNIQUE,
    label TEXT NOT NULL,
    notes TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE jobs (
    id TEXT PRIMARY KEY,
    job_type TEXT NOT NULL,
    status TEXT NOT NULL,
    parameters_json TEXT NOT NULL,
    total_items INTEGER DEFAULT 0,
    actionable_items INTEGER DEFAULT 0,
    skipped_items INTEGER DEFAULT 0,
    succeeded_items INTEGER DEFAULT 0,
    failed_items INTEGER DEFAULT 0,
    created_at TEXT NOT NULL,
    started_at TEXT,
    completed_at TEXT
);
CREATE TABLE job_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    file_id TEXT NOT NULL,
    file_name TEXT NOT NULL,
    file_path TEXT,
    depth INTEGER DEFAULT 0,
    permission_id TEXT,
    target_type TEXT,
    target_email TEXT,
    old_role TEXT,
    new_role TEXT,
    action TEXT NOT NULL,
    skip_reason TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    error_message TEXT,
    executed_at TEXT
);
CREATE TABLE audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT,
    timestamp TEXT NOT NULL,
    action TEXT NOT NULL,
    file_id TEXT NOT NULL,
    file_name TEXT,
    file_path TEXT,
    permission_id TEXT,
    target_type TEXT,
    target_email TEXT,
    old_role TEXT,
    new_role TEXT,
    status TEXT NOT NULL,
    error_message TEXT
);
CREATE INDEX idx_files_owned ON files(owned_by_me, trashed);
CREATE INDEX idx_files_risk ON files(risk_score DESC);
CREATE INDEX idx_files_path ON files(full_path);
CREATE INDEX idx_file_parents_parent ON file_parents(parent_id);
CREATE INDEX idx_perms_type_role ON permissions(type, role);
CREATE INDEX idx_perms_email ON permissions(email_address);
CREATE INDEX idx_perms_domain ON permissions(domain);
CREATE INDEX idx_job_items_job_status ON job_items(job_id, status, depth);
"""

# Where each share starts, and the owner's private list of things to fix in Phase 3.
SCHEMA_V2 = """
ALTER TABLE permissions ADD COLUMN source_file_id TEXT;
CREATE INDEX idx_perms_source ON permissions(source_file_id, permission_id);
CREATE TABLE fix_list (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL CHECK (kind IN ('file', 'email', 'domain')),
    value TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE (kind, value)
);
"""

# Trust gets levels, and family or work become groups, which say who someone is rather than how far to trust them.
SCHEMA_V3 = """
ALTER TABLE trusted_identities ADD COLUMN level TEXT NOT NULL DEFAULT 'trusted'
    CHECK (level IN ('trusted', 'mostly', 'uncertain'));
CREATE TABLE people_groups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
    created_at TEXT NOT NULL
);
CREATE TABLE group_members (
    group_id INTEGER NOT NULL REFERENCES people_groups(id) ON DELETE CASCADE,
    match_type TEXT NOT NULL CHECK (match_type IN ('email', 'domain')),
    value TEXT NOT NULL,
    PRIMARY KEY (group_id, match_type, value)
);
INSERT INTO people_groups (name, created_at) VALUES ('Family', strftime('%Y-%m-%dT%H:%M:%SZ', 'now'));
INSERT INTO people_groups (name, created_at)
    SELECT 'Work', MIN(created_at) FROM trusted_identities WHERE label = 'work' HAVING COUNT(*) > 0;
INSERT INTO group_members (group_id, match_type, value)
    SELECT g.id, t.match_type, t.value FROM trusted_identities t JOIN people_groups g ON g.name = t.label
    WHERE t.label IN ('family', 'work');
UPDATE trusted_identities SET label = 'trusted_external' WHERE label IN ('family', 'work');
"""
# No link to files, so a full sync, which refills that table, keeps what was chosen by hand.
SCHEMA_V4 = """
CREATE TABLE collections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
    terms TEXT NOT NULL,
    people TEXT NOT NULL DEFAULT '[]',
    match TEXT NOT NULL DEFAULT 'both' CHECK (match IN ('both', 'either')),
    include_inside INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE collection_files (
    collection_id INTEGER NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    file_id TEXT NOT NULL,
    included INTEGER NOT NULL,
    PRIMARY KEY (collection_id, file_id)
);
CREATE TABLE linked_addresses (
    email TEXT PRIMARY KEY,
    main TEXT NOT NULL,
    name TEXT
);
CREATE INDEX linked_by_main ON linked_addresses (main);
"""
# origin_id is the item where the access starts, so a preview can show one row for a folder and everything in it.
SCHEMA_V5 = """
ALTER TABLE job_items ADD COLUMN origin_id TEXT;
ALTER TABLE jobs ADD COLUMN message TEXT NOT NULL DEFAULT '';
CREATE INDEX idx_job_items_origin ON job_items(job_id, origin_id);
CREATE INDEX idx_audit_job ON audit_log(job_id);
"""
SCHEMA_V6 = """
CREATE TABLE copies (
    original_id TEXT PRIMARY KEY,
    copy_id TEXT NOT NULL,
    name TEXT NOT NULL,
    owner_email TEXT,
    copied_at TEXT NOT NULL
);
CREATE TABLE old_accounts (
    email TEXT PRIMARY KEY,
    note TEXT NOT NULL DEFAULT '',
    closed_at TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_files_owner ON files(owner_email);
"""
SCHEMA_V7 = """
CREATE TABLE kept_public (
    file_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL
);
"""
# Names you chose, and names of people whose access was removed, so they can still be found.
SCHEMA_V8 = """
CREATE TABLE person_names (
    email TEXT NOT NULL,
    name TEXT NOT NULL,
    chosen INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (email, chosen)
);
CREATE INDEX idx_audit_person ON audit_log(target_email);
"""
# What a copy came from stays known after you leave the original, when Drive no longer shows it to you.
SCHEMA_V9 = """
ALTER TABLE copies ADD COLUMN path TEXT;
ALTER TABLE copies ADD COLUMN left_at TEXT;
UPDATE copies SET path = (SELECT full_path FROM files WHERE id = original_id);
"""
SCHEMA_V10 = """
CREATE TABLE notices (
    kind TEXT NOT NULL,
    file_id TEXT NOT NULL,
    name TEXT NOT NULL,
    path TEXT,
    owner_email TEXT,
    inside INTEGER NOT NULL DEFAULT 0,
    found_at TEXT NOT NULL,
    PRIMARY KEY (kind, file_id)
);
"""
# The id Google gives this account on every file, whichever of its addresses was used.
SCHEMA_V11 = """
ALTER TABLE sync_state ADD COLUMN my_permission_id TEXT;
CREATE TABLE plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    template TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('person', 'address', 'group', 'domain')),
    value TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (template, kind, value)
);
CREATE TABLE plan_steps (
    plan_id INTEGER NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
    step TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('done', 'skipped')),
    at TEXT NOT NULL,
    PRIMARY KEY (plan_id, step)
);
CREATE TABLE not_same (
    email TEXT NOT NULL,
    other TEXT NOT NULL,
    PRIMARY KEY (email, other)
);
"""
# Priority To Do: when each share was first seen, what was set aside, which fixes are approved, and rules for collections.
SCHEMA_V12 = """
CREATE TABLE access_seen (
    file_id TEXT NOT NULL,
    permission_id TEXT NOT NULL,
    edits INTEGER NOT NULL,
    found_at TEXT,
    PRIMARY KEY (file_id, permission_id)
) WITHOUT ROWID;
CREATE TABLE todo_aside (
    kind TEXT NOT NULL,
    item TEXT NOT NULL,
    at TEXT NOT NULL,
    PRIMARY KEY (kind, item)
);
CREATE TABLE todo_fixes (
    fix TEXT PRIMARY KEY,
    approved INTEGER NOT NULL,
    at TEXT NOT NULL
);
CREATE TABLE todo_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    collection_id INTEGER NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    rule TEXT NOT NULL CHECK (rule IN ('links', 'editors')),
    created_at TEXT NOT NULL,
    UNIQUE (collection_id, rule)
);
"""
SCHEMA_V13 = """
ALTER TABLE people_groups ADD COLUMN family INTEGER NOT NULL DEFAULT 0;
UPDATE people_groups SET family = 1 WHERE instr(lower(name), 'family') > 0;
"""
SCHEMA_V14 = """
ALTER TABLE sync_state ADD COLUMN words_used TEXT;
"""
# SQLite can't change a CHECK, so the table is made again to allow a fourth level.
SCHEMA_V15 = """
CREATE TABLE trust_new (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    match_type TEXT NOT NULL CHECK (match_type IN ('email', 'domain')),
    value TEXT NOT NULL UNIQUE,
    label TEXT NOT NULL,
    notes TEXT,
    created_at TEXT NOT NULL,
    level TEXT NOT NULL DEFAULT 'trusted' CHECK (level IN ('trusted', 'mostly', 'uncertain', 'untrusted'))
);
INSERT INTO trust_new (id, match_type, value, label, notes, created_at, level)
    SELECT id, match_type, value, label, notes, created_at, level FROM trusted_identities;
DROP TABLE trusted_identities;
ALTER TABLE trust_new RENAME TO trusted_identities;
"""
SCHEMA_V16 = """
CREATE TABLE finished (
    file_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL
);
"""
SCHEMA_V17 = """
CREATE TABLE score_history (
    at TEXT PRIMARY KEY,
    score INTEGER NOT NULL,
    formula INTEGER NOT NULL
);
"""
SCHEMA_V18 = """
CREATE TABLE job_moves (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    file_id TEXT NOT NULL,
    old_parent TEXT,
    to_id TEXT,
    trail TEXT NOT NULL,
    about TEXT NOT NULL,
    new_parent TEXT,
    UNIQUE (job_id, file_id)
);
"""
SCHEMA_V19 = """
CREATE TABLE asks (
    id TEXT PRIMARY KEY,
    direction TEXT NOT NULL CHECK (direction IN ('out', 'in')),
    person TEXT NOT NULL,
    note TEXT NOT NULL,
    made_at TEXT NOT NULL,
    added_at TEXT NOT NULL,
    answer_key TEXT NOT NULL,
    answer TEXT,
    answered_at TEXT
);
CREATE TABLE ask_items (
    ask_id TEXT NOT NULL REFERENCES asks(id) ON DELETE CASCADE,
    n INTEGER NOT NULL,
    file_id TEXT NOT NULL,
    wish TEXT NOT NULL CHECK (wish IN ('close', 'view', 'remove')),
    who TEXT,
    name TEXT NOT NULL,
    answer TEXT,
    PRIMARY KEY (ask_id, n)
);
"""
# Photo dates come with the next full sync. They stay NULL until Google has been asked, and are empty when it has none.
SCHEMA_V20 = """
ALTER TABLE files ADD COLUMN taken_time TEXT;
ALTER TABLE files ADD COLUMN camera TEXT;
ALTER TABLE sync_state ADD COLUMN no_descriptions INTEGER NOT NULL DEFAULT 0;
CREATE TABLE loose_skipped (
    file_id TEXT PRIMARY KEY,
    skipped_at TEXT NOT NULL
);
CREATE TABLE filed (
    file_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    created_time TEXT,
    taken TEXT,
    camera TEXT,
    folder_name TEXT NOT NULL,
    filed_at TEXT NOT NULL,
    in_drive INTEGER NOT NULL DEFAULT 0
);
"""
SCHEMA_V21 = """
CREATE TABLE name_skipped (
    folder_id TEXT PRIMARY KEY,
    skipped_at TEXT NOT NULL
);
CREATE TABLE job_renames (
    id INTEGER PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    file_id TEXT NOT NULL,
    old_name TEXT NOT NULL,
    new_name TEXT NOT NULL,
    UNIQUE (job_id, file_id)
);
"""
SCHEMA_V22 = """
CREATE TABLE kept_dates (
    id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL UNIQUE REFERENCES job_items(id) ON DELETE CASCADE,
    job_id TEXT NOT NULL,
    file_id TEXT NOT NULL,
    modified TEXT NOT NULL,
    span TEXT,
    state TEXT NOT NULL DEFAULT 'open'
);
CREATE INDEX kept_dates_file ON kept_dates(file_id);
"""
SCHEMA_V23 = """
CREATE TABLE old_dates (
    file_id TEXT PRIMARY KEY,
    modified TEXT NOT NULL,
    source TEXT NOT NULL
);
"""
SCHEMA_V24 = """
ALTER TABLE kept_dates ADD COLUMN later TEXT;
DROP TABLE old_dates;
CREATE TABLE old_dates (
    file_id TEXT NOT NULL,
    modified TEXT NOT NULL,
    source TEXT NOT NULL,
    PRIMARY KEY (file_id, source)
);
"""
# What a source says about a photo or video, as it gave it, apart from where the file lives. A place name is worked out when it's shown.
# There is no row until the source has been asked, and place_read is 0 for rows from before places were asked for.
SCHEMA_V25 = """
CREATE TABLE photo_details (
    file_id TEXT PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
    source TEXT NOT NULL,
    taken TEXT,
    camera_make TEXT,
    camera_model TEXT,
    latitude REAL,
    longitude REAL,
    altitude REAL,
    width INTEGER,
    height INTEGER,
    duration_ms INTEGER,
    place_read INTEGER NOT NULL DEFAULT 1
);
INSERT INTO photo_details (file_id, source, taken, camera_model, place_read)
    SELECT id, 'drive', NULLIF(taken_time, ''), NULLIF(camera, ''), 0 FROM files
    WHERE taken_time IS NOT NULL AND (mime_type LIKE 'image/%' OR mime_type LIKE 'video/%');
ALTER TABLE files DROP COLUMN taken_time;
ALTER TABLE files DROP COLUMN camera;
ALTER TABLE files ADD COLUMN sha256 TEXT;
"""
MIGRATIONS = [SCHEMA_V1, SCHEMA_V2, SCHEMA_V3, SCHEMA_V4, SCHEMA_V5, SCHEMA_V6, SCHEMA_V7, SCHEMA_V8, SCHEMA_V9, SCHEMA_V10, SCHEMA_V11, SCHEMA_V12, SCHEMA_V13, SCHEMA_V14, SCHEMA_V15, SCHEMA_V16, SCHEMA_V17, SCHEMA_V18, SCHEMA_V19, SCHEMA_V20, SCHEMA_V21, SCHEMA_V22, SCHEMA_V23, SCHEMA_V24, SCHEMA_V25]


class DatabaseError(Exception):
    """The database is missing, too new, or belongs to another account."""


def _add_functions(conn: sqlite3.Connection) -> None:
    """What the searches call from SQL. Every connection has them, because a sync and a change also run searches, for the owner's rules."""
    from . import search  # It builds on the sync, which builds on this module.

    conn.create_function("fold", 1, search.fold, deterministic=True)
    conn.create_function("has_word", 2, search.has_word, deterministic=True)


def connect(path: Path) -> sqlite3.Connection:
    """Open a database for writing, creating or upgrading it when needed."""
    config.ensure_dir(path.parent)
    # SQLite gives its -wal and -shm files the same mode as the database file.
    os.close(os.open(path, os.O_RDWR | os.O_CREAT, config.FILE_MODE))
    path.chmod(config.FILE_MODE)
    conn = sqlite3.connect(path, timeout=5, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA foreign_keys = ON")
        _add_functions(conn)
        _migrate(conn)
    except BaseException:
        conn.close()
        raise
    return conn


def connect_readonly(path: Path) -> sqlite3.Connection:
    if not path.exists():
        raise DatabaseError("This profile has no database yet. Run a full sync first.")
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=5, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    _add_functions(conn)
    return conn


def _migrate(conn: sqlite3.Connection) -> None:
    # Checked first without a lock, so opening a current database never waits for a running sync.
    if conn.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS):
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version > len(MIGRATIONS):
            raise DatabaseError("This database was made by a newer version of Drive Auditor.")
        for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
            for statement in script.split(";"):
                if statement.strip():
                    conn.execute(statement)
            conn.execute(f"PRAGMA user_version = {number}")
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def bind_account(conn: sqlite3.Connection, email: str, now: str) -> None:
    """Tie the database to one account, and refuse any other from then on."""
    email = email.lower()
    row = conn.execute("SELECT account_email FROM sync_state WHERE id = 1").fetchone()
    if row and row["account_email"] != email:
        raise DatabaseError("This database belongs to a different Google account. Use another profile.")
    conn.execute("INSERT OR IGNORE INTO sync_state (id, account_email) VALUES (1, ?)", (email,))
    conn.execute(
        "INSERT OR IGNORE INTO trusted_identities (match_type, value, label, created_at)"
        " VALUES ('email', ?, 'self', ?)", (email, now))
