import os
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest
from keyring.errors import KeyringError, PasswordDeleteError

from amdl import storage
from amdl.config import KEYRING_NAME

if TYPE_CHECKING:
    from pathlib import Path

EXPECTED_PRIVATE_MODE = 0o600


class _FakeSystemKeyring:
    __module__ = "keyring.backends.SecretService"


class _FakeFailKeyring:
    __module__ = "keyring.backends.fail"


class _FakeAltKeyring:
    __module__ = "keyrings.alt.file"


class TestStorage:
    @staticmethod
    def test_has_system_keyring_true() -> None:
        with patch("amdl.storage.keyring.get_keyring", return_value=_FakeSystemKeyring()):
            assert storage._has_system_keyring() is True  # pyright: ignore[reportPrivateUsage]

    @staticmethod
    @pytest.mark.parametrize("backend", [_FakeFailKeyring(), _FakeAltKeyring()])
    def test_has_system_keyring_rejects_unusable_backends(backend: object) -> None:
        with patch("amdl.storage.keyring.get_keyring", return_value=backend):
            assert storage._has_system_keyring() is False  # pyright: ignore[reportPrivateUsage]

    @staticmethod
    def test_has_system_keyring_handles_keyring_error() -> None:
        with patch("amdl.storage.keyring.get_keyring", side_effect=KeyringError("boom")):
            assert storage._has_system_keyring() is False  # pyright: ignore[reportPrivateUsage]

    @staticmethod
    def test_get_set_delete_with_system_keyring(tmp_path: Path) -> None:
        store_path = tmp_path / "store.json"
        with (
            patch("amdl.storage._has_system_keyring", return_value=True),
            patch("amdl.storage._fallback_store_path", return_value=store_path),
            patch("amdl.storage.keyring.get_password", return_value="secret") as get_pw,
            patch("amdl.storage.keyring.set_password") as set_pw,
            patch("amdl.storage.keyring.delete_password") as del_pw,
        ):
            assert storage.get_value("user_token") == "secret"
            storage.set_value("user_token", "secret")
            storage.delete_value("user_token")

        get_pw.assert_called_once_with(KEYRING_NAME, "user_token")
        set_pw.assert_called_once_with(KEYRING_NAME, "user_token", "secret")
        del_pw.assert_called_once_with(KEYRING_NAME, "user_token")
        assert not store_path.exists()

    @staticmethod
    def test_fallback_store_roundtrip(tmp_path: Path) -> None:
        store_path = tmp_path / "amdl" / "store.json"
        with (
            patch("amdl.storage._has_system_keyring", return_value=False),
            patch("amdl.storage._fallback_store_path", return_value=store_path),
        ):
            assert storage.get_value("user_token") is None

            storage.set_value("user_token", "tok123")
            assert storage.get_value("user_token") == "tok123"
            if os.name == "posix":
                assert (store_path.stat().st_mode & 0o777) == EXPECTED_PRIVATE_MODE

            storage.delete_value("user_token")
            assert storage.get_value("user_token") is None

    @staticmethod
    def test_falls_back_when_keyring_raises(tmp_path: Path) -> None:
        store_path = tmp_path / "store.json"
        with (
            patch("amdl.storage._has_system_keyring", return_value=True),
            patch("amdl.storage._fallback_store_path", return_value=store_path),
            patch("amdl.storage.keyring.set_password", side_effect=KeyringError("locked")),
            patch("amdl.storage.keyring.get_password", side_effect=KeyringError("locked")),
            patch("amdl.storage.keyring.delete_password", side_effect=PasswordDeleteError()),
        ):
            music_dir = str(tmp_path / "music")
            storage.set_value("directory", music_dir)
            assert storage.get_value("directory") == music_dir
            storage.delete_value("directory")
            assert storage.get_value("directory") is None

    @staticmethod
    def test_read_fallback_store_handles_corrupt_json(tmp_path: Path) -> None:
        store_path = tmp_path / "store.json"
        _ = store_path.write_text("{not valid json", encoding="utf-8")
        with (
            patch("amdl.storage._has_system_keyring", return_value=False),
            patch("amdl.storage._fallback_store_path", return_value=store_path),
        ):
            assert storage.get_value("user_token") is None

    @staticmethod
    def test_fallback_store_path_uses_xdg_config_home(tmp_path: Path) -> None:
        with (
            patch("amdl.storage.sys.platform", "linux"),
            patch.dict(os.environ, {"XDG_CONFIG_HOME": str(tmp_path)}, clear=False),
        ):
            assert storage._fallback_store_path() == tmp_path / "amdl" / "store.json"  # pyright: ignore[reportPrivateUsage]

    @staticmethod
    def test_fallback_store_path_uses_appdata_on_windows(tmp_path: Path) -> None:
        mock_env = MagicMock(return_value=str(tmp_path))
        with (
            patch("amdl.storage.sys.platform", "win32"),
            patch("amdl.storage.os.environ.get", mock_env),
        ):
            assert storage._fallback_store_path() == tmp_path / "amdl" / "store.json"  # pyright: ignore[reportPrivateUsage]
