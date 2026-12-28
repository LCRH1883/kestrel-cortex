"""Local backup creation, retention pruning, and Django Q2 auto-backup scheduling."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tarfile
import tempfile
from datetime import datetime, timezone as dt_timezone
from pathlib import Path

from django.conf import settings
from django.utils import timezone

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.platform import files, processes, tools, upgrade, version
from caseorg_core.platform.models import BackupRecord, BackupSchedule

SCHEDULE_NAME = "platform-auto-backup"
SCHEDULE_FUNC = "caseorg_core.platform.backups.run_scheduled_backup"


class BackupError(Exception):
    """Raised when creating a backup archive fails."""


class BackupProtectedError(BackupError):
    """Raised when deleting a backup would leave drive files with no verified backup copy."""

    def __init__(self, uncovered_count: int, drives: list[str]):
        self.uncovered_count = uncovered_count
        self.drives = drives
        drive_list = ", ".join(f'"{d}"' for d in drives)
        noun = "file" if uncovered_count == 1 else "files"
        drive_noun = "drive" if len(drives) == 1 else "drives"
        super().__init__(
            f"Deleting this backup would leave {uncovered_count} {noun} on {drive_noun} {drive_list} "
            f"with no verified backup copy (the drive would become the only copy)."
        )


def default_backup_root() -> Path:
    configured = getattr(settings, "BACKUP_DIR", None)
    return Path(configured) if configured else (Path(settings.VAULT_DIR) / "_backups")


def validate_backup_dir(raw_path: str) -> Path:
    """Validate a custom backup directory is an absolute path that can be created and written to."""
    p = Path(raw_path)
    if not p.is_absolute():
        raise BackupError("Backup folder must be an absolute path (for example /backups or /Volumes/Disk/backups).")
    try:
        p.mkdir(parents=True, exist_ok=True)
        probe = p / ".cortex-write-probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        raise BackupError(f"Backup folder is not writable ({p}): {exc.strerror or exc}.") from exc
    return p


def configured_root(cfg: BackupSchedule | None = None) -> Path:
    """The backup folder chosen in Settings (or the default), without creating it: it may be on a drive that is
    not plugged in."""
    sched = cfg or BackupSchedule.load()
    raw = (sched.backup_dir or "").strip()
    return Path(raw) if raw else default_backup_root()


def backup_root(cfg: BackupSchedule | None = None) -> Path:
    """The backup folder, created if needed (for writing a backup)."""
    root = configured_root(cfg)
    root.mkdir(parents=True, exist_ok=True)
    return root


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _unique_stamp() -> str:
    base = datetime.now(dt_timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    stamp = base
    n = 1
    while BackupRecord.objects.filter(stamp=stamp).exists():
        stamp = f"{base}-{n}"
        n += 1
    return stamp


def resolve_archive_path(record: BackupRecord) -> Path | None:
    """Return the archive Path inside its recorded/configured backup dir, or None if missing/unsafe."""
    if not record.filename:
        return None
    name = Path(record.filename).name
    roots: list[Path] = []
    if record.directory:
        roots.append(Path(record.directory))
    roots.append(configured_root())
    roots.append(default_backup_root())
    for r in roots:
        try:
            resolved_root = r.resolve()
            candidate = (resolved_root / name).resolve()
        except OSError:
            continue
        if candidate.parent == resolved_root and candidate.is_file():
            return candidate
    return None


def _archive_blobs_dir(tf: tarfile.TarFile, blobs_dir: Path, seen: set[str], *, prefix: str = "blobs") -> int:
    """Add every regular file under ``blobs_dir`` into ``tf`` under ``prefix/...``, skipping duplicates."""
    if not blobs_dir.is_dir():
        return 0
    added = 0
    for entry in sorted(blobs_dir.rglob("*")):
        if entry.is_symlink() or not entry.is_file():
            continue
        arcname = f"{prefix}/{entry.relative_to(blobs_dir).as_posix()}"
        if arcname in seen:
            continue
        tf.add(entry, arcname=arcname, recursive=False)
        seen.add(arcname)
        added += 1
    return added


def _archive_vault_root(tf: tarfile.TarFile, root: Path, seen: set[str]) -> int:
    """Archive legacy ``blobs/``, ``inbox/blobs/``, and per-case ``cases/<storage_key>/blobs/``."""
    added = 0
    added += _archive_blobs_dir(tf, root / "blobs", seen, prefix="blobs")
    added += _archive_blobs_dir(tf, root / "inbox" / "blobs", seen, prefix="inbox/blobs")
    cases_dir = root / "cases"
    if cases_dir.is_dir():
        for case_dir in sorted(cases_dir.iterdir()):
            if case_dir.is_symlink() or not case_dir.is_dir():
                continue
            added += _archive_blobs_dir(
                tf, case_dir / "blobs", seen, prefix=f"cases/{case_dir.name}/blobs"
            )
    return added


def _offline_drives_warning(offline_drives: list[dict]) -> str:
    with_files = [d for d in offline_drives if d.get("blob_count", 0) > 0]
    if not with_files:
        return ""
    parts = [
        f'{d["label"]} ({d["blob_count"]} {"file" if d["blob_count"] == 1 else "files"})'
        for d in with_files
    ]
    noun = "Drive" if len(with_files) == 1 else "Drives"
    return f"{noun} not connected during backup (files not copied): {', '.join(parts)}."


def _dump_database(db_dump: Path) -> None:
    export_socket = os.environ.get("BACKUP_EXPORT_SOCKET")
    if export_socket:
        from caseorg_core.platform.backup_export import receive

        try:
            receive(export_socket, db_dump, upgrade.db_params()["dbname"])
        except (OSError, ValueError) as exc:
            raise BackupError(f"Database backup service failed: {exc}") from exc
        return

    try:
        pg_dump = tools.require("pg_dump")
    except tools.ToolMissing as exc:
        raise BackupError(f"Cannot back up the database: {exc}") from exc
    cmd = [
        pg_dump,
        "-Fc",
        "--no-password",
        *upgrade._pg_args(),
        "-d",
        upgrade.db_params()["dbname"],
        "-f",
        str(db_dump),
    ]
    proc = processes.run(
        cmd,
        env=upgrade._pg_env(),
        capture_output=True,
        text=True,
        timeout=600,
    )
    if proc.returncode != 0:
        lines = (proc.stderr or proc.stdout or "").strip().splitlines()
        if "row-level security" in proc.stderr:
            raise BackupError("Database role cannot export all rows. Check the production backup service.")
        raise BackupError(f"pg_dump failed: {lines[0] if lines else 'unknown error'}")


def _count_records(db_dump: Path) -> dict[str, int]:
    """Read the new dump back and count its records, so a restore can be compared with it."""
    from caseorg_core.platform import backup_check

    try:
        return backup_check.dump_facts(db_dump)["counts"]
    except tools.ToolMissing as exc:
        raise BackupError(f"Cannot check the database copy: {exc}") from exc
    except backup_check.NotGood as exc:
        raise BackupError("The database copy could not be read back, so no backup was kept. Try again.") from exc


def create_backup(
    *,
    trigger: str = BackupRecord.Trigger.MANUAL,
    include_vault: bool = True,
    user=None,
    output_dir: Path | str | None = None,
) -> BackupRecord:
    """Create a self-contained .tar.gz backup (db.dump + vault.tar with vault & connected drives + manifest.json)."""
    from caseorg_core.documents import volumes
    from caseorg_core.documents.models import Blob

    # Keep the include_vault keyword for older callers. Backups always include all evidence.
    root = validate_backup_dir(str(Path(output_dir).resolve())) if output_dir else backup_root()
    stamp = _unique_stamp()
    filename = f"cortex-case-backup-{stamp}.tar.gz"
    target = root / filename
    tmp_archive = root / f".{filename}.tmp"

    try:
        with tempfile.TemporaryDirectory(prefix="cortex-backup-") as td:
            work = Path(td)
            db_dump = work / "db.dump"

            _dump_database(db_dump)

            manifest: dict = {
                "created_at": datetime.now(dt_timezone.utc).isoformat(),
                "stamp": stamp,
                "version": version.APP_VERSION,
                "edition": version.EDITION,
                "include_vault": True,
                "files": {
                    "db.dump": {
                        "size_bytes": db_dump.stat().st_size,
                        "sha256": _sha256_file(db_dump),
                    }
                },
            }
            try:
                manifest["schema"] = version.schema_state()["fingerprint"]
            except Exception:  # noqa: BLE001
                manifest["schema"] = None
            manifest["row_counts"] = _count_records(db_dump)

            included_drives: list[dict] = []
            offline_drives: list[dict] = []
            seen_members: set[str] = set()

            # Rediscover any connected drive whose mount path changed before archiving.
            detected_volumes = sorted(volumes.find_volumes(), key=lambda v: v.label)

            vault_tar = work / "vault.tar"
            with tarfile.open(vault_tar, "w") as tf:
                _archive_vault_root(tf, Path(settings.VAULT_DIR), seen_members)
                for vol in detected_volumes:
                    try:
                        vol_root = volumes.root_of(vol)
                    except volumes.VolumeOffline:
                        offline_drives.append(
                            {
                                "label": vol.label,
                                "volume_id": vol.volume_id,
                                "blob_count": Blob.objects.filter(volume=vol).count(),
                            }
                        )
                        continue
                    count = _archive_vault_root(tf, vol_root, seen_members)
                    included_drives.append(
                        {
                            "label": vol.label,
                            "volume_id": vol.volume_id,
                            "blob_files": count,
                        }
                    )

            manifest["files"]["vault.tar"] = {
                "size_bytes": vault_tar.stat().st_size,
                "sha256": _sha256_file(vault_tar),
            }
            manifest["drives"] = {
                "included": included_drives,
                "offline": offline_drives,
            }

            manifest_path = work / "manifest.json"
            manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

            with tarfile.open(tmp_archive, "w:gz") as gz:
                gz.add(db_dump, arcname="db.dump")
                gz.add(vault_tar, arcname="vault.tar")
                gz.add(manifest_path, arcname="manifest.json")

            files.replace(tmp_archive, target)
            size_bytes = target.stat().st_size
            digest = _sha256_file(target)

        warning = _offline_drives_warning(offline_drives)
        record = BackupRecord.objects.create(
            stamp=stamp,
            trigger=trigger,
            status=BackupRecord.Status.OK,
            include_vault=True,
            size_bytes=size_bytes,
            sha256=digest,
            filename=filename,
            directory=str(root),
            detail=warning,
            created_by=user if (user is not None and getattr(user, "is_authenticated", False)) else None,
        )
        audit.record(user, actions.BACKUP_MADE, target=("backup", record.id, filename),
                     detail={"trigger": trigger, "size_bytes": size_bytes, "offline_drives": len(offline_drives)})
        cfg = BackupSchedule.load()
        prune_old_backups(cfg.retention_count)
        return record
    except Exception as exc:  # noqa: BLE001
        if tmp_archive.exists():
            tmp_archive.unlink(missing_ok=True)
        record = BackupRecord.objects.create(
            stamp=stamp,
            trigger=trigger,
            status=BackupRecord.Status.FAILED,
            include_vault=True,
            detail=str(exc),
            created_by=user if (user is not None and getattr(user, "is_authenticated", False)) else None,
        )
        audit.record(user, actions.BACKUP_FAILED, target=("backup", record.id, stamp),
                     detail={"trigger": trigger, "error": str(exc)[:200]})
        if isinstance(exc, BackupError):
            raise
        raise BackupError(str(exc)) from exc


def prune_old_backups(retention_count: int) -> int:
    """Keep the newest ``retention_count`` completed backups; delete older archives and rows.

    Never prunes a backup that is the sole remaining verified backup covering files on an
    evidence drive (for example when that drive was offline during newer backups), one made before a restore
    (the way to undo it), or the one a restore is planned from.
    """
    from caseorg_core.platform import restore_work
    from caseorg_core.platform.backup_index import sole_covered_drive_blobs

    keep = max(1, min(2, int(retention_count)))
    ok_records = list(
        BackupRecord.objects.filter(status=BackupRecord.Status.OK)
        .exclude(trigger=BackupRecord.Trigger.BEFORE_RESTORE).order_by("-created_at", "-id")
    )
    in_use = restore_work.backup_in_use()
    # Oldest first, so newer covering backups are preferred.
    candidates = [r for r in reversed(ok_records[keep:]) if r.stamp != in_use]
    if not candidates:
        return 0
    removed = 0
    removed_ids: set[int] = set()
    members_cache: dict[int, dict[str, int] | None] = {}
    for rec in candidates:
        if sole_covered_drive_blobs(rec, exclude_ids=removed_ids, members_cache=members_cache):
            continue
        path = resolve_archive_path(rec)
        if path is not None:
            path.unlink(missing_ok=True)
        removed_ids.add(rec.id)
        rec.delete()
        removed += 1
    return removed


def delete_backup(record: BackupRecord, *, force: bool = False, user=None) -> None:
    if not force:
        from caseorg_core.platform.backup_index import sole_covered_drive_blobs

        uncovered = sole_covered_drive_blobs(record)
        if uncovered:
            drives = sorted({b.volume.label for b in uncovered if b.volume_id})
            raise BackupProtectedError(len(uncovered), drives)
    path = resolve_archive_path(record)
    if path is not None:
        path.unlink(missing_ok=True)
    audit.record(user, actions.BACKUP_DELETED, target=("backup", record.id, record.filename),
                 detail={"forced": force})
    record.delete()


def check_backup(record: BackupRecord, *, user=None) -> dict:
    """Read one saved backup from start to end and say whether it is good. Nothing is changed (``backup_check``)."""
    from caseorg_core.platform import backup_check

    path = resolve_archive_path(record)
    try:
        if record.status != BackupRecord.Status.OK:
            raise backup_check.NotGood("failed", "This backup failed when it was made. There is nothing to check.")
        if path is None:
            raise backup_check.NotGood("missing", "The backup file is no longer on the disk.")
        result = {"ok": True, "problem": None, "part": "", "detail": "", **backup_check.check_archive(path, record.sha256)}
    except tools.ToolMissing as exc:
        result = {"ok": False, "problem": "tool", "part": "", "detail": f"Cannot check the database part: {exc}"}
    except backup_check.NotGood as exc:
        result = {"ok": False, "problem": exc.code, "part": exc.part, "detail": str(exc)}
    audit.record(user, actions.BACKUP_CHECKED, target=("backup", record.id, record.filename),
                 detail={"ok": result["ok"], "problem": result["problem"]})
    return result


def sync_django_q_schedule(cfg: BackupSchedule) -> None:
    """Keep the Django Q2 Schedule row aligned with BackupSchedule."""
    from django_q.models import Schedule

    if not cfg.enabled:
        Schedule.objects.filter(name=SCHEDULE_NAME).delete()
        return

    if cfg.frequency == BackupSchedule.Frequency.EVERY_6_HOURS:
        sched_type = Schedule.MINUTES
        minutes = 360
    elif cfg.frequency == BackupSchedule.Frequency.WEEKLY:
        sched_type = Schedule.WEEKLY
        minutes = None
    else:
        sched_type = Schedule.DAILY
        minutes = None

    Schedule.objects.update_or_create(
        name=SCHEDULE_NAME,
        defaults={
            "func": SCHEDULE_FUNC,
            "schedule_type": sched_type,
            "minutes": minutes,
            "repeats": -1,
            "next_run": timezone.now(),
        },
    )


def run_scheduled_backup() -> str:
    """Entry point invoked by the Django Q2 worker on schedule."""
    cfg = BackupSchedule.load()
    if not cfg.enabled:
        return "skipped: auto-backups disabled"
    rec = create_backup(
        trigger=BackupRecord.Trigger.SCHEDULED,
        include_vault=True,
    )
    return f"ok: {rec.filename} ({rec.size_bytes} bytes)"


def serialize_record(rec: BackupRecord) -> dict:
    path = resolve_archive_path(rec)
    return {
        "id": rec.id,
        "stamp": rec.stamp,
        "trigger": rec.trigger,
        "status": rec.status,
        "include_vault": rec.include_vault,
        "size_bytes": rec.size_bytes,
        "sha256": rec.sha256,
        "filename": rec.filename,
        "detail": rec.detail,
        "available": path is not None,
        "created_at": rec.created_at.isoformat(),
        "created_by": rec.created_by.get_username() if rec.created_by else None,
    }


def serialize_schedule(cfg: BackupSchedule) -> dict:
    from django_q.models import Schedule

    sched = Schedule.objects.filter(name=SCHEDULE_NAME).first()
    return {
        "enabled": cfg.enabled,
        "frequency": cfg.frequency,
        "retention_count": cfg.retention_count,
        "include_vault": True,
        "backup_dir": cfg.backup_dir,
        "next_run": sched.next_run.isoformat() if (sched and sched.next_run) else None,
        "updated_at": cfg.updated_at.isoformat() if cfg.updated_at else None,
    }


def backups_overview() -> dict:
    from django.db.models import Count, Sum
    from caseorg_core.documents import volumes
    from caseorg_core.documents.models import Blob, StorageVolume

    cfg = BackupSchedule.load()
    root = configured_root(cfg)  # only looked at: a drive that is not plugged in must not break Settings
    try:
        free_gb = round(shutil.disk_usage(root).free / 1e9, 1)
    except OSError:
        free_gb = None
    try:
        available = root.is_dir()
    except OSError:
        available = False
    records = BackupRecord.objects.select_related("created_by").all()[:50]
    drives_summary = []
    for vol in StorageVolume.objects.all().order_by("label"):
        volumes.refresh(vol)
        stats = Blob.objects.filter(volume=vol).aggregate(n=Count("id"), size=Sum("size"))
        drives_summary.append(
            {
                "id": vol.id,
                "label": vol.label,
                "status": vol.status,
                "status_label": vol.get_status_display(),
                "blob_count": stats["n"],
                "blob_bytes": stats["size"] or 0,
            }
        )
    return {
        "schedule": serialize_schedule(cfg),
        "backups": [serialize_record(r) for r in records],
        "drives": drives_summary,
        "storage_dir": str(root),
        "storage_dir_available": available,
        "default_storage_dir": str(default_backup_root()),
        "free_gb": free_gb,
    }


def restore_backup(
    source: Path | str,
    *,
    yes: bool = False,
    force: bool = False,
    user=None,
) -> dict:
    """Verify and optionally restore a backup archive (.tar.gz) or backup directory."""
    from caseorg_core.platform.restore import restore_backup as _restore_backup

    return _restore_backup(source, yes=yes, force=force, user=user)
