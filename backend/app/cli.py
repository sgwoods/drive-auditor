"""Command line for sign-in and sync. Changes to Drive are only made from the web page."""

from __future__ import annotations

import argparse
import getpass
import os
import sys
import threading
import webbrowser
from pathlib import Path

from . import auth, backup, config, db, login, restart, secret_store, sync, tasks
from .drive_client import DriveError, ReauthRequired


def _client_import(args: argparse.Namespace) -> int:
    auth.import_client(args.file)
    print("The OAuth client is saved in the Keychain. Now delete the downloaded file:")
    print(f"  {args.file}")
    return 0


def _auth_add(args: argparse.Namespace) -> int:
    print("Your browser will open so you can sign in to Google.")
    meta = auth.sign_in(args.profile, args.label, args.changes)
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
    if result.notices:
        print(f"{result.notices} changes to look at. They're on the Overview page.")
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

    from .access import Access
    from .daily import DailySync
    from .main import HOST, PORT, create_app
    config.ensure_home()
    address = f"http://{HOST}:{PORT}"

    def link(key: str) -> str:
        return f"{address}/open?key={key}"

    # In the background the output is a file, and a key doesn't belong in a file.
    access = Access() if args.background else Access(
        lambda key: print(f"To use another browser, open this link there:\n  {link(key)}", flush=True))
    print("Drive Auditor is running in the background." if args.background else f"Drive Auditor is running. Press Control-C to stop.\nIf your browser doesn't open, use this link once:"
          f"\n  {link(access.link_key)}", flush=True)
    if not args.no_browser:
        timer = threading.Timer(1.0, webbrowser.open, [link(access.link_key)])
        timer.daemon = True
        timer.start()
    app = create_app(access)
    DailySync(app.state.tasks).start()
    uvicorn.run(app, host=HOST, port=PORT, log_level="warning", access_log=False,
                server_header=False, timeout_graceful_shutdown=2)
    return 0


def _restart(args: argparse.Namespace) -> int:
    version = restart.restart(args.wait, not args.no_browser)
    print(f"Drive Auditor {version} is running" + (" and should open in your browser." if not args.no_browser else "."))
    print("It keeps running in the background. To stop it: make stop")
    return 0


def _stop(args: argparse.Namespace) -> int:
    print("Drive Auditor has stopped." if restart.stop(args.wait) else "Drive Auditor isn't running.")
    return 0


def _login(args: argparse.Namespace) -> int:
    if args.choice == "on":
        login.turn_on()
        print("Drive Auditor will start, and open its page, when you next log in.")
        print("macOS may ask whether it can use your backup folder. Allow that, or changes to sharing will stop at the backup.")
    elif args.choice == "off":
        login.turn_off()
        print("Drive Auditor won't start by itself any more. If it's running, it keeps running.")
    else:
        found = login.status()
        print("On, but it starts Drive Auditor from another folder. Run this again with 'on'." if found["elsewhere"] else "On." if found["on"] else "Off.")
    return 0


def _saved_code(typed: bool) -> str:
    code = None if typed else secret_store.get_backup_code()
    return code or getpass.getpass("Recovery code (it won't show as you type): ")


def _backup_setup(args: argparse.Namespace) -> int:
    folder = backup.check_folder(args.folder or backup.icloud_folder())
    code = secret_store.get_backup_code()
    if code is None:
        code = backup.new_code()
        print("This recovery code is the only way to open your backups if you lose this Mac.")
        print("Save it in your password manager now. Don't paste it into a chat, a document or a screenshot.\n")
        print(f"  {code}\n")
        if input("Once it's saved, type its last four characters: ").strip().upper() != code[-4:]:
            print("Those don't match, so nothing was set up. Run this again for a new code.", file=sys.stderr)
            return 1
        secret_store.set_backup_code(code)
    config.save_setting("backup_folder", str(folder))
    print(f"Backups will go to {folder}")
    if not backup.leaves_this_mac(folder):
        print("This folder seems to be on this Mac's own disk. Choose cloud storage or another disk to survive losing the Mac.")
    return _backup_now(args)


