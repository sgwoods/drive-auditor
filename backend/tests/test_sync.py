"""Phase 1 tests. Google, the browser sign-in and the Keychain are all replaced."""

import json
from types import SimpleNamespace

import httplib2
import pytest
from google.auth.exceptions import RefreshError
from googleapiclient.errors import HttpError

from app import auth, cli, config, db, drive_client, secret_store, sync, tasks
from app.drive_client import DriveClient, DriveError, ReauthRequired

ME = "me@example.com"
NOW = "2026-01-01T00:00:00+00:00"
OWNER = {"id": "p-me", "type": "user", "role": "owner", "emailAddress": ME}
ANYONE = {"id": "anyoneWithLink", "type": "anyone", "role": "reader"}


def user(email, role="reader"):
    return {"id": f"p-{email}", "type": "user", "role": role, "emailAddress": email}


def item(file_id, name=None, parent="root", folder=False, permissions=(OWNER,), **extra):
    data = {
        "id": file_id, "name": name or file_id, "parents": [parent] if parent else [],
        "mimeType": sync.FOLDER if folder else "text/plain", "ownedByMe": True,
        "owners": [{"emailAddress": ME, "displayName": "Me"}],
        "shared": len(permissions or ()) > 1, "trashed": False,
        "capabilities": {"canShare": True}, "createdTime": "2020-01-01T00:00:00.000Z",
    }
    if permissions is not None:
        data["permissions"] = list(permissions)
    data.update(extra)
    return data


class FakeDrive:
    def __init__(self, files=(), changes=(), email=ME):
        self.files, self.changes, self.email = files, changes, email
        self.permissions = {}
        self.permission_calls = []
        self.calls = []

    def account_email(self):
        return self.email

    def my_permission_id(self):
        return "p-me"

    def root_folder_id(self):
        return "root"

    def start_page_token(self):
        self.calls.append("token")
        return "t1"

    def iter_files(self):
        self.calls.append("list")
        yield from self.files

    def list_permissions(self, file_id, patient=True):
        self.permission_calls.append(file_id)
        result = self.permissions[file_id]
        if isinstance(result, Exception):
            raise result
        return result

    def list_changes(self, start_token):
        self.calls.append(start_token)
        if isinstance(self.changes, Exception):
            raise self.changes
        return self.changes, "t2"


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    path = tmp_path / "home"
    monkeypatch.setenv("DRIVE_AUDITOR_HOME", str(path))
    return path


@pytest.fixture
def keychain(monkeypatch):
    saved = {}
    fake = SimpleNamespace(
        get_password=lambda service, name: saved.get((service, name)),
        set_password=lambda service, name, value: saved.__setitem__((service, name), value),
        delete_password=lambda service, name: saved.__delitem__((service, name)))
    monkeypatch.setattr(secret_store, "_keychain", lambda: fake)
    return saved


@pytest.fixture
def conn():
    connection = db.connect(config.db_path("test"))
    db.bind_account(connection, ME, NOW)
    yield connection
    connection.close()


def full(conn, *files, client=None):
    client = client or FakeDrive(files)
    return sync.full_sync(conn, client, config.Settings())


def change(data=None, file_id=None, removed=False):
    return {"changeType": "file", "fileId": file_id or data["id"], "removed": removed, "file": data}


def incremental(conn, *changes):
    return sync.incremental_sync(conn, FakeDrive(changes=changes), config.Settings())


def row(conn, file_id):
    return conn.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()


def reasons(conn, file_id):
    return json.loads(row(conn, file_id)["risk_reasons"])


# Full sync

def test_full_sync_takes_position_before_listing(conn):
    client = FakeDrive([item("a")])
    result = full(conn, client=client)
    state = conn.execute("SELECT * FROM sync_state").fetchone()
    assert client.calls == ["token", "list"]
    assert (state["start_page_token"], state["total_files"], state["needs_full_sync"]) == ("t1", 1, 0)
    assert result.total_files == 1


