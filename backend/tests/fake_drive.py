"""A stand-in for Google Drive that passes sharing down from folders, as the real one does. All data is made up."""

from app.drive_client import FOLDER, DriveError
from test_sync import ME, OWNER, FakeDrive, item

RANK = {"reader": 0, "commenter": 1, "writer": 2, "owner": 3}


class SharingDrive(FakeDrive):
    """`direct` holds what was granted on each item itself. Everything else comes from the folders above."""

    def __init__(self, email=ME):
        super().__init__(email=email)
        self.items, self.direct = {}, {}
        self.changed, self.errors, self.after = [], {}, None
        self.lag = {}  # How many more reads of an item still show its old access.
        self.stale = {}
        self.redated = set()  # What gets a new changed date when it moves or its sharing changes.
        self.modified_after = None  # The changed date after a description is written, if it moves.
        self.made, self.unsure = {}, 0  # Folders and copies this tool made, and how many copies end without an answer.

    def add(self, file_id, *grants, parent="root", owner=None, folder=False, **extra):
        self.items[file_id] = {"parent": parent, "folder": folder, "owner": owner, "extra": extra}
        self.direct[file_id] = {grant["id"]: dict(grant) for grant in grants}

    def access(self, file_id):
        found, place, direct = {}, file_id, True
        while place in self.items:
            for grant in self.direct[place].values():
                known = found.setdefault(grant["id"], {**grant, "permissionDetails": []})
                known["permissionDetails"].append({"role": grant["role"], "inherited": not direct})
                if RANK[grant["role"]] > RANK[known["role"]]:
                    known["role"] = grant["role"]
            place, direct = self.items[place]["parent"], False
            above = self.items.get(place, {}).get("owner")
            if above and above != self.items[file_id]["owner"]:  # A folder's owner can edit what others put in it.
                known = found.setdefault(f"p-{above}", {"id": f"p-{above}", "type": "user", "role": "writer", "emailAddress": above, "permissionDetails": []})
                known["role"] = "writer"
                known["permissionDetails"].append({"role": "writer", "inherited": True})
        owner = self.items[file_id]["owner"]
        first = OWNER if owner is None else {"id": f"p-{owner}", "type": "user", "role": "owner", "emailAddress": owner}
        found[first["id"]] = first
        return list(found.values())

    @property
    def files(self):
        listed = []
        for file_id, entry in self.items.items():
            permissions = [{k: v for k, v in grant.items() if k != "permissionDetails"} for grant in self.access(file_id)]
            owner = entry["owner"]
            mine = owner is None
            listed.append(item(file_id, parent=entry["parent"], folder=entry["folder"], permissions=permissions, **{
                **({} if mine else {"ownedByMe": False, "owners": [{"emailAddress": owner}]}), **entry["extra"]}))
        return listed

    @files.setter
    def files(self, value):
        pass

    def _fail(self, call):
        error = self.errors.get(call)
        if isinstance(error, list):
            error = error.pop(0) if error else None
        if error:
            raise error

    def current_access(self, file_id):
        self._fail(("read", file_id))
        if file_id in self.made:
            return True, True, [OWNER, *self.made[file_id].get("grants", [])]
        if file_id not in self.items:
            raise DriveError("gone", 404)
        if self.lag.get(file_id):
            self.lag[file_id] -= 1
            return self.items[file_id]["owner"] is None, self.can_share(file_id), self.stale[file_id]
        return self.items[file_id]["owner"] is None, self.can_share(file_id), self.access(file_id)

    def list_permissions(self, file_id, patient=True):
        return self.current_access(file_id)[2]

    def can_share(self, file_id):
        return self.items[file_id]["extra"].get("capabilities", {"canShare": True})["canShare"]

    def freeze(self, file_id, reads):
        self.lag[file_id], self.stale[file_id] = reads, self.access(file_id)

    def _change(self, name, file_id, permission_id):
        self._fail((name, file_id))
        if permission_id not in {grant["id"] for grant in self.access(file_id)}:
            raise DriveError("not found", 404)
        # Google doesn't document whether someone who can't manage sharing may still leave. A refusal is tested separately.
        if not self.can_share(file_id) and (name, permission_id) != ("delete", self.my_permission_id()):
            raise DriveError("refused", 403, {"insufficientFilePermissions"})
        if permission_id not in self.direct[file_id]:
            raise DriveError("inherited", 403, {"cannotModifyInheritedPermission"})

    def delete_permission(self, file_id, permission_id):
        self._change("delete", file_id, permission_id)
        del self.direct[file_id][permission_id]
        return self._shared(file_id, "delete", file_id, permission_id)

    def update_role(self, file_id, permission_id, role):
        self._change("update", file_id, permission_id)
        self.direct[file_id][permission_id]["role"] = role
        return self._shared(file_id, role, file_id, permission_id)

    def add_me(self, file_id):
        self._fail(("add_me", file_id))
        if not self.can_share(file_id):
            raise DriveError("refused", 403, {"insufficientFilePermissions"})
        added = {"id": self.my_permission_id(), "type": "user", "role": "writer", "emailAddress": self.email}
        self.direct[file_id][added["id"]] = added
        return added, self._shared(file_id, "add_me", file_id)

    def add_back(self, file_id, entry, role):
        self._fail(("add_back", file_id))
        assert set(entry) >= {"id", "type", "role", "emailAddress"} and RANK[role] <= RANK[entry["role"]]
        added = {"id": entry["id"], "type": entry["type"], "role": role, "emailAddress": entry["emailAddress"]}
        self.direct[file_id][added["id"]] = added
        return added, self._shared(file_id, "add_back", file_id, entry["id"], role)

    def _shared(self, file_id, *change):
        if file_id in self.redated:
            self.items[file_id]["modified"] = "2026-12-20T10:00:00.000Z"
        self._done(*change)
        return "2026-12-20T09:59:58+00:00", "2026-12-20T10:00:03+00:00"

    def _done(self, *change):
        self.changed.append(change)
        if self.after:
            self.after(*change)

    # Own copies

    def copy_details(self, file_id):
        self._fail(("details", file_id))
        if file_id not in self.items:
            raise DriveError("gone", 404)
        entry = self.items[file_id]
        return {"name": entry["extra"].get("name", file_id), "ownedByMe": entry["owner"] is None,
                "owners": [{"emailAddress": entry["owner"] or ME, "displayName": "Lee Example"}],
                "capabilities": {"canCopy": entry["extra"].get("canCopy", True)}}

    def file_details(self, file_id):
        self._fail(("show", file_id))
        if file_id not in self.made:
            found = next((entry for entry in self.files if entry["id"] == file_id), None)
            if found is None:
                raise DriveError("gone", 404)
            return found
        made = self.made[file_id]
        return item(file_id, name=made["name"], parent=made["parent"] or "root", folder=file_id.startswith("folder"))

    def find_noted(self, key, value):
        return next((made for made, entry in self.made.items() if entry["notes"] == {key: value}), None)

    def _make(self, kind, name, parent, notes):
        made = f"{kind}-{len(self.made)}"
        self.made[made] = {"name": name, "parent": parent, "notes": notes}
        return made

    def create_folder(self, name, parent, notes):
        return self._make("folder", name, parent, notes)

    def my_permission_id(self):
        return "p-me-too"

    def leave_details(self, file_id):
        self._fail(("details", file_id))
        if file_id in self.made:
            made = self.made[file_id]
            return {"ownedByMe": True, "trashed": made.get("trashed", False), "createdTime": "2026-12-20T10:00:00.000Z",
                    "appProperties": made["notes"], **made.get("extra", {})}
        if file_id not in self.items:
            raise DriveError("gone", 404)
        entry = self.items[file_id]
        shown = {} if entry["extra"].get("hidden") else {"permissions": self.access(file_id)}
        kind = {"mimeType": FOLDER} if entry["folder"] else {"mimeType": "text/plain"}
        return {**kind, "ownedByMe": entry["owner"] is None, "owners": [{"emailAddress": entry["owner"] or ME}], "modifiedTime": "2026-12-01T10:00:00.000Z", **entry["extra"], **shown}

    def inside(self, folder_id):
        self._fail(("inside", folder_id))
        return [{"id": file_id, "name": entry["extra"].get("name", file_id), **self.leave_details(file_id)}
                for file_id, entry in self.items.items() if entry["parent"] == folder_id]

    def copy_file(self, file_id, name, parent, notes):
        self._fail(("copy", file_id))
        made = self._make("copy", name, parent, notes)
        self._done("copy", file_id, made)
        if self.unsure:
            self.unsure -= 1
            raise DriveError("Drive could not be reached (TimeoutError).")
        return made

    # Moves

    def move_details(self, file_id):
        self._fail(("move_details", file_id))
        if file_id in self.made:
            return {"mimeType": FOLDER, "ownedByMe": True, "trashed": bool(self.made[file_id].get("trashed")), "parents": [self.made[file_id]["parent"] or "root"]}
        if file_id not in self.items:
            raise DriveError("gone", 404)
        entry, trashed, place = self.items[file_id], False, file_id
        while place in self.items and not trashed:  # Google says so for everything inside a trashed folder too.
            trashed, place = bool(self.items[place]["extra"].get("trashed")), self.items[place]["parent"]
        return {"mimeType": FOLDER if entry["folder"] else entry["extra"].get("mimeType", "text/plain"), "modifiedTime": entry.get("modified", "2018-07-01T10:00:00.000Z"), "ownedByMe": entry["owner"] is None, "trashed": trashed,
                "parents": [entry["parent"]] if entry["parent"] else [], "capabilities": {"canMoveItemWithinDrive": entry["extra"].get("canMove", True)}}

    def move_item(self, file_id, to, old):
        self._fail(("move", file_id))
        assert self.items[file_id]["parent"] == old and self.items[file_id]["owner"] is None
        self.items[file_id]["parent"] = to
        if file_id in self.redated:
            self.items[file_id]["modified"] = "2026-12-20T10:00:00.000Z"
        self._done("move", file_id, to)
        return "2026-12-20T09:59:58+00:00", "2026-12-20T10:00:03+00:00"

    def keep_date(self, file_id, modified):
        self._fail(("keep_date", file_id))
        self.items[file_id]["modified"] = modified
        return modified

    def last_revision(self, file_id):
        self._fail(("last_revision", file_id))
        return self.items[file_id].get("revision")

    def name_details(self, file_id):
        self._fail(("name_details", file_id))
        if file_id not in self.items:
            raise DriveError("gone", 404)
        entry = self.items[file_id]
        return {"name": entry["extra"].get("name", file_id), "ownedByMe": entry["owner"] is None, "trashed": False, "capabilities": {"canRename": entry["extra"].get("canRename", True)}}

    def rename(self, file_id, name):
        self._fail(("rename", file_id))
        self.items[file_id]["extra"]["name"] = name
        self._done("rename", file_id, name)

    def described(self, file_id):
        self._fail(("described", file_id))
        entry = self.items[file_id]
        return {"description": entry.get("description"), "modifiedTime": entry.get("modified", "2018-07-01T10:00:00.000Z"), "ownedByMe": entry["owner"] is None, "capabilities": {"canEdit": True}}

    def describe(self, file_id, text, modified):
        self._fail(("describe", file_id))
        self.items[file_id]["description"] = text
        self.items[file_id]["modified"] = self.modified_after or modified
        self._done("describe", file_id)
        return self.items[file_id]["modified"]

    def where(self, made):
        """The names of a copy and the folders it is in, from the top."""
        path = []
        while made:
            path.insert(0, self.made[made]["name"])
            made = self.made[made]["parent"]
        return path
