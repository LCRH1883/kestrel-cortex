"""Bounded offline decoding of archived text and still-image responses."""

import base64
import codecs
from email.message import Message
from io import BytesIO
import re
import struct
import zlib

from PIL import Image


MAX_MARKUP = 1_000_000
MAX_IMAGE = 2 * 1024 * 1024
MAX_PIXELS = 8_000_000
FORMATS = {"PNG": "image/png", "JPEG": "image/jpeg", "GIF": "image/gif", "WEBP": "image/webp"}
CHARSET = re.compile(br"""<meta\s+[^>]{0,400}?charset\s*=\s*["']?\s*([A-Za-z0-9_.:-]{1,48})""", re.I)


def media_type(record):
    return record.content_type.partition(";")[0].strip().lower()


def decode_text(record, limit=MAX_MARKUP):
    """Prefer a byte-order mark, then the HTTP charset, then a declaration in archived HTML."""
    raw = record.body[:limit]
    header = Message()
    header["content-type"] = record.content_type
    encoding = header.get_content_charset()
    if raw.startswith(codecs.BOM_UTF8):
        encoding = "utf-8-sig"
    elif raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        encoding = "utf-16"
    elif not encoding and media_type(record) in {"text/html", "application/xhtml+xml"}:
        match = CHARSET.search(raw[:1024])
        if match:
            encoding = match.group(1).decode("ascii")
    if encoding:
        try:
            return raw.decode(encoding, errors="replace")
        except (LookupError, ValueError, UnicodeError, TypeError):
            pass
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("windows-1252", errors="replace")


def image_data(raw, mime, pixel_budget):
    """Validate a still image and account for pixels even if its compressed bitmap is damaged."""
    if not raw or len(raw) > MAX_IMAGE or mime not in FORMATS.values():
        return None, 0
    pixels = 0
    try:
        with Image.open(BytesIO(raw), formats=list(FORMATS)) as im:
            size = im.width * im.height
            if FORMATS[im.format] != mime or size > min(MAX_PIXELS, pixel_budget) or getattr(im, "is_animated", False):
                return None, 0
            pixels = size
            im.verify()
        with Image.open(BytesIO(raw), formats=list(FORMATS)) as im:
            im.load()
    except (OSError, ValueError, SyntaxError, struct.error, zlib.error, Image.DecompressionBombError):
        return None, pixels
    return f"data:{mime};base64," + base64.b64encode(raw).decode("ascii"), pixels
