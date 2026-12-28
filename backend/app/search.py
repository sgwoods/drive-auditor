"""Turn a search like `tax with:sam@example.com is:public` into SQL conditions."""

from __future__ import annotations

import re
import unicodedata

from .sync import FOLDER

# The leading + keeps SQLite on the file_id index. Without it, each file scans every public link.
ANYONE = ("EXISTS (SELECT 1 FROM permissions p WHERE p.file_id = f.id AND p.deleted = 0"
          " AND +p.type = 'anyone'{extra})")
EXTERNAL_PERMISSION = (
    "p.deleted = 0 AND p.type != 'anyone' AND p.role != 'owner' AND NOT EXISTS ("
    "SELECT 1 FROM trusted_identities t WHERE (t.match_type = 'email' AND t.value = p.email_address)"
    " OR (t.match_type = 'domain' AND t.value = p.domain))")
EXTERNAL = f"EXISTS (SELECT 1 FROM permissions p WHERE p.file_id = f.id AND {EXTERNAL_PERMISSION})"
WRITERS = " AND p.role IN ('writer', 'fileOrganizer', 'organizer')"

# People and groups named on a file, its owner included.
PEOPLE = ("(SELECT COUNT(DISTINCT p.email_address) FROM permissions p WHERE p.file_id = f.id AND p.deleted = 0"
          " AND +p.type IN ('user', 'group'){extra})")
PEOPLE_AT = PEOPLE.format(extra=" AND +p.domain = ?")

STATES = {
    "public": ANYONE.format(extra=""),
    "public-edit": ANYONE.format(extra=WRITERS),
    "findable": ANYONE.format(extra=" AND p.allow_file_discovery = 1"),
    "external": EXTERNAL,
    "shared": "f.shared = 1",
    "private": "f.shared = 0 AND f.permissions_known = 1",
    "mine": "f.owned_by_me = 1",
    "not-mine": "f.owned_by_me = 0",
    "locked": "f.can_share = 0",
    "unknown": "f.permissions_known = 0",
}
GOOGLE = "application/vnd.google-apps."
TYPES = {
    "folder": (FOLDER,),
    "document": (GOOGLE + "document", "application/msword",
                 "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "spreadsheet": (GOOGLE + "spreadsheet", "application/vnd.ms-excel", "text/csv",
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "presentation": (GOOGLE + "presentation", "application/vnd.ms-powerpoint",
                     "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
    "pdf": ("application/pdf",),
    "form": (GOOGLE + "form",),
    "map": (GOOGLE + "map",),
    "image": ("image/%",),
    "video": ("video/%",),
    "audio": ("audio/%",),
}
ALIASES = {"doc": "document", "docs": "document", "sheet": "spreadsheet", "sheets": "spreadsheet",
           "slides": "presentation", "photo": "image"}
TOKEN = re.compile(r'(-?)(?:(owner|with|to|several|type|is|in):)?(?:"([^"]*)"|(\S+))', re.IGNORECASE)


class SearchError(ValueError):
    """The search uses a filter this version doesn't have."""


def fold(value: str | None) -> str:
    """Compare text without caring about case or how accents are stored."""
    return unicodedata.normalize("NFKC", value or "").casefold()


def parse(text: str) -> tuple[list[str], list[object]]:
    """Return conditions on `files f`, to be joined with AND, and their values."""
    conditions: list[str] = []
    values: list[object] = []
    for match in TOKEN.finditer(text):
        minus, key, quoted, bare = match.groups()
        term = quoted if quoted is not None else bare
        if not term:
            continue
        condition, found = _condition((key or "").lower(), term)
        conditions.append(f"NOT ({condition})" if minus else f"({condition})")
        values.extend(found)
    return conditions, values


def several_domain(text: str) -> str | None:
    """The domain in the first `several:` filter, which the results are then counted by."""
    for minus, key, quoted, bare in TOKEN.findall(text):
        if key.lower() == "several" and not minus:
            return _domain(quoted or bare)
    return None


def _domain(term: str) -> str:
    domain = term.strip().lower().removeprefix("@")
    if "@" in domain:
        raise SearchError(f"'several:' needs a domain, such as several:{domain.rpartition('@')[2] or 'example.com'}.")
    return domain


def _condition(key: str, term: str) -> tuple[str, list[object]]:
    text = fold(term)
    if key == "":
        return "instr(fold(f.name), ?) > 0", [text]
    if key == "in":
        return "instr(fold(f.full_path), ?) > 0", [text]
    if key == "owner":
        if text == "me":
            return "f.owned_by_me = 1", []
        return "instr(fold(f.owner_email), ?) > 0 OR instr(fold(f.owner_display_name), ?) > 0", [text, text]
    if key in ("with", "to"):
        return ("EXISTS (SELECT 1 FROM permissions p WHERE p.file_id = f.id AND p.deleted = 0 AND p.role != 'owner'"
                " AND (instr(fold(p.email_address), ?) > 0 OR instr(fold(p.display_name), ?) > 0"
                " OR (p.type = 'domain' AND instr(fold(p.domain), ?) > 0)))"), [text, text, text]
    if key == "several":
        return f"{PEOPLE_AT} >= 2", [_domain(term)]
    if key == "type":
        kinds = TYPES.get(ALIASES.get(text, text))
        if kinds is None:
            raise SearchError(f"'type:{term}' isn't a known type. Try: {', '.join(TYPES)}.")
        return " OR ".join(["f.mime_type LIKE ?"] * len(kinds)), list(kinds)
    if text not in STATES:
        raise SearchError(f"'is:{term}' isn't a known filter. Try: {', '.join(STATES)}.")
    return STATES[text], []
