"""Check every Blob row against the vault: file present, read-only, SHA-256 and size match.

    python manage.py verify_vault            human-readable report
    python manage.py verify_vault --json     machine-readable report
    python manage.py verify_vault --quiet    only problems and the summary line
    python manage.py verify_vault --quick    existence, read-only and size only (no hashing; used by upgrade)

Exits 0 when every blob is intact, 1 when any is missing, writable or mismatched.
Run after a restore (deploy/restore.sh does) and before relying on a copy of the vault.
It never modifies the vault. It reports paths and hashes only, never file content.
"""

import json
import stat
import sys

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from caseorg_core.documents.models import Blob
from caseorg_core.documents.vault import sha256_of

MISSING = "missing"
MISMATCH = "hash_mismatch"
SIZE = "size_mismatch"
WRITABLE = "writable"
UNREADABLE = "unreadable"
NOT_A_FILE = "not_a_file"


def check_blob(blob: Blob, quick: bool = False) -> list[str]:
    """Problems with one blob; an empty list means intact. ``quick`` skips the SHA-256 check."""
    path = blob.path
    try:
        st = path.lstat()
    except FileNotFoundError:
        return [MISSING]
    except OSError:
        return [UNREADABLE]
    if not stat.S_ISREG(st.st_mode):
        return [NOT_A_FILE]
    problems = []
    if st.st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH):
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


def verify(quick: bool = False) -> dict:
    blobs = Blob.objects.order_by("id").only("id", "sha256", "size", "relative_path")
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
            if f.is_file() and str(f.relative_to(settings.VAULT_DIR)) not in known
        )
        if blob_root.is_dir()
        else 0
    )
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

    def handle(self, *args, **options):
        if not settings.VAULT_DIR.is_dir():
            raise CommandError(f"Vault directory {settings.VAULT_DIR} does not exist")
        report = verify(quick=options["quick"])
        if options["json"]:
            self.stdout.write(json.dumps(report, indent=2))
        else:
            for p in report["problems"]:
                self.stdout.write(f"PROBLEM blob {p['blob_id']} {p['relative_path']}: {', '.join(p['problems'])}")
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
