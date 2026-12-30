"""Paths, file permissions and settings for ~/.drive-auditor/."""

from __future__ import annotations

import json
import os
import re
import stat
from dataclasses import dataclass, field
from pathlib import Path

from . import private_words

DIR_MODE = 0o700
FILE_MODE = 0o600
SLUG_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")


class ConfigError(Exception):
    """A setting or location is unsafe or invalid."""


@dataclass(frozen=True)
class Settings:
    sensitive_words: list[str] = field(default_factory=lambda: list(private_words.DEFAULT))
    private_words_added: list[str] = field(default_factory=list)  # Changed on the page.
    private_words_removed: list[str] = field(default_factory=list)
    read_requests_per_second: float = 10.0
    write_requests_per_second: float = 5.0
    gemini_model: str = "gemini-2.5-flash"
    backup_folder: str = ""
    daily_sync: bool = True


def home() -> Path:
    override = os.environ.get("DRIVE_AUDITOR_HOME")
    path = Path(override).expanduser() if override else Path.home() / ".drive-auditor"
    path = path.resolve()
    _refuse_unsafe_location(path)
    return path


def _refuse_unsafe_location(path: Path) -> None:
    synced = {"Mobile Documents", "CloudStorage"}
    if synced & set(path.parts) or any("Dropbox" in part for part in path.parts):
        raise ConfigError(f"{path} is in a cloud-synced folder. Choose a local folder.")
    for folder in (path, *path.parents):
        if (folder / ".git").exists():
            raise ConfigError(f"{path} is inside the git repository {folder}. Choose another folder.")


def ensure_dir(path: Path) -> Path:
    path.mkdir(mode=DIR_MODE, parents=True, exist_ok=True)
    path.chmod(DIR_MODE)
    return path


def ensure_home() -> Path:
    root = ensure_dir(home())
    ensure_dir(root / "profiles")
    return root


def validate_slug(slug: str) -> str:
    if not SLUG_RE.fullmatch(slug):
        raise ConfigError("Profile names use lowercase letters, digits, '-' and '_' (40 characters at most).")
    return slug


def profile_dir(slug: str) -> Path:
    return home() / "profiles" / validate_slug(slug)


def db_path(slug: str) -> Path:
    return profile_dir(slug) / "drive.db"


def meta_path(slug: str) -> Path:
    return profile_dir(slug) / "meta.json"


def write_private_json(path: Path, data: object) -> None:
    """Replace a file atomically, never leaving it readable by others."""
    temp = path.with_name(path.name + ".tmp")
    temp.unlink(missing_ok=True)
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, FILE_MODE)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    os.replace(temp, path)


def load_settings() -> Settings:
    path = home() / "config.json"
    if not path.exists():
        return Settings()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        settings = Settings(**raw)
        for word in settings.sensitive_words:
            re.compile(word)
        private_words.pattern(settings)
    except (ValueError, TypeError, re.error) as exc:
        raise ConfigError(f"{path} is not valid: {exc}") from exc
    if settings.read_requests_per_second <= 0 or settings.write_requests_per_second <= 0:
        raise ConfigError(f"{path}: request rates must be above zero.")
    return settings


def save_setting(name: str, value: object) -> None:
    save_settings({name: value})


def save_settings(changes: dict[str, object]) -> None:
    load_settings()  # Never build on a file that is already broken.
    path = ensure_home() / "config.json"
    raw = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    write_private_json(path, {**raw, **changes})


def permission_problems() -> list[str]:
    """List files and folders under the home folder that others could open."""
    root = home()
    if not root.exists():
        return []
    problems = []
    for path in (root, *sorted(root.rglob("*"))):
        if path.is_symlink():
            problems.append(f"{path} is a symbolic link")
            continue
        info = path.stat()
        mode = stat.S_IMODE(info.st_mode)
        expected = DIR_MODE if path.is_dir() else FILE_MODE
        if mode != expected:
            problems.append(f"{path} has mode {mode:04o}, expected {expected:04o}")
        if info.st_uid != os.getuid():
            problems.append(f"{path} belongs to another user")
    return problems
