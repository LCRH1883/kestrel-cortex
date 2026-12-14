"""Content-addressed, write-once file storage under settings.VAULT_DIR.

    tmp/<uuid>.part            in-progress uploads (cleaned by the reconciler)
    blobs/ab/cd/<sha256>       verified immutable bytes, mode 0444
"""

import hashlib
import os
import uuid
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings
from django.db import IntegrityError, transaction

from .models import Blob

CHUNK = 1024 * 1024
MAX_UPLOAD_BYTES = 512 * 1024 * 1024


class UploadTooLarge(Exception):
    pass


@dataclass
class TempFile:
    path: Path
    sha256: str
    size: int

    def discard(self) -> None:
        self.path.unlink(missing_ok=True)


def tmp_dir() -> Path:
    d = settings.VAULT_DIR / "tmp"
    d.mkdir(parents=True, exist_ok=True)
    return d


def blob_relative_path(sha256: str) -> str:
    return f"blobs/{sha256[:2]}/{sha256[2:4]}/{sha256}"


def receive(stream, max_bytes: int = MAX_UPLOAD_BYTES) -> TempFile:
    """Stream to a private temp file, hashing as we go."""
    path = tmp_dir() / f"{uuid.uuid4().hex}.part"
    digest = hashlib.sha256()
    size = 0
    try:
        with open(path, "xb") as out:
            for chunk in iter(lambda: stream.read(CHUNK), b""):
                size += len(chunk)
                if size > max_bytes:
                    raise UploadTooLarge(f"File is larger than {max_bytes // (1024 * 1024)} MB")
                digest.update(chunk)
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return TempFile(path=path, sha256=digest.hexdigest(), size=size)


def receive_path(src: Path, max_bytes: int = MAX_UPLOAD_BYTES) -> TempFile:
    with open(src, "rb") as f:
        return receive(f, max_bytes)


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def commit(temp: TempFile, media_type: str) -> tuple[Blob, bool]:
    """Move verified bytes into the vault. Returns (blob, created).

    Identical bytes are stored once. The file move happens before the row is
    written; if the transaction later rolls back, the file is an orphan that a
    future identical import re-adopts after re-verifying its hash.
    """
    existing = Blob.objects.filter(sha256=temp.sha256).first()
    if existing:
        temp.discard()
        return existing, False

    rel = blob_relative_path(temp.sha256)
    final = settings.VAULT_DIR / rel
    final.parent.mkdir(parents=True, exist_ok=True)
    if final.exists():
        if sha256_of(final) != temp.sha256:
            raise RuntimeError(f"Vault file {rel} does not match its name; refusing to overwrite")
        temp.discard()
    else:
        os.replace(temp.path, final)
        os.chmod(final, 0o444)

    try:
        with transaction.atomic():
            blob = Blob.objects.create(
                sha256=temp.sha256, size=temp.size, media_type=media_type, relative_path=rel
            )
        return blob, True
    except IntegrityError:
        # A concurrent import of the same bytes won the race.
        return Blob.objects.get(sha256=temp.sha256), False


def verify(blob: Blob) -> bool:
    return blob.path.exists() and sha256_of(blob.path) == blob.sha256
