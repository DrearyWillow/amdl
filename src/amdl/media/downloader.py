import base64
import contextlib
import os
import platform
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from amdl.apple_music.client import AppleMusicClient

_LINUX_X86_64_ARCHES = frozenset({"x86_64", "amd64"})


def _is_bundled_decryptor_compatible() -> bool:
    return sys.platform == "linux" and platform.machine().lower() in _LINUX_X86_64_ARCHES


def _ensure_executable(path: Path) -> None:
    if os.access(path, os.X_OK):
        return
    with contextlib.suppress(OSError):
        mode = path.stat().st_mode
        path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _resolve_decryptor() -> Path:
    bundled = Path(__file__).parent / "mp4decrypt"
    if _is_bundled_decryptor_compatible() and bundled.exists():
        _ensure_executable(bundled)
        return bundled

    if system_binary := shutil.which("mp4decrypt"):
        return Path(system_binary)

    if _is_bundled_decryptor_compatible():
        msg = f"mp4decrypt missing at {bundled} and not found on PATH"
    else:
        msg = (
            "mp4decrypt not found on PATH. The bundled binary only supports Linux x86_64; "
            "install Bento4 (e.g. 'brew install bento4' on macOS) so 'mp4decrypt' is on your PATH."
        )
    raise FileNotFoundError(msg)


class MediaDownloader:
    def __init__(self, client: AppleMusicClient) -> None:
        self.client: AppleMusicClient = client
        self.decryptor: Path = _resolve_decryptor()

    def download_encrypted(self, media_url: str, output_path: Path) -> Path:
        media = self.client.fetch_content(media_url)
        encrypted_path = output_path.with_suffix(output_path.suffix + ".encrypted")
        with encrypted_path.open("wb") as file:
            _ = file.write(media)
        return encrypted_path

    def decrypt(self, encrypted_path: Path, output_path: Path, kid: str, key: str) -> None:
        kid_hex = base64.b64decode(kid).hex()
        key_hex = base64.b64decode(key).hex()
        cmd: list[str | Path] = [self.decryptor, "--key", f"{kid_hex}:{key_hex}", encrypted_path, output_path]
        result = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if result.returncode != 0:
            msg = f"mp4decrypt failed: {result.stderr}"
            raise RuntimeError(msg)

    def download_and_decrypt(self, media_url: str, output_path: Path, kid: str, key: str) -> None:
        encrypted_path = self.download_encrypted(media_url, output_path)
        self.decrypt(encrypted_path, output_path, kid, key)
        encrypted_path.unlink(missing_ok=True)

    def download_direct(self, media_url: str, output_path: Path) -> None:
        media = self.client.fetch_content(media_url)
        with output_path.open("wb") as file:
            _ = file.write(media)

    def download(self, media_url: str, output_path: Path, kid: str | None, key: str | None) -> None:
        if kid is None:
            self.download_direct(media_url, output_path)
            return
        if key is None:
            raise ValueError("DRM key required when KID is provided")
        self.download_and_decrypt(media_url, output_path, kid, key)