def test_paths_and_depths(conn):
    full(conn,
         item("deep", parent="sub"), item("sub", parent="top", folder=True), item("top", folder=True),
         item("theirs", parent=None, ownedByMe=False, folder=True), item("inside", parent="theirs"),
         item("lost", parent="gone"),
         item("loop1", parent="loop2", folder=True), item("loop2", parent="loop1", folder=True))
    found = {r["id"]: (r["full_path"], r["depth"]) for r in conn.execute("SELECT * FROM files")}
    assert found["top"] == ("/top", 1)
    assert found["deep"] == ("/top/sub/deep", 3)
    assert found["theirs"] == ("[Shared with Me]/theirs", 1)
    assert found["inside"] == ("[Shared with Me]/theirs/inside", 2)
    assert found["lost"] == ("[Orphaned]/lost", 1)
    assert found["loop1"][0].startswith("[Orphaned]/")
    assert all(path for path, _ in found.values())


def test_failed_full_sync_keeps_previous_data(conn):
    full(conn, item("a"))

    class Broken(FakeDrive):
        def iter_files(self):
            yield item("b")
            raise DriveError("down", 500)

    with pytest.raises(DriveError):
        full(conn, client=Broken())
    assert [r["id"] for r in conn.execute("SELECT id FROM files")] == ["a"]


def test_missing_and_long_permission_lists_are_fetched(conn):
    many = [OWNER] + [user(f"u{n}@x.example") for n in range(99)]
    client = FakeDrive([item("missing", permissions=None, shared=True), item("long", permissions=many),
                        item("private")])
    client.permissions = {"missing": [OWNER, ANYONE], "long": many + [user("last@x.example")]}
    full(conn, client=client)
    assert client.permission_calls == ["missing", "long"]
    assert conn.execute("SELECT COUNT(*) FROM permissions WHERE file_id = 'long'").fetchone()[0] == 101


def test_unreadable_permissions_are_marked_unknown(conn):
    client = FakeDrive([item("a", permissions=None, shared=True)])
    client.permissions = {"a": DriveError("no", 403)}
    assert full(conn, client=client).unknown_permissions == 1
    assert row(conn, "a")["permissions_known"] == 0
    assert "permissions_unknown" in reasons(conn, "a")


def test_other_permission_errors_stop_the_sync(conn):
    client = FakeDrive([item("a", permissions=None, shared=True)])
    client.permissions = {"a": DriveError("down", 500)}
    with pytest.raises(DriveError):
        full(conn, client=client)


def test_shared_drive_items_get_their_permissions(conn):
    data = item("a", permissions=None, parent="D", driveId="D", ownedByMe=False, shared=False)
    client = FakeDrive([data])
    inherited = {**user("x@other.example", "writer"),
                 "permissionDetails": [{"inherited": True, "inheritedFrom": "D"}]}
    client.permissions = {"a": [inherited]}
    full(conn, client=client)
    saved = conn.execute("SELECT * FROM permissions").fetchone()
    assert (saved["inherited"], saved["inherited_from"], saved["domain"]) == (1, "D", "other.example")
    assert (row(conn, "a")["shared"], row(conn, "a")["full_path"]) == (1, "[Shared Drive]/a")


def test_accounts_never_mix(conn):
    with pytest.raises(sync.SyncError):
        full(conn, client=FakeDrive([item("a")], email="other@example.com"))
    with pytest.raises(db.DatabaseError):
        db.bind_account(conn, "other@example.com", NOW)


def test_second_sync_is_refused_while_one_runs(conn):
    other = db.connect(config.db_path("test"))
    other.execute("PRAGMA busy_timeout = 0")
    conn.execute("BEGIN IMMEDIATE")
    with pytest.raises(sync.SyncError, match="Something else is using"):
        full(other, item("a"))
    conn.execute("ROLLBACK")
    other.close()


# Incremental sync

