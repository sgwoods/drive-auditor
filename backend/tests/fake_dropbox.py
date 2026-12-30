"""A stand-in for Dropbox, answering the same requests with made-up data."""

import json

ME = {"account_id": "dbid:me", "email": "Me@example.com", "name": {"display_name": "Me"}, "team": None}
READ = "account_info.read files.metadata.read sharing.read"


class Answer:
    def __init__(self, body, status=200, headers=None):
        self.status_code, self._body, self.headers = status, body, headers or {}

    def json(self):
        return self._body


def error(summary, status=409):
    return Answer({"error_summary": summary}, status)


def entry(kind, number, path, **more):
    return {".tag": kind, "id": f"id:{number}", "name": path.rpartition("/")[2], "path_display": path, "path_lower": path.lower(), **more}


def link(number, name, *, path=None, folder=False, audience="public", edit=False, password=False, **more):
    return {".tag": "folder" if folder else "file", "url": f"https://dropbox.example/{number}{'e' if edit else ''}", "id": f"id:{number}", "name": name,
            **({"path_lower": path.lower()} if path else {}),
            "link_permissions": {"effective_audience": {".tag": audience}, "link_access_level": {".tag": "editor" if edit else "viewer"}, "require_password": password}, **more}


def member(address, access="editor", account=None, **more):
    return {"access_type": {".tag": access}, "user": {"account_id": account or f"dbid:{address}", "email": address, "display_name": address.partition("@")[0].title()}, **more}


OWNER = member("me@example.com", "owner", "dbid:me")


class FakeDropbox:
    def __init__(self):
        self.asked, self.tokens, self.answers = [], [], []
        self.scope, self.account = READ, dict(ME)
        self.files = [
            entry("folder", 1, "/Club"), entry("file", 2, "/Club/Rota.txt", size=5, content_hash="ab" * 32), entry("file", 3, "/Club/Tax return.pdf", size=9),
            entry("folder", 4, "/Trips"), entry("file", 5, "/Trips/Map.pdf", size=7, has_explicit_shared_members=True), entry("folder", 6, "/Theirs"),
            entry("file", 7, "/Bank statement.pdf", size=3)]
        self.links = [link(3, "Tax return.pdf", path="/Club/Tax return.pdf"), link(4, "Trips", path="/Trips", folder=True, password=True),
                      link(2, "Rota.txt", path="/Club/Rota.txt", audience="no_one")]
        self.hidden_links = [link(1, "Club", path="/Club", folder=True, edit=True)]
        self.folders = [
            {"shared_folder_id": "91", "folder_id": "id:1", "name": "Club", "path_display": "/Club", "access_type": {".tag": "owner"}, "owner_display_names": ["Me"]},
            {"shared_folder_id": "92", "folder_id": "id:6", "name": "Theirs", "path_display": "/Theirs", "access_type": {".tag": "viewer"}, "owner_display_names": ["Lee"]},
            {"shared_folder_id": "93", "name": "Never opened", "access_type": {".tag": "editor"}, "owner_display_names": ["Kim"]}]
        self.members = {
            "91": {"users": [OWNER, member("sam@partner.example")], "groups": [{"access_type": {".tag": "viewer"}, "group": {"group_id": "g:1", "group_name": "Coaches"}}],
                   "invitees": [{"access_type": {".tag": "editor"}, "invitee": {".tag": "email", "email": "New@friend.example"}}]},
            "93": {"users": [member("kim@friend.example", "owner"), member("me@example.com", "editor", "dbid:me")], "groups": [], "invitees": []},
            "id:5": {"users": [OWNER, member("sam@partner.example", "viewer")], "groups": [], "invitees": []}}
        self.received = [{"id": "id:80", "name": "Quote.pdf", "access_type": {".tag": "viewer"}, "owner_display_names": ["Lee"]}]

    def send(self, url, headers, body):
        if self.answers:
            return self.answers.pop(0)
        if url.endswith("/oauth2/token"):
            self.tokens.append(dict(body))
            return Answer({"access_token": f"access-{len(self.tokens)}", "expires_in": 14400, "scope": self.scope, "refresh_token": "lasting"})
        route, body = url.removeprefix("https://api.dropboxapi.com/2/"), json.loads(body)
        self.asked.append((route, body))
        if route == "users/get_current_account":
            return Answer(self.account)
        if route == "sharing/list_shared_links":
            if "path" in body:
                return Answer({"links": [one for one in self.links + self.hidden_links if one["id"] == body["path"]], "has_more": False})
            at = int(body.get("cursor", 0))
            return Answer({"links": self.links[at:at + 2], "has_more": at + 2 < len(self.links), "cursor": str(at + 2)})
        if route.startswith("files/list_folder"):
            at = int(body.get("cursor", 0))
            return Answer({"entries": self.files[at:at + 4], "has_more": at + 4 < len(self.files), "cursor": str(at + 4)})
        if route.startswith("sharing/list_folders"):
            return Answer({"entries": self.folders[:2], "cursor": "x"} if "cursor" not in body else {"entries": self.folders[2:]})
        if route in ("sharing/list_folder_members", "sharing/list_file_members"):
            found = self.members.get(body.get("shared_folder_id") or body.get("file"))
            return Answer(found) if found else error("access_error/not_a_member/")
        if route == "sharing/list_received_files":
            return Answer({"entries": self.received})
        raise AssertionError(f"Not expected: {route}")
