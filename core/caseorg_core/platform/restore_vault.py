"""The evidence files of a safe restore: files that are missing are added from the backup, and nothing else happens.

No file in the vault or on an evidence drive is changed, replaced or deleted, even when it differs from the backup's.
Each evidence file is named by its fingerprint; a file is read to the end and compared with its name before it gets its
place. A file that belongs on an evidence drive goes there; if that drive is away it is counted and left out.
"""

from __future__ import annotations

import hashlib
import os
import tarfile
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from django.conf import settings

from caseorg_core.documents import volumes
from caseorg_core.documents.models import Blob, StorageVolume

from . import files
from .backup_check import CHUNK, SHA256
from .backups import BackupError
from .restore import safe_member


@contextmanager
def _inside(archive: Path) -> Iterator[tarfile.TarFile]:
    """The backup's vault part, read from start to end without unpacking the backup first."""
    with tarfile.open(archive, "r|gz") as outer:
        for member in outer:
            if member.name == "vault.tar" and member.isfile():
                with tarfile.open(fileobj=outer.extractfile(member), mode="r|") as inner:
                    yield inner
                return
    raise BackupError("The backup holds no evidence files part.")


def _drives() -> dict[str, Path | None]:
    """{vault path: the drive's folder, or None while it is away} for the files the database places on a drive."""
    roots: dict[int, Path | None] = {}
    for volume in StorageVolume.objects.all():
        try:
            roots[volume.pk] = volumes.root_of(volume)
        except volumes.VolumeOffline:
            roots[volume.pk] = None
    return {rel: roots.get(pk) for rel, pk in
            Blob.objects.filter(volume__isnull=False).values_list("relative_path", "volume_id")}


def _missing(inner: tarfile.TarFile, tally: dict) -> Iterator[tuple[tarfile.TarInfo, Path, Path]]:
    """(member, root, final place) of each file that is not there. Counts the others."""
    main, drives = Path(settings.VAULT_DIR), _drives()
    for member in inner:
        safe_member(member, main.resolve())
        if not member.isfile() or not SHA256.fullmatch(member.name.rsplit("/", 1)[-1]):
            continue  # not evidence: a file without a fingerprint cannot be checked
        root = drives.get(member.name, main)
        if root is None:
            tally["away"] += 1
            continue
        final = root / member.name
        if os.path.lexists(final):
            tally["kept"] += 1
            tally["different"] += final.stat().st_size != member.size
            continue
        yield member, root, final


def _tally() -> dict:
    return {"added": 0, "kept": 0, "away": 0, "different": 0}


def missing_bytes(archive: Path) -> int:
    with _inside(archive) as inner:
        return sum(member.size for member, _, _ in _missing(inner, _tally()))


def add_missing(archive: Path) -> dict:
    """{"added", "kept", "away" (their drive is not connected), "different" (left as they are; not the backup's size)}."""
    tally = _tally()
    with _inside(archive) as inner:
        for member, root, final in _missing(inner, tally):
            _add(inner.extractfile(member), root, final)
            tally["added"] += 1
    return tally


def _add(data, root: Path, final: Path) -> None:
    waiting = root / "tmp"
    waiting.mkdir(parents=True, exist_ok=True)
    part, digest = waiting / f"{uuid.uuid4().hex}.part", hashlib.sha256()
    try:
        with part.open("xb") as out:
            while chunk := data.read(CHUNK):
                digest.update(chunk)
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        if digest.hexdigest() != final.name:
            raise BackupError("An evidence file in the backup does not match its fingerprint.")
        final.parent.mkdir(parents=True, exist_ok=True)
        files.store(part, final)
    finally:
        files.remove(part)
