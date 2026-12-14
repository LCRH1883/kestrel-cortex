"""Reading the chat text out of a stored original: a plain export file, or one member of a zip.

The zip is never extracted to disk. Its entry list is checked, the chosen text member is read
into memory with a size cap, and the other members' base names become the "media present"
list. Byte offsets in parsed messages refer to the chat text file (the member, for a zip), whose
sha256 is recorded alongside the original's.
"""

from __future__ import annotations

import hashlib
import posixpath
import zipfile
import zlib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

ZIP_MAGIC = b"PK\x03\x04"
MAX_ENTRIES = 200_000
MAX_CHAT_BYTES = 256 * 1024 * 1024
MAX_RATIO = 200  # uncompressed / compressed, for the member we read


class ChatFileError(Exception):
    pass


@dataclass
class ChatFile:
    data: bytes
    member_name: str = ""
    member_sha256: str = ""
    media_names: frozenset[str] | None = None
    other_text_members: list[str] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)


def is_zip(path: Path) -> bool:
    with open(path, "rb") as f:
        return f.read(4) == ZIP_MAGIC


def open_chat_file(path: Path, member_name: str = "", companions: list[str] | None = None) -> ChatFile:
    if not is_zip(path):
        size = path.stat().st_size
        if size > MAX_CHAT_BYTES:
            raise ChatFileError(f"Chat file is too large to read ({size // (1024 * 1024)} MB)")
        data = path.read_bytes()
        media = frozenset(companions) if companions is not None else None
        return ChatFile(data=data, media_names=media)
    return _from_zip(path, member_name)


def _from_zip(path: Path, member_name: str) -> ChatFile:
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        raise ChatFileError("The zip file is damaged") from exc
    with z:
        infos = [i for i in z.infolist() if not i.is_dir()]
        if len(infos) > MAX_ENTRIES:
            raise ChatFileError(f"The zip has too many files ({len(infos)})")
        texts = [i for i in infos if i.filename.lower().endswith(".txt")]
        if not texts:
            raise ChatFileError("No chat text file (.txt) was found in the zip")
        chosen = _choose(texts, member_name)
        counts = Counter(i.filename for i in infos)
        if counts[chosen.filename] > 1:
            raise ChatFileError("The zip has multiple entries for this chat path. Choose a unique transcript.")
        if chosen.file_size > MAX_CHAT_BYTES:
            raise ChatFileError("The chat text file in the zip is too large to read")
        if chosen.compress_size and chosen.file_size / chosen.compress_size > MAX_RATIO:
            raise ChatFileError("The chat text file in the zip expands to an unreasonable size")
        try:
            with z.open(chosen) as f:
                data = f.read(MAX_CHAT_BYTES + 1)
        except RuntimeError as exc:  # encrypted member
            raise ChatFileError("The chat text file in the zip is password-protected") from exc
        except NotImplementedError as exc:  # e.g. Deflate64
            raise ChatFileError("The zip uses a compression method that can't be read") from exc
        except (zipfile.BadZipFile, zlib.error, EOFError, OSError) as exc:  # CRC mismatch, truncated data
            raise ChatFileError("The chat text file in the zip is damaged") from exc
        if len(data) > MAX_CHAT_BYTES:
            raise ChatFileError("The chat text file in the zip is too large to read")
        media = frozenset(posixpath.basename(i.filename) for i in infos if i is not chosen and counts[i.filename] == 1)
        others = sorted(i.filename for i in texts if i is not chosen)
        warnings = []
        if others:
            warnings.append({"code": "member_choice", "message": f"The zip has {len(texts)} text files; "
                             f"read {chosen.filename!r}. Choose another in the settings if needed.",
                             "members": others[:20]})
        return ChatFile(data=data, member_name=chosen.filename, member_sha256=hashlib.sha256(data).hexdigest(),
                        media_names=media, other_text_members=others, warnings=warnings)


def _choose(texts: list[zipfile.ZipInfo], wanted: str) -> zipfile.ZipInfo:
    if wanted:
        for info in texts:
            if info.filename == wanted:
                return info
        raise ChatFileError(f"{wanted!r} is not in the zip")
    def rank(info: zipfile.ZipInfo):
        base = posixpath.basename(info.filename)
        return (base != "_chat.txt", not base.lower().startswith("whatsapp chat"), info.filename.count("/"),
                -info.file_size, info.filename)
    return sorted(texts, key=rank)[0]
