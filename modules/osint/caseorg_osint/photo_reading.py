"""Read what a camera stored inside an image, in a bounded helper process. The pixels are never decoded."""

from datetime import datetime
from io import BytesIO
import json
import math
import resource
import sys

FORMATS = ["JPEG", "PNG", "WEBP", "TIFF", "HEIF"]
MAKE, MODEL, SOFTWARE, CHANGED = 0x010F, 0x0110, 0x0131, 0x0132
EXIF, GPS = 0x8769, 0x8825
TAKEN, TAKEN_OFFSET, LENS = 0x9003, 0x9011, 0xA434


def _text(value):
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    return " ".join("".join(c if c.isprintable() else " " for c in str(value or "")).split())[:120]


def _when(value, offset=""):
    try:
        local = datetime.strptime(_text(value), "%Y:%m:%d %H:%M:%S")
        zone = datetime.strptime(offset, "%z").strftime("%z") if offset else ""
    except ValueError:
        return None if not offset else _when(value)
    # Without an offset this is the camera's own clock, in an unknown time zone.
    return local.isoformat() + (f"{zone[:3]}:{zone[3:]}" if zone else "")


def _number(value):
    try:
        value = float(value)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    return value if math.isfinite(value) else None


def _angle(parts, reference, positive, negative, limit):
    if not isinstance(parts, tuple) or len(parts) != 3 or _text(reference).upper() not in (positive, negative):
        return None
    parts = [_number(p) for p in parts]
    if None in parts or any(p < 0 for p in parts):
        return None
    angle = parts[0] + parts[1] / 60 + parts[2] / 3600
    if angle > limit:
        return None
    return round(-angle if _text(reference).upper() == negative else angle, 6)


def details(data):
    from PIL import Image
    from pillow_heif import register_heif_opener

    register_heif_opener()

    Image.MAX_IMAGE_PIXELS = None  # only the header is read
    with Image.open(BytesIO(data), formats=FORMATS) as image:
        base = image.getexif()
        inner, gps = base.get_ifd(EXIF), base.get_ifd(GPS)
        width, height = image.size
    make, model = _text(base.get(MAKE)), _text(base.get(MODEL))
    latitude = _angle(gps.get(2), gps.get(1), "N", "S", 90)
    longitude = _angle(gps.get(4), gps.get(3), "E", "W", 180)
    # Cameras without a fix often store zeros.
    located = latitude is not None and longitude is not None and (latitude, longitude) != (0, 0)
    altitude = _number(gps.get(6))
    if altitude is not None and gps.get(5) in (1, b"\x01"):
        altitude = -altitude
    return {
        "width": width, "height": height,
        "camera": model if model.lower().startswith(make.lower()) else f"{make} {model}".strip(),
        "lens": _text(inner.get(LENS)), "software": _text(base.get(SOFTWARE)),
        "taken": _when(inner.get(TAKEN), _text(inner.get(TAKEN_OFFSET))), "changed": _when(base.get(CHANGED)),
        "location": {"latitude": latitude, "longitude": longitude,
                     "altitude": round(altitude, 1) if altitude is not None else None} if located else None,
    }


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CPU, (5, 5))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024**2, 512 * 1024**2))
    print(json.dumps(details(sys.stdin.buffer.read())))
