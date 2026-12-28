"""Check every Blob row against the vault: file present, read-only, SHA-256 and size match.

    python manage.py verify_vault            human-readable report
    python manage.py verify_vault --json     machine-readable report
    python manage.py verify_vault --quiet    only problems and the summary line
    python manage.py verify_vault --quick    existence, read-only and size only (no hashing; used by upgrade)
    python manage.py verify_vault --full-drives   hash every file on connected evidence drives, not a sample

Evidence drives: each connected drive is checked too (every file present and the right size; the SHA-256 of a
sample of DRIVE_SAMPLE files, or of all of them with --full-drives). A drive that is not connected is listed
as not checked; that is not a failure.

Exits 0 when every blob is intact, 1 when any is missing, writable or mismatched.
Run after a restore (scripts/restore.sh does) and before relying on a copy of the vault.
It never modifies the vault. It reports paths and hashes only, never file content.
"""

import json
import random
import stat
import sys

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.utils import timezone

from caseorg_core.documents import volumes
from caseorg_core.documents.models import Blob, StorageVolume
from caseorg_core.documents.vault import sha256_of

MISSING = "missing"
MISMATCH = "hash_mismatch"
SIZE = "size_mismatch"
WRITABLE = "writable"
UNREADABLE = "unreadable"
NOT_A_FILE = "not_a_file"
DRIVE_SAMPLE = 200


def check_blob(blob: Blob, quick: bool = False, path=None, check_mode: bool = True) -> list[str]:
    """Problems with one blob; an empty list means intact. ``quick`` skips the SHA-256 check."""
    path = path or blob.path
    try:
        st = path.lstat()
    except FileNotFoundError:
        return [MISSING]
    except OSError:
        return [UNREADABLE]
    if not stat.S_ISREG(st.st_mode):
        return [NOT_A_FILE]
    problems = []
    if check_mode and st.st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH):
        problems.append(WRITABLE)
    if st.st_size != blob.size:
        problems.append(SIZE)
    if quick:
        return problems
    try:
        if sha256_of(path) != blob.sha256:
            problems.append(MISMATCH)
    except OSError:
        problems.append(UNREADABLE)
    return problems


def verify_volume(volume: StorageVolume, quick: bool = False, full: bool = False) -> dict:
    """Check the blobs of one evidence drive. Not connected: nothing is checked and nothing is a problem."""
    blobs = Blob.objects.filter(volume=volume).order_by("id")
    out = {"label": volume.label, "volume_id": volume.volume_id, "blobs": blobs.count(), "connected": False,
           "checked": 0, "hashed": 0, "problems": []}
    try:
        root = volumes.root_of(volume)
    except volumes.VolumeOffline:
        return out
    out["connected"] = True
    out["mount_path"] = str(root)
    ids = list(blobs.values_list("id", flat=True))
    hashed = set() if quick else set(ids if full or len(ids) <= DRIVE_SAMPLE else random.sample(ids, DRIVE_SAMPLE))
    for blob in blobs.iterator(chunk_size=500):
        out["checked"] += 1
        hash_it = blob.id in hashed
        out["hashed"] += hash_it
        # Drives are often exFAT, which has no read-only file mode, so the mode is not checked there.
        problems = check_blob(blob, quick=not hash_it, path=root / blob.relative_path, check_mode=False)
        if problems:
            out["problems"].append(
                {"blob_id": blob.id, "sha256": blob.sha256, "relative_path": blob.relative_path, "problems": problems,
                 "drive": volume.label}
            )
    if not quick:
        volume.last_verified_at = timezone.now()
        volume.last_verified_ok = not out["problems"]
        volume.save(update_fields=["last_verified_at", "last_verified_ok"])
    return out


