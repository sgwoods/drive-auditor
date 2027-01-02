"""The other tests replace Google Drive with stand-ins. These keep the stand-ins honest. All data is made up."""

import ast
import inspect
import json
from pathlib import Path

import httplib2
import pytest
from googleapiclient.discovery import build

from app import sync
from app.config import Settings
from app.drive_client import DriveChanger, DriveClient
from app.dropbox_client import DropboxClient
from fake_drive import SharingDrive
from test_sync import ME, OWNER, FakeDrive, conn, full, home, item  # noqa: F401

APP = Path(sync.__file__).parent
CHANGERS = {"remediation.py", "copies.py", "moves.py", "folder_names.py", "dates.py", "date_repair.py"}  # Run only by a confirmed job, which signs in with DriveChanger.
READERS = {"sync.py", "auth.py", "tasks.py", "own.py", "notices.py"}
DROPBOX = {"dropbox_check.py"}  # Reads Dropbox, with a client that can do nothing else.
NAMES = {"client", "_client"}


def calls(path):
    """Every call to a method of something named like a Drive client: its name, how many plain arguments, and the named ones."""
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            target = node.func.value
            name = target.id if isinstance(target, ast.Name) else target.attr if isinstance(target, ast.Attribute) else None
            direct = isinstance(target, ast.Call) and isinstance(target.func, ast.Name) and target.func.id in ("DriveClient", "DriveChanger")
            if name in NAMES or direct:
                yield node.func.attr, len(node.args), [word.arg for word in node.keywords]


def test_the_real_client_has_everything_the_code_calls():
    seen = set()
    for path in APP.rglob("*.py"):
        if path.name in ("drive_client.py", "cli.py"):
            continue
        for method, plain, named in calls(path):
            if path.name == "auth.py" and method == "get":
                continue  # The downloaded client file, which is a dictionary.
            assert path.name in CHANGERS | READERS | DROPBOX, f"{path.name} talks to Drive. Say here which client it gets."
            real = DropboxClient if path.name in DROPBOX else DriveChanger if path.name in CHANGERS else DriveClient
            assert hasattr(real, method), f"{path.name} calls {method}, which {real.__name__} doesn't have"
            inspect.signature(getattr(real, method)).bind(None, *[None] * plain, **dict.fromkeys(named))
            seen.add(method)
    assert {"file_details", "iter_files", "current_access", "copy_file", "account_email"} <= seen  # The search itself works.
    assert hasattr(DriveClient, "move_details")  # After a sync, moves.py finds out how an interrupted move ended with the client that only reads.


@pytest.mark.parametrize(("fake", "real"), [(FakeDrive, DriveClient), (SharingDrive, DriveChanger)])
def test_the_stand_ins_take_the_same_arguments(fake, real):
    for name, method in inspect.getmembers(real, inspect.isfunction):
        if not name.startswith("_") and hasattr(fake, name):
            assert list(inspect.signature(getattr(fake, name)).parameters) == list(inspect.signature(method).parameters), name


class Google:
    """Answers like Google's servers, so the real client and Google's own library both run."""

    def __init__(self, files):
        self.files, self.asked, self.sent = files, [], []

    def request(self, uri, method="GET", body=None, headers=None, **_):
        self.asked.append((method, uri))
        path = uri.partition("?")[0]
        if method == "POST":
            self.sent.append(json.loads(body))
            return httplib2.Response({"status": 200}), json.dumps({"id": "p-me", "type": "user", "role": "writer", "emailAddress": ME}).encode()
        if path.endswith("/about"):
            return httplib2.Response({"status": 200}), json.dumps({"user": {"emailAddress": ME, "permissionId": "p-me"}}).encode()
        found = self.files.get(path.rpartition("/")[2])
        return httplib2.Response({"status": 200 if found else 404}), json.dumps(found or {"error": {"code": 404, "errors": []}}).encode()

    def close(self):
        pass


