"""Which vault files a verified backup holds. Used before an old copy of a moved blob is removed,
and before pruning or deleting a backup that uniquely covers files living on an evidence drive.

A backup counts as verified when its record says completed with the vault included, its archive is still
on disk, and the archive's SHA-256 still equals the one recorded when it was made.
"""

from __future__ import annotations

import tarfile

from caseorg_core.platform import backups
from caseorg_core.platform.models import BackupRecord


def _vault_members(record: BackupRecord) -> dict[str, int] | None:
    """{path inside the vault: size} for one backup, or None when the backup is not verified."""
    path = backups.resolve_archive_path(record)
    if path is None or not record.sha256:
        return None
    try:
        if backups._sha256_file(path) != record.sha256:
            return None
        with tarfile.open(path, "r:gz") as outer:
            inner = outer.extractfile("vault.tar")
            if inner is None:
                return None
            with tarfile.open(fileobj=inner, mode="r|") as vault_tar:
                return {m.name: m.size for m in vault_tar if m.isfile()}
    except (OSError, KeyError, tarfile.TarError):
        return None


def _cached_members(
    record: BackupRecord, cache: dict[int, dict[str, int] | None] | None
) -> dict[str, int] | None:
    if cache is not None and record.id in cache:
        return cache[record.id]
    members = _vault_members(record)
    if cache is not None:
        cache[record.id] = members
    return members


def sole_covered_drive_blobs(
    target: BackupRecord,
    *,
    exclude_ids: set[int] | None = None,
    members_cache: dict[int, dict[str, int] | None] | None = None,
):
    """Return drive-stored Blobs whose only remaining verified backup copy is ``target``."""
    from caseorg_core.documents.models import Blob

    if target.status != BackupRecord.Status.OK or not target.include_vault:
        return []
    drive_blobs = list(Blob.objects.filter(volume_id__isnull=False).select_related("volume"))
    if not drive_blobs:
        return []

    target_members = _cached_members(target, members_cache)
    if not target_members:
        return []

    remaining_blobs = [b for b in drive_blobs if target_members.get(b.relative_path) == b.size]
    if not remaining_blobs:
        return []

    skip_ids = {target.id}
    if exclude_ids:
        skip_ids.update(exclude_ids)

    others = BackupRecord.objects.filter(
        status=BackupRecord.Status.OK, include_vault=True
    ).exclude(id__in=skip_ids).order_by("-created_at", "-id")

    for other in others:
        other_members = _cached_members(other, members_cache)
        if not other_members:
            continue
        remaining_blobs = [
            b for b in remaining_blobs if other_members.get(b.relative_path) != b.size
        ]
        if not remaining_blobs:
            return []

    return remaining_blobs


class BackupCover:
    """Answers "does a verified backup include this vault file?", newest backup first, reading each once."""

    def __init__(self):
        self._pending = list(
            BackupRecord.objects.filter(status=BackupRecord.Status.OK, include_vault=True).order_by("-created_at", "-id")
        )
        self._loaded: list[tuple[BackupRecord, dict[str, int]]] = []

    def covering(self, relative_path: str, size: int) -> BackupRecord | None:
        for record, members in self._loaded:
            if members.get(relative_path) == size:
                return record
        while self._pending:
            record = self._pending.pop(0)
            members = _vault_members(record)
            if members is None:
                continue
            self._loaded.append((record, members))
            if members.get(relative_path) == size:
                return record
        return None
