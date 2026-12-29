"""Secrets in the macOS Keychain. There is deliberately no file fallback."""

from __future__ import annotations

import json
from typing import Any

from keyring.backends import macOS
from keyring.errors import KeyringError

SERVICE = "drive-auditor"
OAUTH_CLIENT = "oauth-client"
BACKUP_CODE = "backup-code"


class SecretStoreError(Exception):
    """The Keychain is missing, locked or refused access."""


def _token_name(slug: str) -> str:
    return f"token/{slug}"


def _keychain() -> Any:
    # Named directly, so no other keyring plugin or setting can redirect secrets elsewhere.
    if not macOS.Keyring.viable:
        raise SecretStoreError("The macOS Keychain is not available, and secrets are never saved anywhere else.")
    return macOS.Keyring()


def _read(name: str) -> dict[str, Any] | None:
    keychain = _keychain()
    try:
        value = keychain.get_password(SERVICE, name)
    except KeyringError as exc:
        raise SecretStoreError("The Keychain refused access. Unlock it and allow the request.") from exc
    return json.loads(value) if value else None


def _write(name: str, value: dict[str, Any]) -> None:
    keychain = _keychain()
    try:
        keychain.set_password(SERVICE, name, json.dumps(value))
    except KeyringError as exc:
        raise SecretStoreError("The Keychain refused to save. Unlock it and allow the request.") from exc


def get_client() -> dict[str, Any] | None:
    return _read(OAUTH_CLIENT)


def set_client(value: dict[str, Any]) -> None:
    _write(OAUTH_CLIENT, value)


def get_token(slug: str) -> dict[str, Any] | None:
    return _read(_token_name(slug))


def set_token(slug: str, value: dict[str, Any]) -> None:
    _write(_token_name(slug), value)


def get_backup_code() -> str | None:
    return (_read(BACKUP_CODE) or {}).get("code")


def set_backup_code(code: str) -> None:
    _write(BACKUP_CODE, {"code": code})