def test_incremental_updates_adds_and_removes(conn):
    full(conn, item("a", "old"), item("b"), item("c"))
    result = incremental(conn, change(item("a", "first")), change(item("a", "new")),
                         change(file_id="b", removed=True), change(item("c", trashed=True)), change(item("d")),
                         {"changeType": "drive"})
    assert {r["full_path"] for r in conn.execute("SELECT full_path FROM files")} == {"/new", "/d"}
    assert (result.changed, result.removed, result.needs_full_sync) == (2, 2, False)
    assert conn.execute("SELECT start_page_token FROM sync_state").fetchone()[0] == "t2"


def test_moving_a_folder_updates_everything_below(conn):
    full(conn, item("x", folder=True), item("y", folder=True), item("f", parent="y"))
    result = incremental(conn, change(item("y", parent="x", folder=True)))
    assert (row(conn, "f")["full_path"], row(conn, "f")["depth"]) == ("/x/y/f", 3)
    assert not result.needs_full_sync


def test_trashed_folder_takes_its_contents(conn):
    full(conn, item("top", folder=True), item("sub", parent="top", folder=True), item("f", parent="sub"), item("z"))
    result = incremental(conn, change(item("top", folder=True, trashed=True)))
    assert [r["id"] for r in conn.execute("SELECT id FROM files")] == ["z"]
    assert (result.removed, result.needs_full_sync) == (3, True)


def test_folder_sharing_change_asks_for_full_sync_until_done(conn):
    full(conn, item("top", folder=True), item("f", parent="top"))
    shared = item("top", folder=True, permissions=(OWNER, ANYONE))
    assert incremental(conn, change(shared)).needs_full_sync
    assert incremental(conn).needs_full_sync
    assert not full(conn, shared).needs_full_sync


def test_only_older_new_folders_ask_for_full_sync(conn):
    full(conn, item("a"))
    assert not incremental(conn, change(item("n", folder=True, createdTime="2999-01-01T00:00:00.000Z"))).needs_full_sync
    assert incremental(conn, change(item("restored", folder=True))).needs_full_sync


def test_incremental_needs_a_full_sync_and_a_valid_position(conn):
    with pytest.raises(sync.SyncError, match="full sync first"):
        incremental(conn)
    full(conn, item("a"))
    with pytest.raises(sync.SyncError, match="full sync"):
        sync.incremental_sync(conn, FakeDrive(changes=DriveError("old", 410)), config.Settings())
    assert row(conn, "a")


# Risk scores

@pytest.mark.parametrize("permissions,expected,names", [
    ((OWNER,), 0, []),
    ((OWNER, ANYONE), 20, ["anyone_reader"]),
    ((OWNER, {**ANYONE, "role": "writer"}), 50, ["anyone_writer"]),
    ((OWNER, {**ANYONE, "role": "writer", "allowFileDiscovery": True}), 85, ["anyone_writer", "anyone_discoverable"]),
    ((OWNER, user("x@other.example", "writer")), 20, ["untrusted_external_writer"]),
    ((OWNER, user("x@other.example")), 0, []),
    ((OWNER, {**user("x@other.example", "writer"), "deleted": True}), 0, []),
])
def test_risk_rules(conn, permissions, expected, names):
    full(conn, item("a", "plain", permissions=permissions))
    assert (row(conn, "a")["risk_score"], reasons(conn, "a")) == (expected, names)


def test_risk_is_capped_and_trust_is_respected(conn):
    everything = (OWNER, {**ANYONE, "role": "writer", "allowFileDiscovery": True}, user("x@other.example", "writer"))
    full(conn, item("a", "Tax return", permissions=everything))
    assert row(conn, "a")["risk_score"] == 100
    conn.execute("INSERT INTO trusted_identities (match_type, value, label, created_at)"
                 " VALUES ('domain', 'other.example', 'work', ?)", (NOW,))
    sync.rescore(conn, config.Settings())
    assert "untrusted_external_writer" not in reasons(conn, "a")


