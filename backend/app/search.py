"""Turn a search like `tax with:sam@example.com is:public` into SQL conditions."""

from __future__ import annotations

import json
import re
import unicodedata

from .sync import FOLDER

# The leading + keeps SQLite on the file_id index. Without it, each file scans every public link.
ANYONE = ("EXISTS (SELECT 1 FROM permissions p WHERE p.file_id = f.id AND p.deleted = 0"
          " AND +p.type = 'anyone'{extra})")
# What you decided about a person counts before what you decided about their whole domain.
TRUST_LEVEL = (
    "COALESCE((SELECT t.level FROM trusted_identities t WHERE t.match_type = 'email' AND t.value = p.email_address),"
    " (SELECT t.level FROM trusted_identities t WHERE t.match_type = 'domain' AND t.value = p.domain), 'unknown')")
UNTRUSTED_PERMISSION = f"p.deleted = 0 AND p.type != 'anyone' AND p.role != 'owner' AND {TRUST_LEVEL} = 'untrusted'"
UNTRUSTED_OWNER = (
    "f.owned_by_me = 0 AND COALESCE((SELECT t.level FROM trusted_identities t WHERE t.match_type = 'email' AND t.value = f.owner_email),"
    " (SELECT t.level FROM trusted_identities t WHERE t.match_type = 'domain' AND t.value = substr(f.owner_email, instr(f.owner_email, '@') + 1))) = 'untrusted'")
EXTERNAL_PERMISSION = (
    f"p.deleted = 0 AND p.type != 'anyone' AND p.role != 'owner' AND {TRUST_LEVEL} NOT IN ('trusted', 'mostly')")
_MEMBERS = ("SELECT m.value FROM group_members m JOIN people_groups g ON g.id = m.group_id"
            " WHERE g.name = ? AND m.match_type = ")
IN_GROUP = f"(+p.email_address IN ({_MEMBERS}'email') OR +p.domain IN ({_MEMBERS}'domain'))"
OWNER_IN_GROUP = (f"(f.owner_email IN ({_MEMBERS}'email')"
                  f" OR substr(f.owner_email, instr(f.owner_email, '@') + 1) IN ({_MEMBERS}'domain'))")
# Several addresses can belong to one person, who is then known by one of them.
PERSON = ("COALESCE((SELECT l.main FROM linked_addresses l WHERE l.email = p.email_address), p.email_address)")
LINKED = "SELECT b.email FROM linked_addresses a JOIN linked_addresses b ON b.main = a.main WHERE "
LINKED_LIKE = (LINKED + "instr(a.email, ?) > 0 OR instr(fold(a.name), ?) > 0"
               " UNION SELECT email FROM person_names WHERE instr(fold(name), ?) > 0")
SAME_PERSON = f"SELECT ? UNION {LINKED}a.email = ?"
EXTERNAL = f"EXISTS (SELECT 1 FROM permissions p WHERE p.file_id = f.id AND {EXTERNAL_PERMISSION})"
WRITERS = " AND p.role IN ('writer', 'fileOrganizer', 'organizer')"

# People and groups named on a file, its owner included. Closed accounts stay listed on a file but can't open it.
PEOPLE = ("(SELECT COUNT(DISTINCT " + PERSON + ") FROM permissions p WHERE p.file_id = f.id"
          " AND +p.type IN ('user', 'group'){extra})")
OPEN_TO = PEOPLE.format(extra=" AND p.deleted = 0")
PEOPLE_AT = PEOPLE.format(extra=" AND +p.domain = ?")

# What the owner marked as public on purpose, with everything inside marked folders.
KEPT = ("WITH RECURSIVE kept(id) AS (SELECT file_id FROM kept_public UNION"
        " SELECT c.file_id FROM kept JOIN file_parents c ON c.parent_id = kept.id) SELECT id FROM kept")

# What the owner marked as probably finished with, with everything inside marked folders.
FINISHED = KEPT.replace("kept_public", "finished")

