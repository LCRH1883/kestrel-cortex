"""Filesystem primitives for preserving original bytes within one workspace's vault."""

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import stat
import tempfile
from typing import BinaryIO

CHUNK = 1024 * 1024


class UploadTooLarge(Exception):
    pass


class IntegrityFailure(OSError):
    pass


@dataclass
class TempFile:
    path: Path
    sha256: str
    size: int

    def discard(self) -> None:
        self.path.unlink(missing_ok=True)


def stage(stream: BinaryIO, directory: Path, max_bytes: int) -> TempFile:
    directory.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    size = 0
    with tempfile.NamedTemporaryFile(dir=directory, suffix=".part", delete=False) as out:
        path = Path(out.name)
        try:
            while chunk := stream.read(CHUNK):
                size += len(chunk)
                if size > max_bytes:
                    raise UploadTooLarge(f"File is larger than {max_bytes // (1024 * 1024)} MB")
                digest.update(chunk)
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        except BaseException:
            out.close()
            path.unlink(missing_ok=True)
            raise
    return TempFile(path, digest.hexdigest(), size)


def sha256_of(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def open_verified(path: Path, sha256: str, size: int) -> BinaryIO:
    """Return the same open descriptor we verified, rewound to the original's first byte."""
    stream = path.open("rb")
    try:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size != size:
            raise IntegrityFailure("The stored original has an unexpected size or file type.")
        if hashlib.file_digest(stream, "sha256").hexdigest() != sha256:
            raise IntegrityFailure("The stored original failed its SHA-256 check.")
        stream.seek(0)
        return stream
    except BaseException:
        stream.close()
        raise


def publish(temp: TempFile, destination: Path, *, vault_root: Path) -> None:
    """Publish a fully written original on the same filesystem. Concurrent writers can only adopt it."""
    try:
        destination.parent.relative_to(vault_root)
        destination.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(temp.path, 0o444)
        try:
            os.link(temp.path, destination)
        except FileExistsError:
            with open_verified(destination, temp.sha256, temp.size):
                pass
        # The receipt can commit next. Persist every new directory entry up to the mounted vault.
        parent = destination.parent
        while True:
            directory = os.open(parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
            if parent == vault_root:
                break
            parent = parent.parent
    finally:
        temp.discard()