def verify(quick: bool = False, full_drives: bool = False) -> dict:
    # The pre-migration check also runs on databases older than documents.0007.
    # All rows then belonged to the local vault. Avoid even deferred reads of volume_id.
    with connection.cursor() as cursor:
        fields = connection.introspection.get_table_description(cursor, Blob._meta.db_table)
    has_volumes = any(field.name == "volume_id" for field in fields)
    blobs = Blob.objects.order_by("id").only("id", "sha256", "size", "relative_path")
    if has_volumes:
        blobs = blobs.filter(volume__isnull=True).only("id", "sha256", "size", "relative_path", "volume")
    report = {
        "vault_dir": str(settings.VAULT_DIR),
        "mode": "quick" if quick else "full",
        "checked": 0,
        "ok": 0,
        "bytes": 0,
        "problems": [],
        "counts": {k: 0 for k in (MISSING, MISMATCH, SIZE, WRITABLE, UNREADABLE, NOT_A_FILE)},
    }
    for blob in blobs.iterator(chunk_size=500):
        report["checked"] += 1
        if not has_volumes:
            blob.volume_id = None
        problems = check_blob(blob, quick=quick)
        if problems:
            for p in problems:
                report["counts"][p] += 1
            report["problems"].append(
                {"blob_id": blob.id, "sha256": blob.sha256, "relative_path": blob.relative_path, "problems": problems}
            )
        else:
            report["ok"] += 1
            report["bytes"] += blob.size
    # Files under blobs/ that no row refers to: reported, not a failure (an
    # interrupted import can leave one; a later identical import re-adopts it).
    known = set(Blob.objects.values_list("relative_path", flat=True))
    blob_root = settings.VAULT_DIR / "blobs"
    report["unreferenced_files"] = (
        sum(
            1
            for f in blob_root.rglob("*")
            if f.is_file() and f.relative_to(settings.VAULT_DIR).as_posix() not in known
        )
        if blob_root.is_dir()
        else 0
    )
    report["drives"] = [verify_volume(v, quick=quick, full=full_drives) for v in StorageVolume.objects.all()] if has_volumes else []
    for drive in report["drives"]:
        for problem in drive["problems"]:
            for p in problem["problems"]:
                report["counts"][p] += 1
            report["problems"].append(problem)
    report["passed"] = not report["problems"]
    return report


class Command(BaseCommand):
    help = "Verify every vault blob exists, is read-only and matches its recorded SHA-256 and size."

    def add_arguments(self, parser):
        parser.add_argument("--json", action="store_true", help="Print a JSON report")
        parser.add_argument("--quiet", action="store_true", help="Only print problems and the summary")
        parser.add_argument(
            "--quick", action="store_true", help="Check existence, read-only mode and size only (no hashing)"
        )
        parser.add_argument(
            "--full-drives", action="store_true", help="Hash every file on connected evidence drives, not a sample"
        )

    def handle(self, *args, **options):
        if not settings.VAULT_DIR.is_dir():
            raise CommandError(f"Vault directory {settings.VAULT_DIR} does not exist")
        report = verify(quick=options["quick"], full_drives=options["full_drives"])
        if options["json"]:
            self.stdout.write(json.dumps(report, indent=2))
        else:
            for p in report["problems"]:
                where = f" on drive {p['drive']}" if p.get("drive") else ""
                self.stdout.write(
                    f"PROBLEM blob {p['blob_id']} {p['relative_path']}{where}: {', '.join(p['problems'])}"
                )
            for d in report["drives"]:
                if not d["connected"]:
                    self.stdout.write(f"DRIVE {d['label']}: not connected, {d['blobs']} file(s) not checked")
                elif not options["quiet"] or d["problems"]:
                    self.stdout.write(
                        f"DRIVE {d['label']}: {d['checked']} file(s) checked, {d['hashed']} hashed, "
                        f"{len(d['problems'])} problem(s)"
                    )
            counts = ", ".join(f"{k} {v}" for k, v in report["counts"].items() if v)
            line = (
                f"verify_vault: {report['checked']} blob(s) checked in {report['vault_dir']}, "
                f"{report['ok']} intact ({report['bytes']} bytes)"
                + (f"; FAILED: {counts}" if counts else "; all intact")
                + (f"; {report['unreferenced_files']} unreferenced file(s)" if report["unreferenced_files"] else "")
            )
            (self.stdout.write if report["passed"] else self.stderr.write)(line)
        if not report["passed"]:
            sys.exit(1)