@pytest.mark.parametrize("name,matches", [
    ("Tax 2024.pdf", True), ("2024_invoices.csv", True), ("TaxReturn.pdf", True), ("taxes", True), ("SIN card", True),
    ("Monday agenda", False), ("using keyboard", False), ("syntax notes", False),
    ("2019-12 Will Drafts", True), ("last_will.pdf", True), ("My Will", True), ("Wills and estates", True), ("LifeInsurance.pdf", True),
    ("Power-of-Attorney", True), ("POA signed", True), ("Driver's license", True), ("Old policies", True), ("Beneficiaries", True), ("Health records", True),
    ("Will and Sam at the lake", False), ("Will's birthday", False), ("Things we will do", False), ("Good will", False), ("Release notes", False),
    ("Indeed", False), ("Healthy recipes", False), ("Reclaimed wood", False), ("sinécure", False),
])
def test_sensitive_words_match_whole_words(conn, name, matches):
    full(conn, item("shared", name, permissions=(OWNER, user("x@other.example"))), item("private", name))
    assert ("sensitive_name" in reasons(conn, "shared")) is matches
    assert "sensitive_name" not in reasons(conn, "private")


# Files, database and Keychain

def test_everything_on_disk_is_private(home, conn):
    config.ensure_home()
    config.write_private_json(config.meta_path("test"), {"slug": "test"})
    full(conn, item("a"))
    names = {path.name for path in home.rglob("*") if path.is_file()}
    assert {"drive.db", "drive.db-wal", "drive.db-shm", "meta.json"} <= names
    assert config.permission_problems() == []
    config.db_path("test").chmod(0o644)
    assert len(config.permission_problems()) == 1


@pytest.mark.parametrize("slug", ["../x", "a/b", "", "UPPER", ".hidden", "a\n"])
def test_unsafe_profile_names_are_refused(slug):
    with pytest.raises(config.ConfigError):
        config.profile_dir(slug)


def test_unsafe_locations_are_refused(tmp_path, monkeypatch):
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    for bad in (tmp_path / "repo" / "state", tmp_path / "Mobile Documents" / "state"):
        monkeypatch.setenv("DRIVE_AUDITOR_HOME", str(bad))
        with pytest.raises(config.ConfigError):
            config.home()


def test_readonly_connection_cannot_write(conn):
    import sqlite3
    reader = db.connect_readonly(config.db_path("test"))
    with pytest.raises(sqlite3.OperationalError):
        reader.execute("DELETE FROM files")
    reader.close()


def test_secrets_are_refused_without_the_keychain(monkeypatch):
    monkeypatch.setattr(secret_store.macOS, "Keyring", SimpleNamespace(viable=False))
    with pytest.raises(secret_store.SecretStoreError):
        secret_store.set_token("a", {})


# Sign-in

class FakeCredentials:
    def __init__(self, scope=auth.READ_SCOPE, token="t", valid=True, error=None):
        self.scope = scope
        self.token, self.valid, self.error, self.refresh_token = token, valid, error, "r"

    def refresh(self, request):
        if self.error:
            raise self.error
        self.token, self.valid = "renewed", True

    def to_json(self):
        return json.dumps({"token": self.token, "scopes": [self.scope]})


@pytest.fixture
def browser(monkeypatch, keychain):
    current = SimpleNamespace(email=ME)
    monkeypatch.setattr(auth, "_run_browser_flow", FakeCredentials)
    monkeypatch.setattr(auth, "DriveClient", lambda credentials: FakeDrive(email=current.email))
    return current


def test_sign_in_keeps_secrets_out_of_files(home, browser, keychain):
    auth.sign_in("personal", "Personal")
    assert auth.get_profile("personal")["email"] == ME
    assert ("drive-auditor", "token/personal") in keychain
    assert all(b'"token"' not in path.read_bytes() for path in home.rglob("*") if path.is_file())


def test_sign_in_never_mixes_accounts(browser, keychain):
    auth.sign_in("personal")
    before = dict(keychain)
    with pytest.raises(auth.AuthError, match="already saved"):
        auth.sign_in("second")
    browser.email = "other@example.com"
    with pytest.raises(auth.AuthError, match="another account"):
        auth.sign_in("personal")
    assert keychain == before
    assert [meta["slug"] for meta in auth.list_profiles()] == ["personal"]


