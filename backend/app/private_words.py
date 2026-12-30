"""The words that suggest something is private: money, health, legal and identity papers.

They are matched as whole words against names and folders. A word also finds its plural. Spaces in a phrase match spaces, dashes, dots and
underscores. "Will" alone is left out, because it is also a first name and an everyday word.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from collections import Counter
from typing import Any

DEFAULT = [
    # Money
    "tax", "bank", "statement", "invoice", "payroll", "salary", "payslip", "pay stub", "finance", "financial", "investment", "brokerage",
    "pension", "retirement", "rrsp", "tfsa", "401k", "loan", "mortgage", "net worth", "credit card", "credit report", "insurance", "policy", "claim",
    # Wills and estates
    "trust", "estate", "last will", "living will", "my will", "our will", "draft will", "final will", "signed will", "updated will", "wills",
    "will draft", "will of", "testament", "probate", "executor", "beneficiary", "inheritance", "power of attorney", "poa",
    # Property
    "deed", "lease", "closing", "appraisal",
    # Legal
    "legal", "nda", "board", "lawsuit", "affidavit", "court order", "divorce", "custody", "accident",
    # Health
    "medical", "health", "hospital", "diagnosis", "prescription", "surgery", "therapy", "patient", "blood test", "lab result", "vaccination",
    # Identity
    "passport", "ssn", "sin", "social security", "social insurance", "drivers license", "drivers licence", "driver license", "driver licence",
    "birth certificate", "marriage certificate", "death certificate", "citizenship", "immigration", "visa", "password",
]
PLAIN = re.compile(r"[^\W_]+(?:[ -][^\W_]+)*")
GAP = r"[ _.\-]+"


def tidy(word: str) -> str:
    """How a word is kept: lower case, without apostrophes or extra spaces."""
    word = re.sub(r"['’]s$", "", word.strip().lower())
    return " ".join(re.sub(r"['’]", "", word).split())


def _expression(word: str) -> str:
    if not PLAIN.fullmatch(word):
        return f"(?:{word})"  # A pattern from the settings file.
    parts = [re.escape(part) for part in re.split(r"[ -]", tidy(word))]
    # "drivers licence" also finds "driver's licence". The last word is left alone, so "wills" doesn't find "Will's".
    parts[:-1] = [f"{part[:-1]}['’]?s" if part.endswith("s") else part for part in parts[:-1]]
    if len(parts[-1]) > 3 and re.search(r"[^aeiou]y$", parts[-1]):
        parts[-1] = f"{parts[-1][:-1]}(?:y|ies)"
    return GAP.join(parts)


def _compile(words: list[str]) -> re.Pattern[str] | None:
    if not words:
        return None
    # Longest first, so a phrase is recognised before a shorter word inside it.
    joined = "|".join(_expression(word) for word in sorted(words, key=len, reverse=True))
    return re.compile(rf"(?<![^\W\d_])(?:{joined})(?:e?s)?(?![^\W\d_])", re.IGNORECASE)


def chosen(settings: Any) -> list[str]:
    gone = set(settings.private_words_removed)
    return list(dict.fromkeys([word for word in settings.sensitive_words if word not in gone] + settings.private_words_added))


def pattern(settings: Any) -> re.Pattern[str] | None:
    return _compile(chosen(settings))


def signature(settings: Any) -> str:
    """Changes whenever the words, or how they are matched, change."""
    found = pattern(settings)
    return hashlib.sha256((found.pattern if found else "").encode()).hexdigest()[:16]


def text(path: str | None, name: str) -> str:
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", f"{path or ''}\n{name}")


def counts(conn: sqlite3.Connection, settings: Any) -> dict[str, int]:
    """How many shared items each word finds."""
    found, result = pattern(settings), Counter()
    if found is None:
        return {}
    single = [(word, _compile([word])) for word in sorted(chosen(settings), key=len, reverse=True)]
    known: dict[str, str | None] = {}
    for row in conn.execute("SELECT full_path, name FROM files WHERE shared = 1 AND instr(risk_reasons, '\"sensitive_name\"') > 0"):
        words = set()
        for match in found.finditer(text(row[0], row[1])):
            hit = match.group().lower()
            if hit not in known:
                known[hit] = next((word for word, one in single if one.fullmatch(hit)), None)
            words.add(known[hit])
        result.update(words - {None})
    return dict(result)