def _backup_now(args: argparse.Namespace) -> int:
    for meta in auth.list_profiles():
        path = backup.create(meta["slug"])
        print(f"Backed up '{meta['slug']}' and read it back: {path.name}")
    return 0


def _describe_backup(found: dict) -> str:
    return (f"{found['meta']['email']}, made {found['created_at']}: {found['files']} files, {found['changes']} recorded changes,"
            f" {found['collections']} collections, {found['fix_list']} on the fix list")


def _backup_check(args: argparse.Namespace) -> int:
    paths = [args.file] if args.file else [backup.newest(meta["slug"]) for meta in auth.list_profiles()]
    for path in paths:
        print(f"{path.name} restores correctly.\n  {_describe_backup(backup.inspect(path, _saved_code(args.type_code)))}")
    return 0


def _backup_restore(args: argparse.Namespace) -> int:
    code = _saved_code(args.type_code)
    print(_describe_backup(backup.inspect(args.file, code)))
    if input("Replace what's on this Mac with this backup? Type yes: ").strip().lower() != "yes":
        print("Nothing was changed.")
        return 1
    slug = backup.restore(args.file, code)["meta"]["slug"]
    if secret_store.get_backup_code() is None:
        secret_store.set_backup_code(code)
    print(f"Restored. What it replaced is in ~/.drive-auditor/profiles/{slug}/snapshots/.")
    print(f"Now run a full sync: drive-auditor sync full {slug}")
    return 0


def _positive(value: str) -> int:
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("must be 0 or more")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="drive-auditor", description="Audit Google Drive sharing.")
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
    allow = add.add_mutually_exclusive_group()
    allow.add_argument("--allow-changes", dest="changes", action="store_true", default=None,
                       help="ask Google for access that can change sharing")
    allow.add_argument("--read-only", dest="changes", action="store_false", help="ask for names, details and sharing only")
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
    serve.add_argument("--background", action="store_true", help=argparse.SUPPRESS)
    serve.set_defaults(run=_serve)
    again = commands.add_parser("restart", help="stop the running web page and start this version in the background")
    again.add_argument("--no-browser", action="store_true", help="do not open the browser")
    again.set_defaults(run=_restart)
    ends = commands.add_parser("stop", help="stop the running web page")
    ends.set_defaults(run=_stop)
    for command in (again, ends):
        command.add_argument("--wait", type=_positive, default=600, metavar="SECONDS",
                             help="how long to wait for a sync or change to finish (default 600)")

    at_login = commands.add_parser("login", help="start when you log in to this Mac, or stop doing so")
    at_login.add_argument("choice", choices=("on", "off", "status"))
    at_login.set_defaults(run=_login)

    saved = commands.add_parser("backup", help="encrypted backups")
    saved_commands = saved.add_subparsers(dest="action", required=True)
    setup = saved_commands.add_parser("setup", help="get a recovery code and make the first backup, in iCloud Drive unless you name a folder")
    setup.add_argument("folder", type=Path, nargs="?", help="iCloud Drive if left out")
    setup.set_defaults(run=_backup_setup)
    saved_commands.add_parser("now", help="back up every account").set_defaults(run=_backup_now)
    for name, needed, text, run in (("check", "?", "restore into a temporary folder, to prove it works", _backup_check),
                                    ("restore", None, "replace an account's database with a backup", _backup_restore)):
        command = saved_commands.add_parser(name, help=text)
        command.add_argument("file", type=Path, nargs=needed)
        command.add_argument("--type-code", action="store_true", help="type the recovery code instead of using the Keychain")
        command.set_defaults(run=run)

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
    except (auth.AuthError, backup.BackupError, config.ConfigError, db.DatabaseError, DriveError, login.LoginError,
            restart.RestartError, secret_store.SecretStoreError, sync.SyncError) as exc:
        print(exc, file=sys.stderr)
    except KeyboardInterrupt:
        print("Stopped. An unfinished sync leaves the previous data unchanged.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