def test_renewed_token_is_saved_and_expiry_is_reported(browser, keychain, monkeypatch):
    auth.sign_in("personal")
    credentials = FakeCredentials(valid=False)
    monkeypatch.setattr(auth.Credentials, "from_authorized_user_info", lambda info: credentials)
    auth.load_credentials("personal")
    assert json.loads(keychain[("drive-auditor", "token/personal")])["token"] == "renewed"
    credentials.valid, credentials.error = False, RefreshError("expired")
    with pytest.raises(ReauthRequired):
        auth.load_credentials("personal")


def test_only_desktop_clients_are_imported(tmp_path, keychain):
    path = tmp_path / "client.json"
    path.write_text(json.dumps({"web": {"client_id": "x", "client_secret": "y"}}))
    with pytest.raises(auth.AuthError):
        auth.import_client(path)
    path.write_text(json.dumps({"installed": {"client_id": "x", "client_secret": "y"}}))
    auth.import_client(path)
    assert secret_store.get_client()["installed"]["client_id"] == "x"


def test_sign_in_asks_for_metadata_only_on_loopback(keychain, monkeypatch):
    assert auth.READ_SCOPE == "https://www.googleapis.com/auth/drive.metadata.readonly"
    secret_store.set_client({"installed": {"client_id": "x", "client_secret": "y"}})
    seen = {}
    flow = SimpleNamespace(run_local_server=lambda **options: seen.update(options))
    monkeypatch.setattr(auth.InstalledAppFlow, "from_client_config", lambda client, scopes: flow)
    auth._run_browser_flow(auth.READ_SCOPE)
    assert (seen["host"], seen["port"]) == ("127.0.0.1", 0)


# Drive wrapper

def http_error(status, reason="other"):
    body = json.dumps({"error": {"errors": [{"reason": reason}]}}).encode()
    return HttpError(httplib2.Response({"status": status}), body)


class Request:
    method, uri = "GET", "https://drive.example/files"

    def __init__(self, *results):
        self.results, self.calls = list(results), 0

    def execute(self):
        self.calls += 1
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


@pytest.fixture
def wrapper(monkeypatch):
    monkeypatch.setattr(drive_client.time, "sleep", lambda seconds: None)
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda seconds: None)
    return DriveClient(None, 1000, service=object())


def test_rate_limits_and_server_errors_are_retried(wrapper):
    request = Request(http_error(429), http_error(403, "userRateLimitExceeded"), http_error(503), OSError(), {"ok": 1})
    assert wrapper._execute(request) == {"ok": 1}


def test_real_refusals_are_not_retried(wrapper):
    request = Request(http_error(403, "insufficientFilePermissions"))
    with pytest.raises(DriveError) as caught:
        wrapper._execute(request)
    assert (caught.value.status, request.calls) == (403, 1)


def test_expired_sign_in_is_reported(wrapper):
    with pytest.raises(ReauthRequired):
        wrapper._execute(Request(RefreshError("expired")))


def test_incomplete_listing_is_an_error():
    request = Request({"files": [], "incompleteSearch": True})
    service = SimpleNamespace(files=lambda: SimpleNamespace(list=lambda **options: request))
    with pytest.raises(DriveError, match="incomplete"):
        list(DriveClient(None, 1000, service=service).iter_files())


def test_listing_follows_every_page():
    pages = {None: {"files": [1], "nextPageToken": "n"}, "n": {"files": [2]}}
    service = SimpleNamespace(files=lambda: SimpleNamespace(
        list=lambda **options: Request(pages[options["pageToken"]])))
    assert list(DriveClient(None, 1000, service=service).iter_files()) == [1, 2]


# Command line

