"""Partition legacy shared vault files and multi-case shared items into isolated per-case vaults.

    python manage.py migrate_case_vaults --dry-run
    python manage.py migrate_case_vaults
    python manage.py migrate_case_vaults --remove-legacy
    python manage.py migrate_case_vaults --json

Idempotent and safe:
- Refuses to run on an installation paired for sync (a desktop with a server): each side would move its own files.
- Never overwrites an existing file in the vault; verifies SHA-256 on both source and destination.
- Splits an item several cases share into per-case copies, each with only what that case was permitted to see, its
  safeguards and (when free) the same label. An item the other case has cited, tagged or filed stays shared and is
  listed under ``kept_shared``: see ``documents.shared_split``.
- Moves/copies every Blob row's file into ``cases/<storage_key>/blobs/...`` (or ``inbox/blobs/...`` for
  staging inbox items), splitting any shared Blob row referenced by multiple cases so each case owns
  its own Blob row and file on disk.
- Keeps legacy ``VAULT_DIR/blobs/...`` files unless ``--remove-legacy`` is passed and zero Blob rows still reference
  legacy paths; even then only files verified at their new place go.
"""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Count

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import purge, shared_split, vault
from caseorg_core.documents.models import Acquisition, Blob, CaseEvidence, DocumentVersion, EvidenceItem
from caseorg_core.drafts.models import RevisionRendition, WorkingRevision
from caseorg_core.extraction.models import Rendition
from caseorg_core.platform import files


def _is_paired() -> bool:
    from caseorg_core.sync.models import Replica, SyncDevice

    return (Replica.objects.filter(role=Replica.Role.SPOKE).exists()
            or SyncDevice.objects.filter(revoked_at__isnull=True).exists())


def _system_actor():
    User = get_user_model()
    return (
        User.objects.filter(is_superuser=True, is_active=True).order_by("id").first()
        or User.objects.filter(is_staff=True, is_active=True).order_by("id").first()
        or User.objects.filter(is_active=True).order_by("id").first()
    )


def _blob_owner_cases(blob: Blob) -> list[int]:
    """Distinct proceeding IDs currently referencing ``blob`` across evidence, renditions, and drafts."""
    ids: set[int] = set()
    if blob.proceeding_id is not None:
        ids.add(blob.proceeding_id)
    for pid in DocumentVersion.objects.filter(blob=blob, evidence_item__proceeding__isnull=False).values_list(
        "evidence_item__proceeding_id", flat=True
    ):
        ids.add(pid)
    for pid in Acquisition.objects.filter(blob=blob, evidence_item__proceeding__isnull=False).values_list(
        "evidence_item__proceeding_id", flat=True
    ):
        ids.add(pid)
    for pid in Rendition.objects.filter(blob=blob, source_version__evidence_item__proceeding__isnull=False).values_list(
        "source_version__evidence_item__proceeding_id", flat=True
    ):
        ids.add(pid)
    for pid in WorkingRevision.objects.filter(blob=blob).values_list("document__proceeding_id", flat=True):
        if pid is not None:
            ids.add(pid)
    for pid in RevisionRendition.objects.filter(blob=blob).values_list("revision__document__proceeding_id", flat=True):
        if pid is not None:
            ids.add(pid)
    return sorted(ids)


def _unowned_refs(blob: Blob) -> list:
    """Rows of the Inbox (or of no case) that use ``blob``."""
    return [
        DocumentVersion.objects.filter(blob=blob, evidence_item__proceeding__isnull=True),
        Acquisition.objects.filter(blob=blob, evidence_item__proceeding__isnull=True),
        Rendition.objects.filter(blob=blob, source_version__evidence_item__proceeding__isnull=True),
        WorkingRevision.objects.filter(blob=blob, document__proceeding__isnull=True),
        RevisionRendition.objects.filter(blob=blob, revision__document__proceeding__isnull=True),
    ]


def _keep_inbox_copy(blob: Blob) -> bool:
    """An Inbox item with the same bytes as a case's file gets its own stored copy, so erasing the case can't touch
    it. ``blob`` already belongs to the case."""
    refs = _unowned_refs(blob)
    if not any(q.exists() for q in refs):
        return False
    temp = vault.receive_path(blob.path, max_bytes=max(vault.MAX_UPLOAD_BYTES, blob.size + 1))
    if temp.sha256 != blob.sha256:
        temp.discard()
        raise ValueError(f"Source blob file {blob.path} failed SHA-256 verification")
    inbox_blob, _ = vault.commit(temp, blob.media_type)
    for q in refs:
        q.update(blob=inbox_blob)
    return True


