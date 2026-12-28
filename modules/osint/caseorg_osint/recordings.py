"""Audio and video originals: which files count, and how a cited moment is written."""

from pathlib import Path

# The declared type is fixed here and never taken from the file or its upload.
TYPES = {
    ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac", ".wav": "audio/wav", ".flac": "audio/flac",
    ".ogg": "audio/ogg", ".oga": "audio/ogg", ".opus": "audio/ogg", ".aif": "audio/aiff", ".aiff": "audio/aiff",
    ".caf": "audio/x-caf", ".amr": "audio/amr", ".wma": "audio/x-ms-wma",
    ".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm", ".ogv": "video/ogg",
    ".3gp": "video/3gpp", ".mkv": "video/x-matroska", ".avi": "video/x-msvideo", ".wmv": "video/x-ms-wmv",
}
MAX_MOMENT = 48 * 60 * 60 * 1000


def media_type(filename):
    return TYPES.get(Path(filename).suffix.lower())


def clock(milliseconds):
    """0:06.0, 12:30.5 or 1:02:03.0, as the player writes it."""
    seconds, tenths = divmod(round(milliseconds / 100), 10)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return (f"{hours}:{minutes:02d}" if hours else str(minutes)) + f":{seconds:02d}.{tenths}"