def test_command_line_from_sign_in_to_summary(browser, keychain, monkeypatch, capsys):
    monkeypatch.setattr(auth.Credentials, "from_authorized_user_info", lambda info: FakeCredentials())
    drive = FakeDrive([item("a", "Tax", permissions=(OWNER, ANYONE)), item("b")])
    monkeypatch.setattr(tasks, "DriveClient", lambda credentials, rate: drive)
    assert cli.main(["auth", "add", "personal"]) == 0
    assert cli.main(["summary", "personal"]) == 1
    assert cli.main(["sync", "full", "personal"]) == 0
    assert cli.main(["sync", "incremental", "personal"]) == 0
    capsys.readouterr()
    assert cli.main(["summary", "personal", "--top", "5"]) == 0
    output = capsys.readouterr().out
    assert "45  /Tax" in output
    assert cli.main(["auth", "status"]) == 0


def test_command_line_reports_errors_plainly(keychain, capsys):
    assert cli.main(["sync", "full", "nobody"]) == 1
    assert "no profile named 'nobody'" in capsys.readouterr().err


# What changed between syncs

def found(conn):
    return {(r["kind"], r["file_id"]): r["inside"] for r in conn.execute("SELECT * FROM notices")}


def theirs(file_id, **extra):
    return item(file_id, ownedByMe=False, owners=[{"emailAddress": "lee@other.example"}], **extra)


@pytest.mark.parametrize("how", ["full", "incremental"])
def test_notices_say_what_you_lost_and_what_became_public(conn, how):
    start = [theirs("shared", folder=True), theirs("in", parent="shared"), theirs("kept"), item("mine"), item("private"),
             item("read", permissions=(OWNER, ANYONE)), item("trip", folder=True), item("pic", parent="trip")]
    assert full(conn, *start).notices == 0 and found(conn) == {}
    public = item("private", permissions=(OWNER, ANYONE))
    edit = item("read", permissions=(OWNER, {**ANYONE, "role": "writer"}))
    trip = item("trip", folder=True, permissions=(OWNER, ANYONE))
    pic = item("pic", parent="trip", permissions=(OWNER, ANYONE))
    if how == "full":
        result = full(conn, theirs("kept"), public, edit, trip, pic)
    else:
        result = incremental(conn, change(file_id="shared", removed=True), change(file_id="in", removed=True),
                             change(file_id="mine", removed=True), *map(change, (public, edit, trip, pic)))
    expected = {("lost", "shared"): 1, ("public", "private"): 0, ("public_edit", "read"): 0, ("public", "trip"): 0}
    assert found(conn) == expected and result.notices == 4
    assert incremental(conn).notices == 0 and found(conn) == expected


def test_a_notice_when_a_file_moves_into_a_public_folder_but_not_for_new_files_there(conn):
    folder = item("open", folder=True, permissions=(OWNER, ANYONE))
    full(conn, folder, item("a"))
    incremental(conn, change(item("a", parent="open", permissions=(OWNER, ANYONE))),
                change(item("new", parent="open", permissions=(OWNER, ANYONE))))
    assert found(conn) == {("public", "a"): 0}


def test_a_notice_when_an_original_changes_after_you_copied_it(conn):
    full(conn, theirs("a", modifiedTime="2024-01-01T00:00:00.000Z"), theirs("left"))
    conn.execute("INSERT INTO copies (original_id, copy_id, name, owner_email, copied_at) VALUES"
                 " ('a', 'a2', 'a', 'lee@other.example', '2024-02-01T00:00:00+00:00')")
    conn.execute("INSERT INTO copies (original_id, copy_id, name, owner_email, copied_at, left_at) VALUES"
                 " ('left', 'l2', 'left', 'lee@other.example', '2024-02-01T00:00:00+00:00', '2024-02-02T00:00:00+00:00')")
    incremental(conn, change(theirs("a", modifiedTime="2024-01-15T00:00:00.000Z")))
    assert found(conn) == {}
    # You left the second one yourself, so its absence is no surprise.
    incremental(conn, change(theirs("a", modifiedTime="2024-03-01T00:00:00.000Z")), change(file_id="left", removed=True))
    assert found(conn) == {("original", "a"): 0}
