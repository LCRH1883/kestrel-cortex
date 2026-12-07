"""Local backup creation, retention pruning, and Django Q2 auto-backup scheduling."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
from datetime import datetime, timezone as dt_timezone
from pathlib import Path

from django.conf import settings
from django.utils import timezone

from caseorg_core.platform import upgrade, version
from caseorg_core.platform.models import BackupRecord, BackupSchedule

SCHEDULE_NAME = "platform-auto-backup"
SCHEDULE_FUNC = "caseorg_core.platform.backups.run_scheduled_backup"


class BackupError(Exception):
    """Raised when creating a backup archive fails."""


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


def backup_root(cfg: BackupSchedule | None = None) -> Path:
    sched = cfg or BackupSchedule.load()
    raw = (sched.backup_dir or "").strip()
    root = Path(raw) if raw else default_backup_root()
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
    roots.append(backup_root())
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


def create_backup(
    *,
    trigger: str = BackupRecord.Trigger.MANUAL,
    include_vault: bool = True,
    user=None,
) -> BackupRecord:
    """Create a self-contained .tar.gz backup (db.dump + optional vault.tar + manifest.json)."""
    root = backup_root()
    stamp = _unique_stamp()
    filename = f"cortex-case-backup-{stamp}.tar.gz"
    target = root / filename
    tmp_archive = root / f".{filename}.tmp"

    try:
        with tempfile.TemporaryDirectory(prefix="cortex-backup-") as td:
            work = Path(td)
            db_dump = work / "db.dump"

            cmd = [
                "pg_dump",
                "-Fc",
                "--no-password",
                *upgrade._pg_args(),
                "-d",
                upgrade.db_params()["dbname"],
                "-f",
                str(db_dump),
            ]
            proc = subprocess.run(
                cmd,
                env=upgrade._pg_env(),
                capture_output=True,
                text=True,
                timeout=600,
            )
            if proc.returncode != 0:
                tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-1:] or ["unknown error"]
                raise BackupError(f"pg_dump failed: {tail[0]}")

            manifest: dict = {
                "created_at": datetime.now(dt_timezone.utc).isoformat(),
                "stamp": stamp,
                "version": version.APP_VERSION,
                "edition": version.EDITION,
                "include_vault": bool(include_vault),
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

            vault_tar: Path | None = None
            if include_vault:
                blobs_dir = Path(settings.VAULT_DIR) / "blobs"
                vault_tar = work / "vault.tar"
                with tarfile.open(vault_tar, "w") as tf:
                    if blobs_dir.is_dir():
                        tf.add(blobs_dir, arcname="blobs")
                manifest["files"]["vault.tar"] = {
                    "size_bytes": vault_tar.stat().st_size,
                    "sha256": _sha256_file(vault_tar),
                }

            manifest_path = work / "manifest.json"
            manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

            with tarfile.open(tmp_archive, "w:gz") as gz:
                gz.add(db_dump, arcname="db.dump")
                if vault_tar is not None:
                    gz.add(vault_tar, arcname="vault.tar")
                gz.add(manifest_path, arcname="manifest.json")

            os.replace(tmp_archive, target)
            size_bytes = target.stat().st_size
            digest = _sha256_file(target)

        record = BackupRecord.objects.create(
            stamp=stamp,
            trigger=trigger,
            status=BackupRecord.Status.OK,
            include_vault=bool(include_vault),
            size_bytes=size_bytes,
            sha256=digest,
            filename=filename,
            directory=str(root),
            created_by=user if (user is not None and getattr(user, "is_authenticated", False)) else None,
        )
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
            include_vault=bool(include_vault),
            detail=str(exc),
            created_by=user if (user is not None and getattr(user, "is_authenticated", False)) else None,
        )
        if isinstance(exc, BackupError):
            raise
        raise BackupError(str(exc)) from exc


def prune_old_backups(retention_count: int) -> int:
    """Keep the newest ``retention_count`` completed backups; delete older archives and rows."""
    keep = max(1, int(retention_count))
    ok_ids = list(
        BackupRecord.objects.filter(status=BackupRecord.Status.OK)
        .order_by("-created_at", "-id")
        .values_list("id", flat=True)
    )
    stale_ids = ok_ids[keep:]
    if not stale_ids:
        return 0
    removed = 0
    for rec in BackupRecord.objects.filter(id__in=stale_ids):
        path = resolve_archive_path(rec)
        if path is not None:
            path.unlink(missing_ok=True)
        rec.delete()
        removed += 1
    return removed


def delete_backup(record: BackupRecord) -> None:
    path = resolve_archive_path(record)
    if path is not None:
        path.unlink(missing_ok=True)
    record.delete()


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
        include_vault=cfg.include_vault,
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
        "include_vault": cfg.include_vault,
        "backup_dir": cfg.backup_dir,
        "next_run": sched.next_run.isoformat() if (sched and sched.next_run) else None,
        "updated_at": cfg.updated_at.isoformat() if cfg.updated_at else None,
    }


def backups_overview() -> dict:
    cfg = BackupSchedule.load()
    root = backup_root(cfg)
    try:
        free_gb = round(shutil.disk_usage(root).free / 1e9, 1)
    except OSError:
        free_gb = None
    records = BackupRecord.objects.select_related("created_by").all()[:50]
    return {
        "schedule": serialize_schedule(cfg),
        "backups": [serialize_record(r) for r in records],
        "storage_dir": str(root),
        "default_storage_dir": str(default_backup_root()),
        "free_gb": free_gb,
    }
