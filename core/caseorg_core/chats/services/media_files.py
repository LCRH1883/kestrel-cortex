"""Reading the files of a chat export out of the stored original, one at a time.

A zip is never extracted: its entry list is checked, and a member is only ever read as a stream (to hash it, to send
it to the browser, or to hand it to the evidence intake). Nothing is written to disk under a member's name. The
limits are those of the chat text (``sources``): entry count, size, compression ratio; a member whose path points
outside the export, an archive inside the export and a password-protected member are left out and listed with the
reason. An export folder has no zip: its files were stored beside the chat as items of their own
(``documents.FamilyLink``), and are read from there.
"""

from __future__ import annotations

from collections import Counter
import hashlib
import posixpath
import re
import zipfile
import zlib
from contextlib import contextmanager
from dataclasses import dataclass

from caseorg_core.documents import media_type
from caseorg_core.documents.models import Blob, FamilyLink

from ..models import ChatMediaFile, ChatSource
from . import sources

MAX_MEMBER_BYTES = 4 * 1024 * 1024 * 1024
HEAD_BYTES = 8192
CHUNK = 1024 * 1024
RATIO_FLOOR = 1024 * 1024  # a small file may compress well (silence, a plain image); only a large one is a bomb
Kind = ChatMediaFile.Kind

HEIF_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1"}
AUDIO_BRANDS = {b"M4A ", b"M4B ", b"M4P "}
AUDIO_SUFFIXES = (".m4a", ".aac", ".opus", ".ogg", ".oga", ".mp3", ".amr", ".wav")
DRIVE_RE = re.compile(r"^[A-Za-z]:")
JUNK_RE = re.compile(r"(^|/)(__MACOSX/|\.DS_Store$|Thumbs\.db$)")


class MediaError(Exception):
    """The whole export is refused (damaged zip, too many files)."""


class MemberRefused(Exception):
    """One file is left out; the message is the reason shown to the user."""


@dataclass
class Facts:
    size: int
    sha256: str
    kind: str
    media_type: str


def is_zip(source: ChatSource) -> bool:
    return sources.is_zip(source.version.blob.path)


def path_key(path: str) -> str:
    return hashlib.sha256(path.encode("utf-8", "surrogatepass")).hexdigest()


def unsafe_path(name: str) -> bool:
    """A path that would leave the export if it were ever used as one (it never is)."""
    if not name or "\0" in name or name.startswith(("/", "\\")) or DRIVE_RE.match(name):
        return True
    return any(part == ".." for part in re.split(r"[\\/]", name))


def is_archive(head: bytes) -> bool:
    """A compressed archive, from its first bytes. Office and OpenDocument files are zip packages, not archives
    of other evidence: they are told apart by their first entry's name, without opening anything."""
    if head.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
        first = head[30:160]
        return not (first.startswith((b"[Content_Types].xml", b"mimetypeapplication/")) or b"_rels/.rels" in first)
    if head.startswith((b"7z\xbc\xaf\x27\x1c", b"Rar!\x1a\x07", b"\x1f\x8b", b"BZh", b"\xfd7zXZ\x00")):
        return True
    return head[257:262] == b"ustar"


def sniff(head: bytes, name: str) -> tuple[str, str]:
    """(kind, media type) from the first bytes. The name only settles what the bytes leave open (an MP4
    container holding sound alone)."""
    lower = name.lower()
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in HEIF_BRANDS:
            return Kind.PHOTO, "image/heic"
        if brand in {b"avif", b"avis"}:
            return Kind.PHOTO, "image/avif"
        if brand in AUDIO_BRANDS or lower.endswith(AUDIO_SUFFIXES):
            return Kind.AUDIO, "audio/mp4"
        return Kind.VIDEO, "video/quicktime" if brand == b"qt  " else "video/mp4"
    if head.startswith(b"OggS"):
        return (Kind.VIDEO, "video/ogg") if b"theora" in head[:512] else (Kind.AUDIO, "audio/ogg")
    try:
        mime = media_type.from_bytes(head) or "application/octet-stream"
    except Exception:  # noqa: BLE001 - unknown media should still be listed
        mime = "application/octet-stream"
    if mime.startswith("image/") and mime != "image/svg+xml":
        return Kind.PHOTO, mime
    if mime.startswith("audio/"):
        return Kind.AUDIO, mime
    if mime.startswith("video/"):
        if lower.endswith(AUDIO_SUFFIXES):
            return Kind.AUDIO, mime.replace("video/", "audio/", 1)
        return Kind.VIDEO, mime
    return Kind.OTHER, mime[:120]


# ------------------------------------------------------------------ zip members


def open_zip(source: ChatSource) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(source.version.blob.path)
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        raise MediaError("The zip file is damaged") from exc


