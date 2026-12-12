lazy import m3u8

from amdl.domain import PlaybackSong
from amdl.errors import TrackUnavailableError


def extract_kid(playlist_url: str) -> str:
    playlist = m3u8.load(playlist_url, timeout=10)
    if not playlist.keys or not playlist.keys[0] or not isinstance(playlist.keys[0].uri, str):
        raise TrackUnavailableError("The Apple Music stream is missing its encryption information. Try again.")
    return playlist.keys[0].uri.replace("data:;base64,", "")


def extract_media_url(playlist_url: str) -> str:
    if not playlist_url.endswith(".aac.wa.m3u8"):
        return playlist_url
    playlist = m3u8.load(playlist_url, timeout=10)
    if not playlist.files:
        raise TrackUnavailableError("Apple Music's stream playlist contains no audio. Try again.")
    filename = playlist.files[1] if len(playlist.files) > 1 else playlist.files[0]
    parts = playlist_url.split("/")
    base_url = "/".join(parts[:-1])
    return f"{base_url}/{filename}"


def parse_hls_playlist(playlist_url: str) -> PlaybackSong:
    try:
        media_url = extract_media_url(playlist_url)
        kid = extract_kid(playlist_url)
    except OSError as exc:
        raise TrackUnavailableError(
            "Could not load the Apple Music stream playlist. Check your connection and try again."
        ) from exc
    except ValueError as exc:
        raise TrackUnavailableError("Apple Music returned an unreadable stream playlist. Try again.") from exc
    return PlaybackSong(url=media_url, kid=kid)
