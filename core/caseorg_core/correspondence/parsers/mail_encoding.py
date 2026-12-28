"""Decode transport bytes for display and storage without changing the original payload."""

import base64
import quopri
import re

_UNSTORABLE = re.compile("[\x00\ud800-\udfff]")


def readable(text: str) -> str:
    """HeaderParser returns raw UTF-8 octets as surrogate escapes. Undo that before storing text."""
    if not _UNSTORABLE.search(text):
        return text
    try:
        text = text.encode("utf-8", "surrogateescape").decode("utf-8", "replace")
    except UnicodeError:
        pass
    return _UNSTORABLE.sub("\ufffd", text)


def display_bytes(payload: bytes, charset: str) -> tuple[str, bool]:
    """Flag invalid encodings and nulls for review even when a readable fallback is available."""
    try:
        text = payload.decode(charset or "utf-8")
    except (LookupError, ValueError):
        return readable(payload.decode("utf-8", "replace")), True
    clean = readable(text)
    return clean, clean != text


def attached_message(data: bytes, transfer: str) -> bytes:
    """Transfer decoding restores the original message octets and keeps their header folding and newlines."""
    if transfer in {"", "7bit", "8bit", "binary"}:
        return data
    if transfer == "base64":
        return base64.b64decode(re.sub(rb"[ \t\r\n]+", b"", data), validate=True)
    if transfer == "quoted-printable":
        if re.search(rb"=(?![a-fA-F0-9]{2}|\r?\n)", data):
            raise ValueError("Invalid quoted-printable data")
        return quopri.decodestring(data)
    raise ValueError("Unknown transfer encoding")