def test_refreshing_one_file_with_the_real_client(conn):  # noqa: F811
    full(conn, item("draft", "Draft"), item("gone", "Gone"))
    google = Google({"draft": item("draft", "Renamed", permissions=(OWNER,))})
    client = DriveClient(None, 1000, service=build("drive", "v3", http=google, cache_discovery=False))
    sync.refresh_one(conn, client, Settings(), "draft")
    assert conn.execute("SELECT name, full_path FROM files WHERE id = 'draft'").fetchone()[:] == ("Renamed", "/Renamed")
    assert {method for method, _ in google.asked} == {"GET"}
    with pytest.raises(sync.FileGone):
        sync.refresh_one(conn, client, Settings(), "gone")


def test_only_the_signed_in_account_can_be_added():
    google = Google({})
    client = DriveChanger(None, 1000, 1000, service=build("drive", "v3", http=google, cache_discovery=False))
    assert client.add_me("draft")[0]["id"] == "p-me"
    assert google.sent == [{"type": "user", "role": "writer", "emailAddress": ME}]  # The address Google gives for this sign-in.
    method, uri = google.asked[-1]
    assert method == "POST" and "/files/draft/permissions?" in uri and "sendNotificationEmail=false" in uri
    adds = [name for name, method in inspect.getmembers(DriveChanger, inspect.isfunction) if "permissions().create" in inspect.getsource(method)]
    assert adds == ["add_back", "add_me"] and list(inspect.signature(DriveChanger.add_me).parameters) == ["self", "file_id"]


def test_people_only_get_back_what_they_had_and_quietly():
    google = Google({})
    client = DriveChanger(None, 1000, 1000, service=build("drive", "v3", http=google, cache_discovery=False))
    kim = {"id": "p-kim", "type": "user", "role": "commenter", "emailAddress": "kim@friend.example"}
    client.add_back("draft", kim, "reader")
    assert google.sent == [{"type": "user", "role": "reader", "emailAddress": "kim@friend.example"}] and "sendNotificationEmail=false" in google.asked[-1][1]
    for entry, role in ((kim, "writer"), ({**kim, "type": "anyone"}, "reader"), (kim, "owner")):
        with pytest.raises(ValueError):
            client.add_back("draft", entry, role)
    assert len(google.sent) == 1


def test_no_change_can_make_google_email_anyone():
    google = Google({})
    service = build("drive", "v3", http=google, cache_discovery=False)
    client, body = DriveChanger(None, 1000, 1000, service=service), {"type": "user", "role": "reader", "emailAddress": "kim@friend.example"}
    loud = [service.permissions().create(fileId="draft", body=body), service.permissions().create(fileId="draft", body=body, sendNotificationEmail=True),
            service.permissions().create(fileId="draft", body=body, sendNotificationEmail=False, emailMessage="Hello"),
            service.permissions().update(fileId="draft", permissionId="p", body={"role": "owner"}, transferOwnership=True)]
    for request in loud:
        with pytest.raises(RuntimeError):
            client._change(request)
    assert google.asked == []
    # Every request has to go through that check, so nothing may run one by itself.
    source = "".join(path.read_text() for path in APP.rglob("*.py"))
    assert source.count("request.execute()") == 1 and source.count(".execute(num_retries") == 0 and source.count("permissions().create(") == 2


def test_the_contents_of_a_folder_are_read_page_by_page():
    pages = iter([{"files": [{"id": "a"}], "nextPageToken": "more"}, {"files": [{"id": "b"}]}])

    class Paged(Google):
        def request(self, uri, method="GET", body=None, headers=None, **_):
            self.asked.append((method, uri))
            return httplib2.Response({"status": 200}), json.dumps(next(pages)).encode()
    google = Paged({})
    client = DriveChanger(None, 1000, 1000, service=build("drive", "v3", http=google, cache_discovery=False))
    assert [entry["id"] for entry in client.inside("folder")] == ["a", "b"]
    assert "pageToken=more" in google.asked[1][1] and "%27folder%27+in+parents" in google.asked[0][1]
