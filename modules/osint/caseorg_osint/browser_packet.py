"""Read the portable browser helper format without loading HTML or contacting its source."""

import base64
import binascii
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from io import BytesIO
import json
import struct
from urllib.parse import urlsplit
import zlib

from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import URLValidator
from PIL import Image
from rest_framework.exceptions import ValidationError

from .read_original import text_reading
from .upload_limits import MAX_UPLOAD


MAX_ARTIFACT = 8 * 1024 * 1024
SNAPSHOT_LIMIT = "Snapshot of the page DOM at capture time. External resources and interactive behavior are not archived."
NO_SCREENSHOT = "No viewport screenshot is included."


def invalid(message):
    return ValidationError({"file": message})


def unique_fields(pairs):
    fields = {}
    for name, value in pairs:
        if name in fields:
            raise invalid("The capture contains a duplicate field.")
        fields[name] = value
    return fields


def string(value, limit, *, blank=False):
    if not isinstance(value, str) or len(value) > limit or "\0" in value or (not blank and not value.strip()):
        raise invalid("The capture has a missing, invalid, or oversized text field.")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise invalid("The capture contains invalid Unicode text.") from exc
    return value


def png_bytes(encoded, *, verify):
    if encoded is None:
        return None
    if not isinstance(encoded, str) or len(encoded) > 4 * ((MAX_ARTIFACT + 2) // 3):
        raise invalid("The screenshot must be a PNG of up to 8 MiB.")
    try:
        data = base64.b64decode(encoded, validate=True)
        if len(data) > MAX_ARTIFACT:
            raise invalid("The screenshot exceeds 8 MiB.")
        if not verify:
            return data
        with Image.open(BytesIO(data), formats=["PNG"]) as picture:
            if picture.width * picture.height > 32_000_000 or picture.is_animated:
                raise invalid("The screenshot exceeds the single-image limit.")
            picture.verify()
        # verify() checks PNG chunks. Decode the bounded raster too, since a valid chunk may hold invalid pixels.
        with Image.open(BytesIO(data), formats=["PNG"]) as picture:
            picture.load()
    except (OSError, ValueError, SyntaxError, binascii.Error, struct.error, zlib.error, Image.DecompressionBombError) as exc:
        raise invalid("The screenshot is not a readable PNG.") from exc
    return data


@dataclass(frozen=True)
class BrowserPacket:
    title: str
    url: str
    captured_at: datetime
    html: str
    screenshot: bytes | None
    limitations: list[str]
    digest: str
    size: int

    def reading(self):
        return text_reading(self.html, ".html")

    def summary(self, reading):
        _, pages = reading
        return {
            "title": self.title, "url": self.url, "captured_at": self.captured_at.isoformat(),
            "limitations": self.limitations, "has_screenshot": self.screenshot is not None,
            "size": self.size, "sha256": self.digest, "excerpt": pages[0][:600] if pages else "",
            "html_sha256": sha256(self.html.encode("utf-8")).hexdigest(),
            "screenshot_sha256": sha256(self.screenshot).hexdigest() if self.screenshot else None,
        }


def read_packet(stream, *, verify_image=True):
    raw = stream.read(MAX_UPLOAD + 1)
    if len(raw) > MAX_UPLOAD:
        raise invalid("Choose a browser capture of up to 32 MiB.")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields)
    except (ValueError, RecursionError) as exc:
        raise invalid("Choose a UTF-8 .osintcapture file from the browser helper.") from exc
    if (not isinstance(data, dict) or data.get("format") != "kestrel-osint-browser-capture"
            or type(data.get("version")) is not int or data["version"] != 1):
        raise invalid("This browser capture format or version is unsupported.")
    required = {"format", "version", "title", "url", "captured_at", "html", "screenshot", "limitations"}
    if set(data) != required:
        raise invalid("The capture fields do not match the version 1 format.")
    title = string(data["title"], 2048, blank=True).strip()
    url = string(data["url"], 2048)
    try:
        URLValidator(schemes=["http", "https"])(url)
        if urlsplit(url).username is not None or any(ord(ch) < 32 for ch in url):
            raise ValueError
    except (DjangoValidationError, ValueError) as exc:
        raise invalid("The capture needs a valid HTTP or HTTPS source URL without credentials.") from exc
    try:
        captured_at = datetime.fromisoformat(string(data["captured_at"], 64))
        if captured_at.utcoffset() is None:
            raise ValueError
    except ValueError as exc:
        raise invalid("The capture time needs an ISO date, time and time zone.") from exc
    html = string(data["html"], MAX_ARTIFACT)
    if len(html.encode("utf-8")) > MAX_ARTIFACT:
        raise invalid("The HTML snapshot exceeds 8 MiB.")
    notes = data["limitations"]
    if not isinstance(notes, list) or len(notes) > 16:
        raise invalid("The capture limitations must be a short list of notes.")
    image = png_bytes(data["screenshot"], verify=verify_image)
    notes = [SNAPSHOT_LIMIT, *(string(note, 500).strip() for note in notes)]
    if image is None:
        notes.append(NO_SCREENSHOT)
    notes = list(dict.fromkeys(notes))
    if len("\n".join(notes)) > 4000:
        raise invalid("The combined capture limitations exceed 4,000 characters.")
    return BrowserPacket(title or urlsplit(url).hostname, url, captured_at, html, image, notes, sha256(raw).hexdigest(), len(raw))
