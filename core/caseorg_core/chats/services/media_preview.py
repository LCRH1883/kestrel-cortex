"""Small preview images of the photos in a chat export.

A preview is a derived file: made from the photo's bytes on request, kept under its sha256 in a cache folder beside
the write-once store (``VAULT_DIR/_derived/chat-previews``, or ``settings.CHAT_PREVIEW_DIR``), and made again when it
is missing. It has no Blob row and is never evidence. iPhone photos (HEIC) are read through ``pillow-heif``.
"""

from __future__ import annotations

import hashlib
import io
import uuid
from pathlib import Path

from django.conf import settings
from PIL import Image, ImageOps, UnidentifiedImageError

from caseorg_core.platform import files

from ..models import ChatMediaFile
from . import media_files

EDGE = 480
MAX_SOURCE_BYTES = 64 * 1024 * 1024
MAX_PIXELS = 100_000_000
_heif = {"tried": False, "ok": False}


class PreviewError(Exception):
    pass


def cache_dir(proceeding=None) -> Path:
    configured = getattr(settings, "CHAT_PREVIEW_DIR", None)
    if configured:
        base = Path(configured)
        return base / str(proceeding.storage_key) if proceeding is not None else base
    if proceeding is not None:
        return Path(settings.VAULT_DIR) / "cases" / str(proceeding.storage_key) / "_derived" / "chat-previews"
    return Path(settings.VAULT_DIR) / "_derived" / "chat-previews"


def cache_path(sha256: str, proceeding=None) -> Path:
    return cache_dir(proceeding) / sha256[:2] / f"{sha256}-{EDGE}.jpg"


def heif_ready() -> bool:
    if not _heif["tried"]:
        _heif["tried"] = True
        try:
            import pillow_heif

            pillow_heif.register_heif_opener()
            _heif["ok"] = True
        except Exception:  # noqa: BLE001 - not installed, or its library can't load: other photos still preview
            _heif["ok"] = False
    return _heif["ok"]


def preview(media: ChatMediaFile) -> Path:
    """The cached preview of a photo, made now if it is not there."""
    if media.kind != ChatMediaFile.Kind.PHOTO:
        raise PreviewError("Only photos have a preview")
    proceeding = None
    try:
        proceeding = media.reading.source.version.evidence_item.proceeding
    except Exception:  # noqa: BLE001
        proceeding = None
    path = cache_path(media.sha256, proceeding)
    if path.is_file():
        return path
    if media.media_type in ("image/heic", "image/heif", "image/avif") and not heif_ready():
        raise PreviewError("This photo format (HEIC) can't be previewed on this installation")
    try:
        data = media_files.read_all(media, MAX_SOURCE_BYTES)
    except media_files.MediaError as exc:
        raise PreviewError(str(exc)) from exc
    if hashlib.sha256(data).hexdigest() != media.sha256:
        raise PreviewError("The file read from the export is not the one that was listed")
    jpeg = render(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{uuid.uuid4().hex}.part")
    try:
        temp.write_bytes(jpeg)
        files.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    return path


def render(data: bytes) -> bytes:
    try:
        with Image.open(io.BytesIO(data)) as img:
            if img.width * img.height > MAX_PIXELS:
                raise PreviewError("The photo is too large for a preview")
            img.draft("RGB", (EDGE, EDGE))
            img = ImageOps.exif_transpose(img)
            img.thumbnail((EDGE, EDGE))
            if img.mode in ("RGBA", "LA", "P"):
                rgba = img.convert("RGBA")
                flat = Image.new("RGB", rgba.size, (255, 255, 255))
                flat.paste(rgba, mask=rgba.getchannel("A"))
                img = flat
            elif img.mode != "RGB":
                img = img.convert("RGB")
            out = io.BytesIO()
            img.save(out, "JPEG", quality=80)
            return out.getvalue()
    except PreviewError:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError, SyntaxError) as exc:
        raise PreviewError("This photo can't be previewed") from exc
