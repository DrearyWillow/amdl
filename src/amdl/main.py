import logging

from rich.console import Console
from rich.theme import Theme
lazy from pydantic import ValidationError

from amdl.cli import Logout, parse_arguments
from amdl.errors import UserError
lazy from amdl.apple_music.auth import AppleMusicAuthenticator
lazy from amdl.apple_music.urls import parse_apple_music_url
lazy from amdl.downloader import Downloader

logger = logging.getLogger(__name__)


def main() -> None:
    console = Console(theme=Theme({"repr.str": "magenta"}))
    try:
        _run(console)
    except UserError as exc:
        logger.debug("Command failed", exc_info=True)
        msg = f"Error: {exc}"
        raise SystemExit(msg) from None
    except KeyboardInterrupt:
        Console(stderr=True).print("Cancelled.")
        raise SystemExit(130) from None
    except Exception:
        logger.debug("Unexpected command failure", exc_info=True)
        raise SystemExit("Error: amdl encountered an unexpected problem. Run again with --debug for details.") from None


def _run(console: Console) -> None:
    try:
        action = parse_arguments(console)
    except OSError as exc:
        raise UserError("Could not load or save the download directory. Check access to your amdl settings.") from exc

    if isinstance(action, Logout):
        AppleMusicAuthenticator().logout()
        return

    try:
        am_type, resource_id = parse_apple_music_url(action.url)
    except ValueError as exc:
        msg = f"{exc}. Copy a song, album, playlist, or artist link from Apple Music and try again."
        raise UserError(msg) from exc

    auth = AppleMusicAuthenticator()
    auth.login()

    try:
        with Downloader(auth, console=console) as d:
            d.download(am_type, resource_id, action.directory, action.url)
    except ValidationError as exc:
        raise UserError("Apple Music returned an unexpected response. Try again in a few minutes.") from exc
    except OSError as exc:
        detail = exc.strerror or str(exc)
        path = exc.filename or action.directory
        msg = f'Could not write to "{path}" ({detail}). Check the destination or use --directory.'
        raise UserError(msg) from exc


if __name__ == "__main__":  # pragma: no cover
    main()
