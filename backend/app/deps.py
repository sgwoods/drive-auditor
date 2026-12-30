"""Shared pieces for the API: opening the right account's database."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from typing import Annotated

import sqlite3
from fastapi import Depends, Header, HTTPException, Query

from . import auth, config, db, own, private_words, remediation, search, sync

_prepared: set[str] = set()
_prepare_lock = threading.Lock()


def profile_slug(profile: Annotated[str | None, Query()] = None,
                 x_profile_slug: Annotated[str | None, Header()] = None) -> str:
    slug = profile or x_profile_slug
    if not slug:
        raise HTTPException(400, "Choose an account.")
    auth.get_profile(slug)
    return slug


Slug = Annotated[str, Depends(profile_slug)]


def prepare(slug: str) -> None:
    """Upgrade a database made by an earlier version, once per run."""
    path = config.db_path(slug)
    with _prepare_lock:
        if str(path) in _prepared:
            return
        conn = db.connect(path)
        try:
            if conn.execute("SELECT 1 FROM permissions WHERE source_file_id IS NULL LIMIT 1").fetchone():
                with sync.exclusive(conn):
                    sync.rebuild_sources(conn)
            state = conn.execute("SELECT my_permission_id FROM sync_state").fetchone()
            if state and state[0] is None:
                with sync.exclusive(conn):
                    if own.learn(conn):
                        sync.rescore(conn, config.load_settings())
            used = conn.execute("SELECT words_used FROM sync_state").fetchone()
            if used and used[0] != private_words.signature(config.load_settings()):
                with sync.exclusive(conn):  # This version, or the settings file, looks for other private words.
                    sync.rescore(conn, config.load_settings())
            remediation.recover(conn, config.load_settings())
        finally:
            conn.close()
        _prepared.add(str(path))


def reader(slug: Slug) -> Iterator[sqlite3.Connection]:
    prepare(slug)
    conn = db.connect_readonly(config.db_path(slug))
    conn.create_function("fold", 1, search.fold, deterministic=True)
    conn.create_function("has_word", 2, search.has_word, deterministic=True)
    try:
        yield conn
    finally:
        conn.close()


Reader = Annotated[sqlite3.Connection, Depends(reader)]


@contextmanager
def writer(slug: str, locked: bool = True) -> Iterator[sqlite3.Connection]:
    """Change the local database only. Nothing here can reach Google Drive."""
    prepare(slug)
    conn = db.connect(config.db_path(slug))
    try:
        with sync.exclusive(conn) if locked else nullcontext():
            yield conn
    finally:
        conn.close()
