import contextlib
import json
import logging
import os
import sys
from pathlib import Path
from typing import cast

lazy import keyring
lazy from keyring.errors import KeyringError, PasswordDeleteError

from amdl.config import KEYRING_NAME

logger = logging.getLogger(__name__)

_UNUSABLE_BACKEND_PREFIXES = (
    "keyring.backends.fail",
    "keyring.backends.null",
    "keyrings.alt",
)
_PRIVATE_FILE_MODE = 0o600


def _has_system_keyring() -> bool:
    try:
        backend = keyring.get_keyring()
    except KeyringError:
        return False
    backend_module = type(backend).__module__
    return not backend_module.startswith(_UNUSABLE_BACKEND_PREFIXES)


def _fallback_store_path() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "amdl" / "store.json"


def _read_fallback_store() -> dict[str, str]:
    path = _fallback_store_path()
    if not path.exists():
        return {}
    try:
        raw: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    raw_dict = cast("dict[object, object]", raw)
    return {k: v for k, v in raw_dict.items() if isinstance(k, str) and isinstance(v, str)}


def _write_fallback_store(data: dict[str, str]) -> None:
    path = _fallback_store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    if os.name == "posix":
        with contextlib.suppress(OSError):
            path.chmod(_PRIVATE_FILE_MODE)


def get_value(key: str) -> str | None:
    if _has_system_keyring():
        try:
            value = keyring.get_password(KEYRING_NAME, key)
        except KeyringError:
            logger.debug("System keyring unavailable; falling back to local store")
        else:
            if value is not None:
                return value
    return _read_fallback_store().get(key)


def set_value(key: str, value: str) -> None:
    if _has_system_keyring():
        try:
            keyring.set_password(KEYRING_NAME, key, value)
        except KeyringError:
            logger.debug("System keyring unavailable; saving to local store")
        else:
            return
    data = _read_fallback_store()
    data[key] = value
    _write_fallback_store(data)


def delete_value(key: str) -> None:
    if _has_system_keyring():
        with contextlib.suppress(PasswordDeleteError, KeyringError):
            keyring.delete_password(KEYRING_NAME, key)
    data = _read_fallback_store()
    if key in data:
        del data[key]
        _write_fallback_store(data)