def _repoint_blob_refs(old_blob: Blob, new_blob: Blob, proceeding_id: int) -> None:
    DocumentVersion.objects.filter(blob=old_blob, evidence_item__proceeding_id=proceeding_id).update(blob=new_blob)
    Acquisition.objects.filter(blob=old_blob, evidence_item__proceeding_id=proceeding_id).update(blob=new_blob)
    Rendition.objects.filter(blob=old_blob, source_version__evidence_item__proceeding_id=proceeding_id).update(
        blob=new_blob
    )
    WorkingRevision.objects.filter(blob=old_blob, document__proceeding_id=proceeding_id).update(blob=new_blob)
    RevisionRendition.objects.filter(blob=old_blob, revision__document__proceeding_id=proceeding_id).update(
        blob=new_blob
    )


def _copy_verified(src: Path, dst: Path, sha256: str) -> None:
    if dst.exists():
        if vault.sha256_of(dst) != sha256:
            raise ValueError(f"Destination file {dst} exists with mismatched SHA-256")
        return
    if not src.exists():
        raise FileNotFoundError(f"Source blob file missing: {src}")
    if vault.sha256_of(src) != sha256:
        raise ValueError(f"Source blob file {src} failed SHA-256 verification")
    tmp = vault.tmp_dir() / f"migrate-{uuid.uuid4().hex}.part"
    try:
        with open(src, "rb") as fin, open(tmp, "wb") as fout:
            while chunk := fin.read(vault.CHUNK):
                fout.write(chunk)
            fout.flush()
            os.fsync(fout.fileno())
        if vault.sha256_of(tmp) != sha256:
            raise ValueError(f"Copied file failed SHA-256 verification for {sha256[:12]}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        files.store(tmp, dst)
    finally:
        tmp.unlink(missing_ok=True)


def _remove_legacy_files(legacy_dir: Path, report: dict) -> None:
    """Delete old shared files that are proven to be stored at their new place. A file no record knows, or whose new
    copy is missing or damaged, is kept and counted: it may be the only copy."""
    for path in sorted(p for p in legacy_dir.rglob("*") if p.is_file()):
        copies = Blob.objects.filter(sha256=path.name, volume__isnull=True)
        if path.is_symlink() or not copies or not all(vault.verify(b) for b in copies):
            report["legacy_files_kept"] += 1
            continue
        os.chmod(path, 0o600)
        path.unlink()
        report["legacy_files_removed"] += 1
    for folder in sorted((d for d in legacy_dir.rglob("*") if d.is_dir()), reverse=True):
        if not any(folder.iterdir()):
            folder.rmdir()
    if not any(legacy_dir.iterdir()):
        legacy_dir.rmdir()


def run_migration(*, dry_run: bool = False, remove_legacy: bool = False) -> dict:
    """Partition shared items and legacy vault blobs into per-case directories. Returns a report dict."""
    report: dict = {
        "dry_run": dry_run,
        "shared_items_split": 0,
        "items_backfilled": 0,
        "blobs_split": 0,
        "blobs_migrated": 0,
        "blobs_already_partitioned": 0,
        "legacy_files_removed": 0,
        "legacy_files_kept": 0,
        "renumbered": [],
        "kept_shared": [],
        "errors": [],
    }
    actor = _system_actor()

    # 1. Give each item used in exactly one case that case as its owner.
    for item in EvidenceItem.objects.filter(proceeding__isnull=True).annotate(
        n=Count("cases__proceeding_id", distinct=True)
    ).filter(n=1):
        report["items_backfilled"] += 1
        if not dry_run:
            item.proceeding = CaseEvidence.objects.filter(evidence_item=item).select_related("proceeding").first().proceeding
            item.save(update_fields=["proceeding"])

    # 2. Split items several cases share, where the other case loses nothing by it.
    shared = shared_split.split_shared_items(actor, dry_run=dry_run)
    report["shared_items_split"] = shared["split"]
    report["renumbered"] = shared["renumbered"]
    report["kept_shared"] = shared["kept_shared"]
    report["errors"] += shared["errors"]

    # 3. Partition every Blob row into its case (or inbox) directory.
    proceedings = {p.pk: p for p in Proceeding.all_objects.all()}  # a case in the Trash keeps its files too
    for blob in Blob.objects.select_related("proceeding", "volume").order_by("id"):
        if blob.volume_id is not None:
            # External evidence drives stay untouched unless explicitly moved via StorageVolume tools.
            report["blobs_already_partitioned"] += 1
            continue
        owner_ids = _blob_owner_cases(blob)
        primary_proc = proceedings.get(owner_ids[0]) if owner_ids else None
        secondary_ids = owner_ids[1:] if len(owner_ids) > 1 else []
        expected_rel = vault.blob_relative_path(blob.sha256, primary_proc)

        inbox_too = primary_proc is not None and any(q.exists() for q in _unowned_refs(blob))
        if not secondary_ids and not inbox_too and blob.relative_path == expected_rel and blob.proceeding_id == (
            primary_proc.pk if primary_proc else None
        ):
            report["blobs_already_partitioned"] += 1
            continue

        if dry_run:
            report["blobs_split"] += len(secondary_ids) + inbox_too
            if blob.relative_path != expected_rel or blob.proceeding_id != (primary_proc.pk if primary_proc else None):
                report["blobs_migrated"] += 1
            continue

        try:
            with transaction.atomic():
                for sec_id in secondary_ids:
                    sec_proc = proceedings.get(sec_id)
                    if sec_proc is None:
                        continue
                    sec_blob, _ = vault.copy_blob_to_case(blob, sec_proc)
                    _repoint_blob_refs(blob, sec_blob, sec_id)
                    report["blobs_split"] += 1

                # Re-point primary if another Blob already exists for (primary_proc, sha256)
                existing_target = (
                    Blob.objects.filter(proceeding=primary_proc, sha256=blob.sha256)
                    .exclude(pk=blob.pk)
                    .first()
                )
                if existing_target is not None and primary_proc is not None:
                    _repoint_blob_refs(blob, existing_target, primary_proc.pk)
                    if _keep_inbox_copy(blob):
                        report["blobs_split"] += 1
                    if not purge.still_referenced(Blob, blob.pk):
                        blob.delete()
                    report["blobs_migrated"] += 1
                    continue

                dst_path = Path(settings.VAULT_DIR) / expected_rel
                _copy_verified(blob.path, dst_path, blob.sha256)
                blob.proceeding = primary_proc
                blob.relative_path = expected_rel
                blob.save(update_fields=["proceeding", "relative_path"])
                if primary_proc is not None and _keep_inbox_copy(blob):
                    report["blobs_split"] += 1
                report["blobs_migrated"] += 1
        except Exception as exc:  # noqa: BLE001
            report["errors"].append({"blob_id": blob.pk, "sha256": blob.sha256, "error": str(exc)})

    # 4. Optionally clean legacy VAULT_DIR/blobs/ once zero DB rows reference it.
    if remove_legacy and not dry_run and not report["errors"]:
        still_legacy = Blob.objects.filter(relative_path__startswith="blobs/").exists()
        legacy_dir = Path(settings.VAULT_DIR) / "blobs"
        if not still_legacy and legacy_dir.is_dir():
            _remove_legacy_files(legacy_dir, report)

    return report


class Command(BaseCommand):
    help = "Partition legacy vault files and multi-case shared items into per-case vault directories."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report what would be migrated without modifying files or database rows.",
        )
        parser.add_argument(
            "--remove-legacy",
            action="store_true",
            help="Remove VAULT_DIR/blobs/ after verifying every Blob row has migrated to case/inbox paths.",
        )
        parser.add_argument(
            "--json",
            action="store_true",
            dest="as_json",
            help="Print the report as JSON.",
        )

    def handle(self, *args, **options):
        if not options["dry_run"] and _is_paired():
            raise CommandError(
                "This installation syncs with another one. Moving stored files here would make the two disagree, so "
                "nothing was changed. The old storage layout keeps working; --dry-run shows what would move."
            )
        report = run_migration(
            dry_run=bool(options["dry_run"]),
            remove_legacy=bool(options["remove_legacy"]),
        )
        if options["as_json"]:
            self.stdout.write(json.dumps(report, indent=2))
        else:
            prefix = "[DRY RUN] " if report["dry_run"] else ""
            self.stdout.write(
                f"{prefix}migrate_case_vaults: "
                f"shared_items_split={report['shared_items_split']}, "
                f"items_backfilled={report['items_backfilled']}, "
                f"blobs_split={report['blobs_split']}, "
                f"blobs_migrated={report['blobs_migrated']}, "
                f"blobs_already_partitioned={report['blobs_already_partitioned']}, "
                f"legacy_files_removed={report['legacy_files_removed']}, "
                f"legacy_files_kept={report['legacy_files_kept']}, "
                f"kept_shared={len(report['kept_shared'])}, "
                f"errors={len(report['errors'])}"
            )
            for row in report["renumbered"]:
                self.stdout.write(f"  {row['case']}: {row['from']} is now {row['to']}")
            for row in report["kept_shared"]:
                self.stdout.write(
                    f"  STILL SHARED {row['label']} ({row['owner']}, also in {row['case']}): {', '.join(row['why'])}")
            for err in report["errors"]:
                what = f"blob {err['blob_id']} ({err['sha256'][:12]})" if "blob_id" in err else (
                    f"{', '.join(err['labels'])} in {err['case']}")
                self.stderr.write(f"  ERROR {what}: {err['error']}")
