"""Content-addressed, write-once, case-partitioned file storage under settings.VAULT_DIR.

    tmp/<uuid>.part                                     in-progress uploads (cleaned by the reconciler)
    cases/<proceeding.storage_key>/blobs/ab/cd/<sha256> verified immutable bytes for one case, mode 0444
    inbox/blobs/ab/cd/<sha256>                          staging bytes for unassigned Evidence Inbox items
    blobs/ab/cd/<sha256>                                legacy pre-partition vault path (read-only until migrated)
"""

from pathlib import Path

from django.conf import settings
from django.db import IntegrityError, transaction

from caseorg_core.platform import files
from caseorg_core.workspaces.vault import CHUNK, TempFile, UploadTooLarge, sha256_of, stage

from .models import Blob

MAX_UPLOAD_BYTES = 512 * 1024 * 1024


def case_dir(proceeding) -> Path:
    return Path(settings.VAULT_DIR) / "cases" / str(proceeding.storage_key)


def tmp_dir(proceeding=None) -> Path:
    d = (case_dir(proceeding) / "tmp") if proceeding is not None else (Path(settings.VAULT_DIR) / "tmp")
    d.mkdir(parents=True, exist_ok=True)
    return d


def legacy_blob_relative_path(sha256: str) -> str:
    return f"blobs/{sha256[:2]}/{sha256[2:4]}/{sha256}"


def blob_relative_path(sha256: str, proceeding=None) -> str:
    if proceeding is not None:
        return f"cases/{proceeding.storage_key}/blobs/{sha256[:2]}/{sha256[2:4]}/{sha256}"
    return f"inbox/blobs/{sha256[:2]}/{sha256[2:4]}/{sha256}"


def receive(stream, max_bytes: int = MAX_UPLOAD_BYTES, *, proceeding=None) -> TempFile:
    """Stream to a private temp file, hashing as we go."""
    return stage(stream, tmp_dir(proceeding), max_bytes)


def receive_path(src: Path, max_bytes: int = MAX_UPLOAD_BYTES, *, proceeding=None) -> TempFile:
    with open(src, "rb") as f:
        return receive(f, max_bytes, proceeding=proceeding)


def commit(temp: TempFile, media_type: str, *, proceeding=None) -> tuple[Blob, bool]:
    """Move verified bytes into the case's vault (or inbox staging when ``proceeding`` is None).

    Identical bytes are deduplicated *within that case only*. The file move happens before the
    row is written; if the transaction later rolls back, the file is an orphan that a future
    identical import in the same case re-adopts after re-verifying its hash.
    """
    existing = Blob.objects.filter(proceeding=proceeding, sha256=temp.sha256).first()
    if existing:
        temp.discard()
        return existing, False

    rel = blob_relative_path(temp.sha256, proceeding=proceeding)
    final = Path(settings.VAULT_DIR) / rel
    final.parent.mkdir(parents=True, exist_ok=True)
    if final.exists():
        if sha256_of(final) != temp.sha256:
            raise RuntimeError(f"Vault file {rel} does not match its name; refusing to overwrite")
        temp.discard()
    else:
        try:
            files.store(temp.path, final)
        except PermissionError:  # Windows: the same bytes arrived meanwhile and are read-only
            if not final.exists() or sha256_of(final) != temp.sha256:
                raise
            temp.discard()

    try:
        with transaction.atomic():
            blob = Blob.objects.create(
                proceeding=proceeding,
                sha256=temp.sha256,
                size=temp.size,
                media_type=media_type,
                relative_path=rel,
            )
        return blob, True
    except IntegrityError:
        # A concurrent import of the same bytes in this case won the race.
        return Blob.objects.get(proceeding=proceeding, sha256=temp.sha256), False


def copy_blob_to_case(source: Blob, target_proceeding) -> tuple[Blob, bool]:
    """Copy verified bytes from ``source`` into ``target_proceeding``'s isolated vault.

    Never shares a Blob row or file path across cases. Verifies SHA-256 while streaming.
    """
    if target_proceeding is None:
        raise ValueError("target_proceeding is required when copying a blob into a case vault")
    if source.proceeding_id == target_proceeding.pk:
        return source, False
    existing = Blob.objects.filter(proceeding=target_proceeding, sha256=source.sha256).first()
    if existing is not None:
        return existing, False
    src_path = source.path
    if not src_path.is_file():
        raise FileNotFoundError(f"Source vault file missing: {source.relative_path}")
    temp = receive_path(src_path, max_bytes=max(MAX_UPLOAD_BYTES, source.size + 1), proceeding=target_proceeding)
    if temp.sha256 != source.sha256:
        temp.discard()
        raise RuntimeError(f"Source vault file {source.relative_path} failed SHA-256 check; refusing to copy")
    return commit(temp, source.media_type, proceeding=target_proceeding)


def verify(blob: Blob) -> bool:
    return blob.path.exists() and sha256_of(blob.path) == blob.sha256
