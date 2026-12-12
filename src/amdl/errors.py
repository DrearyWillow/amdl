class UserError(Exception):
    """An error with a message suitable for the CLI."""


class TrackUnavailableError(UserError):
    """A playback failure that only affects one track."""
