"""The app's own copy of Node.js, which Gemini CLI needs, and careful unpacking of downloaded archives.

Node is downloaded from nodejs.org at one tested version. Its SHA-256 is written here, not read from the download
site, and is checked before the archive is opened. Only the ``node`` program and its licence are kept: no npm, so
nothing in the app can fetch further packages with it.
"""

from __future__ import annotations

import os
import shutil
import tarfile
from collections.abc import Callable
from pathlib import Path, PurePosixPath

VERSION = "24.24.0"  # LTS "Krypton"
BASE_URL = "https://nodejs.org/dist"
# https://nodejs.org/dist/v24.24.0/SHASUMS256.txt
SHA256 = {
    ("darwin", "arm64"): "a729e07b7a04780eaf657544ab0a6d6c25a64a06f835cbc4caf50d9fe4126e14",
    ("darwin", "x64"): "584e8ea7a28ae61bd74d550c23883026b6febf7c0def35588a0ff62128875272",
    ("linux", "arm64"): "b6f6681e3560e4d61ffbcd6686e25640624276f4b6b28015647bbeee0fb9a5a8",
    ("linux", "x64"): "dde10a3a9dc4b3a942ecd0aef322dd9ed3ad869eebe7988cfba8101efd6ea937",
}
KEEP = frozenset({"bin/node", "LICENSE"})
PROGRAMS = frozenset({"bin/node"})
MAX_UNPACKED_BYTES = 600 * 1024 * 1024
MAX_FILES = 5000


class UnsafeArchive(Exception):
    """An archive that would write outside its folder, or holds anything but plain files."""


def archive_url(os_name: str, arch: str) -> str:
    return f"{BASE_URL}/v{VERSION}/node-v{VERSION}-{os_name}-{arch}.tar.gz"


def _inside(name: str, wanted: Callable[[str], bool] | None) -> str | None:
    """The path below the archive's single top folder, or None to leave the file out. Raises for a path that escapes."""
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or "\\" in name or "\0" in name:
        raise UnsafeArchive("The download holds a file that would be written outside its folder.")
    rel = "/".join(path.parts[1:])
    return rel if rel and (wanted is None or wanted(rel)) else None


def unpack(archive: Path, dest: Path, *, wanted: Callable[[str], bool] | None = None,
           programs: frozenset[str] = frozenset()) -> int:
    """Unpack plain files below the archive's top folder into the new folder ``dest``; returns how many.

    Links and special files among the wanted files are refused, permissions in the archive are ignored, and an
    existing file is never written over.
    """
    dest.mkdir(parents=True)
    root = dest.resolve()
    count = total = 0
    with tarfile.open(archive, "r:gz") as tf:
        for member in tf:
            rel = _inside(member.name, wanted)
            if rel is None or member.isdir():
                continue
            if not member.isreg():
                raise UnsafeArchive("The download holds a link or special file where a plain file was expected.")
            count, total = count + 1, total + member.size
            if count > MAX_FILES or total > MAX_UNPACKED_BYTES:
                raise UnsafeArchive("The download is larger than expected.")
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.parent.resolve().is_relative_to(root):
                raise UnsafeArchive("The download holds a file that would be written outside its folder.")
            source = tf.extractfile(member)
            assert source is not None
            with source, target.open("xb") as out:
                shutil.copyfileobj(source, out)
            os.chmod(target, 0o755 if rel in programs else 0o644)
    return count


def fetch(work: Path, dest: Path, platform_info: tuple[str, str],
          download: Callable[..., str]) -> Path:
    """Download, check and unpack Node into ``dest``; returns the ``node`` program."""
    archive = work / "node.tar.gz"
    download(archive_url(*platform_info), archive, expected_sha256=SHA256[platform_info])
    unpack(archive, dest, wanted=KEEP.__contains__, programs=PROGRAMS)
    archive.unlink()
    node = dest / "bin/node"
    if not node.is_file():
        raise UnsafeArchive("The Node.js download did not contain the expected program.")
    return node