def members(z: zipfile.ZipFile, chat_member: str) -> tuple[list[zipfile.ZipInfo], list[dict]]:
    """(members that may be read, [{path, reason}] left out). Raises MediaError for the whole export."""
    infos = [i for i in z.infolist() if not i.is_dir()]
    if len(infos) > sources.MAX_ENTRIES:
        raise MediaError(f"The zip has too many files ({len(infos)})")
    ok, skipped = [], []
    counts = Counter(i.filename for i in infos)
    for info in infos:
        name = info.filename
        if name == chat_member or JUNK_RE.search(name):
            continue
        reason = member_problem(info)
        if reason is None and counts[name] > 1:
            reason = "The zip lists this path twice"
        if reason:
            skipped.append({"path": name[:500], "reason": reason})
            continue
        ok.append(info)
    return ok, skipped


def member_problem(info: zipfile.ZipInfo) -> str | None:
    if unsafe_path(info.filename):
        return "Its path points outside the export"
    if info.flag_bits & 0x1:
        return "It is password-protected"
    if info.file_size > MAX_MEMBER_BYTES:
        return f"It is too large to read ({info.file_size // (1024 * 1024)} MB)"
    if info.file_size > RATIO_FLOOR and info.file_size / max(info.compress_size, 1) > sources.MAX_RATIO:
        return "It expands to an unreasonable size"
    return None


def read_member(z: zipfile.ZipFile, info: zipfile.ZipInfo) -> Facts:
    """Hash one member while streaming it. An archive is recognised from its first bytes and not read further."""
    digest, size, head = hashlib.sha256(), 0, b""
    try:
        with z.open(info) as f:
            head = f.read(HEAD_BYTES)
            if is_archive(head):
                raise MemberRefused("It is an archive inside the export; archives are not opened")
            chunk = head
            while chunk:
                size += len(chunk)
                digest.update(chunk)
                chunk = f.read(CHUNK)
    except RuntimeError as exc:
        raise MemberRefused("It is password-protected") from exc
    except NotImplementedError as exc:
        raise MemberRefused("It uses a compression method that can't be read") from exc
    except (zipfile.BadZipFile, zlib.error, EOFError, OSError) as exc:
        raise MemberRefused("It is damaged in the zip") from exc
    kind, media_type = sniff(head, info.filename)
    return Facts(size=size, sha256=digest.hexdigest(), kind=kind, media_type=media_type)


# ------------------------------------------------------------------ export folders (files stored beside the chat)


def companion_links(source: ChatSource):
    return (FamilyLink.objects.filter(parent_version=source.version, role=FamilyLink.Role.ATTACHMENT,
                                      child_version__isnull=False)
            .select_related("child_version__blob", "child_item").order_by("occurrence", "id"))


def blob_facts(blob: Blob, name: str) -> Facts:
    with open(blob.path, "rb") as f:
        head = f.read(HEAD_BYTES)
    kind, media_type = sniff(head, name)
    return Facts(size=blob.size, sha256=blob.sha256, kind=kind, media_type=media_type)


def companion_blob(media: ChatMediaFile) -> Blob | None:
    link = companion_links(media.source).filter(locator=media.path[:200], child_item_id=media.added_item_id,
                                                child_version__evidence_item_id=media.added_item_id).first()
    return link.child_version.blob if link else None


# ------------------------------------------------------------------ one indexed file as a stream


class _Member:
    """A zip member as a seekable stream that closes its zip with it."""

    def __init__(self, z: zipfile.ZipFile, f):
        self._z, self._f = z, f

    def read(self, n: int = -1) -> bytes:
        return self._f.read(n)

    def seek(self, offset: int) -> None:
        self._f.seek(offset)

    def close(self) -> None:
        try:
            self._f.close()
        finally:
            self._z.close()


def open_media(media: ChatMediaFile):
    """The file's bytes as a stream (read, seek, close). Raises MediaError when they can't be reached."""
    source = media.source
    if not is_zip(source):
        blob = companion_blob(media)
        if blob is None or blob.sha256 != media.sha256:
            raise MediaError("The file is no longer stored beside this chat")
        try:
            return open(blob.path, "rb")
        except OSError as exc:
            raise MediaError("The stored file can't be read") from exc
    z = open_zip(source)
    try:
        if sum(i.filename == media.path for i in z.infolist()) != 1:
            raise MediaError("The archive has no unique entry for this file")
        info = z.getinfo(media.path)
        if member_problem(info) or info.file_size != media.size:
            raise MediaError("The file in the zip is not the one that was listed")
        return _Member(z, z.open(info))
    except MediaError:
        z.close()
        raise
    except (KeyError, RuntimeError, NotImplementedError, zipfile.BadZipFile, OSError) as exc:
        z.close()
        raise MediaError("The file can't be read from the zip") from exc


@contextmanager
def opened(media: ChatMediaFile):
    f = open_media(media)
    try:
        yield f
    finally:
        f.close()


def read_all(media: ChatMediaFile, limit: int) -> bytes:
    if media.size > limit:
        raise MediaError("The file is too large for a preview")
    try:
        with opened(media) as f:
            return f.read(limit + 1)[:limit]
    except (zipfile.BadZipFile, zlib.error, EOFError, OSError) as exc:
        raise MediaError("The file is damaged in the zip") from exc


def base_name(path: str) -> str:
    return posixpath.basename(path.replace("\\", "/"))[:255]