STATES = {
    "public": ANYONE.format(extra=""),
    "public-edit": ANYONE.format(extra=WRITERS),
    "findable": ANYONE.format(extra=" AND p.allow_file_discovery = 1"),
    "old-account": ("(f.owned_by_me = 0 AND f.owner_email IN (SELECT email FROM old_accounts)) OR EXISTS (SELECT 1 FROM permissions p"
                    " WHERE p.file_id = f.id AND p.role != 'owner' AND p.deleted = 0 AND +p.email_address IN (SELECT email FROM old_accounts))"),
    "on-purpose": f"f.id IN ({KEPT})",
    "finished": f"f.id IN ({FINISHED})",
    "external": EXTERNAL,
    "untrusted": f"({UNTRUSTED_OWNER}) OR EXISTS (SELECT 1 FROM permissions p WHERE p.file_id = f.id AND {UNTRUSTED_PERMISSION})",
    "shared": "f.shared = 1",
    "private": "f.shared = 0 AND f.permissions_known = 1",
    "mine": "f.owned_by_me = 1",
    "not-mine": "f.owned_by_me = 0",
    "locked": "f.can_share = 0",
    "unknown": "f.permissions_known = 0",
    "closed": "EXISTS (SELECT 1 FROM permissions p WHERE p.file_id = f.id AND p.deleted = 1)",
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
OTHER = "NOT (" + " OR ".join(f"f.mime_type LIKE '{kind}'" for kinds in TYPES.values() for kind in kinds) + ")"
KIND = "CASE " + " ".join(
    f"WHEN {' OR '.join(f"f.mime_type LIKE '{kind}'" for kind in kinds)} THEN '{name}'"
    for name, kinds in TYPES.items()) + " ELSE 'other' END"
ALIASES = {"doc": "document", "docs": "document", "sheet": "spreadsheet", "sheets": "spreadsheet",
           "slides": "presentation", "photo": "image"}
# Any spelling of a name also finds the person's linked addresses. Part of an address, such as a domain, finds only what was typed.
OWNER_PART = "instr(fold(f.owner_email), ?) > 0"
OWNER_LIKE = ("instr(fold(f.owner_email), ?) > 0 OR instr(fold(f.owner_display_name), ?) > 0"
              f" OR f.owner_email IN ({LINKED_LIKE})")
ADDRESS = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
KEYS = "word|owner|with|to|several|group|type|is|in"
TOKEN = re.compile(rf'(-?)(?:({KEYS}):\s*)?(?:"([^"]*)"|(\S+))', re.IGNORECASE)
# A whole filter in quotation marks, as people copy it from a sentence: "with:sam@example.com".
QUOTED_FILTER = re.compile(rf"""(?<!\S)(["'])(-?(?:{KEYS}):[^"']+)\1(?!\S)""", re.IGNORECASE)
PASTED = str.maketrans({"\u201c": '"', "\u201d": '"', "\u00a0": " ",
                        "\u200b": None, "\ufeff": None})


class SearchError(ValueError):
    """The search uses a filter this version doesn't have."""


def fold(value: str | None) -> str:
    """Compare text without caring about case or how accents are stored."""
    return unicodedata.normalize("NFKC", value or "").casefold()


def involves(entry: str) -> tuple[str, list[object]]:
    """Files a person is on or owns. A whole address means that person only, with their other addresses."""
    entry = entry.strip().lower()
    if not ADDRESS.fullmatch(entry):
        return _condition("with", entry)
    return (f"(f.owned_by_me = 0 AND f.owner_email IN ({SAME_PERSON})) OR EXISTS (SELECT 1 FROM permissions p"
            f" WHERE p.file_id = f.id AND p.role != 'owner' AND +p.email_address IN ({SAME_PERSON}))"), [entry] * 4


def has_word(name: str | None, word: str) -> bool:
    """Whether a name has a word on its own, so `orca` is in "Orca_2012" and "OrcaNotes" but not in "Orcadian"."""
    spaced = re.sub(r"(?<=[^\W\d_A-Z])(?=[A-Z])", " ", name or "")
    letter = r"[^\W\d_]"
    return any(re.search(rf"(?<!{letter}){re.escape(word)}(?!{letter})", fold(text)) for text in (name, spaced))


def tokens(text: str) -> list[tuple[str, str, str]]:
    """Split a search into (minus, filter name, term)."""
    text = QUOTED_FILTER.sub(_unquote, text.translate(PASTED))
    return [(minus, key.lower(), quoted or bare) for minus, key, quoted, bare in TOKEN.findall(text) if quoted or bare]


def _unquote(match: re.Match[str]) -> str:
    key, _, term = match[2].partition(":")
    return f'{key}:"{term.strip()}"'


def person(text: str) -> str:
    """The name or address to look for on the People page, where `with:` is implied."""
    return " ".join(term for _, _, term in tokens(text))


def parse(text: str) -> tuple[list[str], list[object]]:
    """Return conditions on `files f`, to be joined with AND, and their values."""
    conditions: list[str] = []
    values: list[object] = []
    for minus, key, term in tokens(text):
        condition, found = _condition(key, term)
        conditions.append(f"NOT ({condition})" if minus else f"({condition})")
        values.extend(found)
    return conditions, values


def several_domain(text: str) -> str | None:
    """The domain in the first `several:` filter, which the results are then counted by."""
    for minus, key, term in tokens(text):
        if key == "several" and not minus:
            return _domain(term)
    return None


def _domain(term: str) -> str:
    domain = term.strip().lower().removeprefix("@")
    if "@" in domain:
        raise SearchError(f"'several:' needs a domain, such as several:{domain.rpartition('@')[2] or 'example.com'}.")
    return domain


def _exact(text: str) -> tuple[str, str] | None:
    """For a whole address, or part of one such as a domain: how to match the owner, and how to match someone on the file."""
    if ADDRESS.fullmatch(text):
        return "fold(f.owner_email) = ?", "fold(p.email_address) = ?"
    if re.search(r"[@.]", text) and not re.search(r"\s", text):
        return OWNER_PART, "instr(fold(p.email_address), ?) > 0"
    return None


def owned_or_open(emails: list[str]) -> tuple[str, list[object]]:
    """Files that exactly these addresses own or can open."""
    listed = json.dumps([email.strip().lower() for email in emails])
    return ("(f.owned_by_me = 0 AND f.owner_email IN (SELECT value FROM json_each(?))) OR EXISTS (SELECT 1 FROM permissions p"
            " WHERE p.file_id = f.id AND p.role != 'owner' AND +p.email_address IN (SELECT value FROM json_each(?)))"), [listed] * 2


def _condition(key: str, term: str) -> tuple[str, list[object]]:
    text = fold(term)
    if key == "":
        return "instr(fold(f.name), ?) > 0", [text]
    if key == "word":
        return "instr(fold(f.name), ?) > 0 AND has_word(f.name, ?)", [text, text]
    if key == "in":
        return "instr(fold(f.full_path), ?) > 0", [text]
    if key == "owner":
        if text == "me":
            return "f.owned_by_me = 1", []
        exact = _exact(text)
        return (exact[0], [text]) if exact else (OWNER_LIKE, [text] * 5)
    if key in ("with", "to"):
        if exact := _exact(text):
            return (f"(f.owned_by_me = 0 AND {exact[0]}) OR EXISTS (SELECT 1 FROM permissions p WHERE p.file_id = f.id AND p.role != 'owner'"
                    f" AND ({exact[1]} OR instr(fold(p.display_name), ?) > 0 OR (p.type = 'domain' AND instr(fold(p.domain), ?) > 0)))"), [text] * 4
        # Anyone on the file, including a closed account or another owner. Your own files don't all match your name.
        return (f"(f.owned_by_me = 0 AND ({OWNER_LIKE}))"
                " OR EXISTS (SELECT 1 FROM permissions p WHERE p.file_id = f.id AND p.role != 'owner'"
                " AND (instr(fold(p.email_address), ?) > 0 OR instr(fold(p.display_name), ?) > 0"
                f" OR +p.email_address IN ({LINKED_LIKE})"
                " OR (p.type = 'domain' AND instr(fold(p.domain), ?) > 0)))"), [text] * 11
    if key == "group":
        return (f"(f.owned_by_me = 0 AND {OWNER_IN_GROUP}) OR EXISTS (SELECT 1 FROM permissions p"
                f" WHERE p.file_id = f.id AND p.role != 'owner' AND {IN_GROUP})"), [term.strip()] * 4
    if key == "several":
        return f"{PEOPLE_AT} >= 2", [_domain(term)]
    if key == "type":
        if text == "other":
            return OTHER, []
        kinds = TYPES.get(ALIASES.get(text, text))
        if kinds is None:
            raise SearchError(f"'type:{term}' isn't a known type. Try: {', '.join(TYPES)}, other.")
        return " OR ".join(["f.mime_type LIKE ?"] * len(kinds)), list(kinds)
    if text not in STATES:
        raise SearchError(f"'is:{term}' isn't a known filter. Try: {', '.join(STATES)}.")
    return STATES[text], []
