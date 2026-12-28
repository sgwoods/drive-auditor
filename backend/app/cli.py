"""Command line for sign-in and sync. It never changes anything in Google Drive."""

from __future__ import annotations

import argparse
import os
import sys
import threading
import webbrowser
from pathlib import Path

from . import auth, config, db, secret_store, sync, tasks
from .drive_client import DriveError, ReauthRequired


def _client_import(args: argparse.Namespace) -> int:
    auth.import_client(args.file)
    print("The OAuth client is saved in the Keychain. Now delete the downloaded file:")
    print(f"  {args.file}")
    return 0


def _auth_add(args: argparse.Namespace) -> int:
    print("Your browser will open so you can sign in to Google.")
    meta = auth.sign_in(args.profile, args.label)
    print(f"Signed in. Profile '{meta['slug']}' is {meta['email']}.")
    return 0


def _auth_status(args: argparse.Namespace) -> int:
    profiles = auth.list_profiles()
    if not profiles:
        print("No profiles yet. Add one with: drive-auditor auth add <profile>")
    failed = False
    for meta in profiles:
        try:
            auth.load_credentials(meta["slug"])
            status = "signed in"
        except ReauthRequired:
            status = f"sign in again with: drive-auditor auth add {meta['slug']}"
            failed = True
        except DriveError as exc:
            status = f"not checked: {exc}"
            failed = True
        print(f"{meta['slug']}  {meta['email']}  {status}")
    return int(failed)


def _sync(args: argparse.Namespace) -> int:
    if args.mode == "full":
        print("Reading Drive metadata. Large accounts can take a while.")
    result = tasks.run_sync(args.profile, args.mode, lambda stage, count: print(f"  {count} {stage}", flush=True))
    print(f"Sync finished: {result.total_files} files, {result.changed} read, {result.removed} removed.")
    if result.unknown_permissions:
        print(f"Sharing could not be read for {result.unknown_permissions} files. They are not counted as private.")
    if result.needs_full_sync:
        print(f"A folder changed in a way that can affect files below it. Run: drive-auditor sync full {args.profile}")
    return 0


def _summary(args: argparse.Namespace) -> int:
    auth.get_profile(args.profile)
    conn = db.connect_readonly(config.db_path(args.profile))
    try:
        state = conn.execute("SELECT * FROM sync_state WHERE id = 1").fetchone()
        if state is None or not state["last_full_sync_at"]:
            print(f"No sync yet. Run: drive-auditor sync full {args.profile}")
            return 1

        def count(sql: str) -> int:
            return conn.execute(sql).fetchone()[0]

        link = "SELECT COUNT(DISTINCT file_id) FROM permissions WHERE type = 'anyone' AND deleted = 0"
        rows = [
            ("Files", count("SELECT COUNT(*) FROM files")),
            ("Not owned by you", count("SELECT COUNT(*) FROM files WHERE owned_by_me = 0")),
            ("Shared", count("SELECT COUNT(*) FROM files WHERE shared = 1")),
            ("Open to anyone with the link", count(link)),
            ("  of those, anyone can edit", count(link + " AND role = 'writer'")),
            ("Risk score 50 or higher", count("SELECT COUNT(*) FROM files WHERE risk_score >= 50")),
            ("Sharing could not be read", count("SELECT COUNT(*) FROM files WHERE permissions_known = 0")),
        ]
        for label, value in rows:
            print(f"{label:<32}{value:>8}")
        print(f"Last full sync: {state['last_full_sync_at']}")
        print(f"Last incremental sync: {state['last_incremental_sync_at'] or 'never'}")
        if state["needs_full_sync"]:
            print("A full sync is recommended.")
        if args.top:
            print(f"\nHighest risk (up to {args.top}):")
            for row in conn.execute("SELECT risk_score, full_path, risk_reasons FROM files WHERE risk_score > 0"
                                    " ORDER BY risk_score DESC, full_path LIMIT ?", (args.top,)):
                print(f"{row['risk_score']:>4}  {row['full_path']}  {row['risk_reasons']}")
    finally:
        conn.close()
    return 0


def _check(args: argparse.Namespace) -> int:
    problems = config.permission_problems()
    print("Files in ~/.drive-auditor/: " + ("private to you" if not problems else "problems found"))
    for problem in problems:
        print(f"  {problem}")
    has_client = secret_store.get_client() is not None
    print("OAuth client in the Keychain: " + ("yes" if has_client else "no"))
    missing = False
    for meta in auth.list_profiles():
        present = secret_store.get_token(meta["slug"]) is not None
        missing |= not present
        print(f"Sign-in for '{meta['slug']}' in the Keychain: " + ("yes" if present else "no"))
    return int(bool(problems) or not has_client or missing)


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    from .main import HOST, PORT, create_app
    config.ensure_home()
    address = f"http://{HOST}:{PORT}"
    print(f"Drive Auditor is at {address}. Press Control-C to stop.")
    if not args.no_browser:
        timer = threading.Timer(1.0, webbrowser.open, [address])
        timer.daemon = True
        timer.start()
    uvicorn.run(create_app(), host=HOST, port=PORT, log_level="warning", access_log=False,
                server_header=False, timeout_graceful_shutdown=2)
    return 0


def _positive(value: str) -> int:
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("must be 0 or more")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="drive-auditor", description="Audit Google Drive sharing, read-only.")
    commands = parser.add_subparsers(dest="command", required=True)

    client = commands.add_parser("client", help="manage the Google OAuth client")
    client_commands = client.add_subparsers(dest="action", required=True)
    client_import = client_commands.add_parser("import", help="save a downloaded client file in the Keychain")
    client_import.add_argument("file", type=Path)
    client_import.set_defaults(run=_client_import)

    account = commands.add_parser("auth", help="sign in and list accounts")
    account_commands = account.add_subparsers(dest="action", required=True)
    add = account_commands.add_parser("add", help="sign in a new account, or renew an existing one")
    add.add_argument("profile")
    add.add_argument("--label")
    add.set_defaults(run=_auth_add)
    account_commands.add_parser("status", help="check every sign-in").set_defaults(run=_auth_status)

    sync_command = commands.add_parser("sync", help="read Drive metadata into the local database")
    sync_command.add_argument("mode", choices=["full", "incremental"])
    sync_command.add_argument("profile")
    sync_command.set_defaults(run=_sync)

    summary = commands.add_parser("summary", help="show counts from the last sync, without using Google")
    summary.add_argument("profile")
    summary.add_argument("--top", type=_positive, default=0, help="also list this many of the riskiest files")
    summary.set_defaults(run=_summary)

    serve = commands.add_parser("serve", help="open the web page, on this computer only")
    serve.add_argument("--no-browser", action="store_true", help="do not open the browser")
    serve.set_defaults(run=_serve)

    commands.add_parser("check", help="check file permissions and Keychain entries").set_defaults(run=_check)
    return parser


def main(argv: list[str] | None = None) -> int:
    os.umask(0o077)
    args = build_parser().parse_args(argv)
    try:
        return args.run(args)
    except ReauthRequired as exc:
        name = getattr(args, "profile", "<profile>")
        print(f"{exc} Sign in again with: drive-auditor auth add {name}", file=sys.stderr)
    except (auth.AuthError, config.ConfigError, db.DatabaseError, DriveError,
            secret_store.SecretStoreError, sync.SyncError) as exc:
        print(exc, file=sys.stderr)
    except KeyboardInterrupt:
        print("Stopped. An unfinished sync leaves the previous data unchanged.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
