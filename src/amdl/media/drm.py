import base64
from binascii import Error as Base64Error
from pathlib import Path
from typing import TYPE_CHECKING

from construct import ConstructError  # type: ignore[import-untyped]  # pyright: ignore[reportMissingTypeStubs]
from google.protobuf.message import DecodeError  # type: ignore[import-untyped]
from pywidevine import PSSH, Cdm, Device
from pywidevine.exceptions import PyWidevineException
from pywidevine.license_protocol_pb2 import WidevinePsshData

from amdl.errors import TrackUnavailableError, UserError

if TYPE_CHECKING:
    from amdl.apple_music.client import AppleMusicClient


class WidevineDRM:
    def __init__(self, client: AppleMusicClient) -> None:
        device_path: Path = Path(__file__).parent / "device.wvd"
        try:
            self.device: Device = Device.load(device_path)
            self.cdm: Cdm = Cdm.from_device(self.device)
        except (OSError, ConstructError, DecodeError, ValueError) as exc:
            raise UserError("Could not load amdl's Widevine device file. Reinstall amdl and try again.") from exc

        self.client: AppleMusicClient = client
        self.service_certificate: bytes = self.client.get_service_certificate()

    @staticmethod
    def generate_pssh(kid_b64: str) -> PSSH:
        """Generate PSSH (Protection Scheme Specific Header) from Key ID"""
        kid = base64.standard_b64decode(kid_b64)
        wv_data = WidevinePsshData(key_ids=[kid], algorithm="AESCTR", protection_scheme=0x63656E63)
        return PSSH.new(system_id=PSSH.SystemId.Widevine, init_data=wv_data, version=0)

    def get_license_challenge(self, session_id: bytes, kid_b64: str) -> str:
        """Generate license challenge for key request"""
        pssh = self.generate_pssh(kid_b64)
        challenge_bytes = self.cdm.get_license_challenge(session_id, pssh)
        return base64.b64encode(challenge_bytes).decode()

    def parse_license_and_get_key(self, session_id: bytes, license_data: bytes) -> str:
        self.cdm.parse_license(session_id, license_data)
        keys = self.cdm.get_keys(session_id)
        content_key = next((k.key for k in keys if k.type == "CONTENT"), None)
        if content_key is None:
            raise TrackUnavailableError("The playback license did not contain an audio key. Try again.")
        return base64.b64encode(bytes(content_key)).decode("utf-8")

    def get_content_key(self, kid_b64: str, track_id: str) -> str:
        session_id = self.cdm.open()
        try:
            _ = self.cdm.set_service_certificate(session_id, self.service_certificate)
            challenge = self.get_license_challenge(session_id, kid_b64)
            license_data = self.client.get_license(challenge, kid_b64, track_id)
            return self.parse_license_and_get_key(session_id, license_data)
        except (Base64Error, DecodeError, PyWidevineException) as exc:
            raise TrackUnavailableError("Could not read the Apple Music playback license. Try the song again.") from exc
        finally:
            self.cdm.close(session_id)
