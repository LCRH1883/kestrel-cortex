"""Import a file: receive → detect → commit to vault → record item, acquisition, grant, version, job.

Every new acquisition gets a review.InboxEntry: "classified" when the user chose a
proceeding at import, otherwise "unreviewed" (no grant, so invisible everywhere).

Idempotent on request_id: retrying the same upload returns the original
result and never creates a second acquisition.
"""

from dataclasses import dataclass, field
from datetime import date

from django.db import connection, transaction
from django.utils import timezone

from caseorg_core.cases.models import Proceeding

from . import scope, vault
from .detect import UnsupportedFile, detect
from .models import Acquisition, CaseEvidence, DocumentVersion, EvidenceItem, UseGrant


@dataclass
class ImportMeta:
    title: str = ""
    method: str = Acquisition.Method.OTHER
    received_from: str = ""
    received_on: date | None = None
    conditions: str = ""
    origin_proceeding: Proceeding | None = None


@dataclass
class ImportResult:
    acquisition: Acquisition
    version: DocumentVersion
    replayed: bool = False
    duplicate_of: list[str] = field(default_factory=list)
    duplicate_elsewhere: bool = False


def next_label() -> str:
    """Next free EV-NNNN. Skips labels already taken by explicitly labelled imports.

    Numbers come from the "evidence" label series (sync/labels.py), so a synced desktop can number
    offline from a reserved block without colliding. evidence_label_seq is kept in step.
    """
    from caseorg_core.sync.labels import EVIDENCE, next_number

    with connection.cursor() as cur:
        while True:
            n = next_number(EVIDENCE)
            cur.execute("SELECT setval('evidence_label_seq', %s)", [n])
            label = f"EV-{n:04d}"
            if not EvidenceItem.objects.filter(label=label).exists():
                return label


def import_file(
    *,
    user,
    stream,
    filename: str,
    proceeding: Proceeding | None,
    request_id: str,
    meta: ImportMeta | None = None,
    attach_to: EvidenceItem | None = None,
    label: str | None = None,
    synthetic: bool = False,
    batch=None,
    fallback_kind: str | None = None,
    kind: str | None = None,
    media_type: str | None = None,
    max_bytes: int | None = None,
) -> ImportResult:
    """Import one file. With a proceeding, the user's choice at import is an explicit
    decision to use it there (approved grant). Without one, it waits in the Evidence
    Inbox, visible in no proceeding. Either way an InboxEntry records its review state;
    `batch` (review.models.ImportBatch) groups files brought in together.
    If `fallback_kind` is given (e.g. Kind.OTHER), unrecognised types are stored with
    that kind and media type application/octet-stream instead of raising UnsupportedFile.
    A caller that already knows the format (chat import) passes `kind` and `media_type` and skips
    detection; `max_bytes` raises the size cap for files read from an import folder."""
    meta = meta or ImportMeta()

    replay = _replay(request_id)
    if replay:
        return replay

    temp = vault.receive(stream, max_bytes or vault.MAX_UPLOAD_BYTES)
    try:
        if kind is None:
            kind, media_type = detect(temp.path, filename)
        else:
            media_type = media_type or "application/octet-stream"
    except UnsupportedFile:
        if fallback_kind is None:
            temp.discard()
            raise
        kind, media_type = fallback_kind, "application/octet-stream"
    except Exception:
        temp.discard()
        raise

    blob, _ = vault.commit(temp, media_type)

    with transaction.atomic():
        # Re-check inside the transaction: a concurrent retry may have committed.
        replay = _replay(request_id)
        if replay:
            return replay

        # Report identical bytes, but only name items this proceeding may see.
        same_bytes = EvidenceItem.objects.filter(versions__blob=blob).distinct()
        if attach_to is not None:
            same_bytes = same_bytes.exclude(pk=attach_to.pk)
        duplicate_of = (
            sorted(scope.visible_items(proceeding).filter(pk__in=same_bytes).values_list("label", flat=True))
            if proceeding is not None
            else []
        )
        duplicate_elsewhere = same_bytes.exclude(label__in=duplicate_of).exists()

        if attach_to is not None:
            item = attach_to
        else:
            item = EvidenceItem.objects.create(
                label=label or next_label(),
                title=meta.title or title_from_filename(filename),
                is_synthetic=synthetic,
                created_by=user,
            )

        version = item.versions.filter(blob=blob).first()
        new_version = version is None
        if new_version:
            latest = item.versions.order_by("-number").first()
            version = DocumentVersion.objects.create(
                evidence_item=item,
                number=(latest.number + 1) if latest else 1,
                blob=blob,
                parent=latest,
                original_name=filename[:255],
                kind=kind,
                created_by=user,
            )

        acquisition = Acquisition.objects.create(
            evidence_item=item,
            blob=blob,
            original_filename=filename[:255],
            method=meta.method,
            received_from=meta.received_from,
            received_on=meta.received_on,
            origin_proceeding=meta.origin_proceeding,
            conditions=meta.conditions,
            request_id=request_id,
            created_by=user,
        )
        # Choosing a proceeding at import is the user's explicit decision to use it
        # there. Without one, the item waits in the Evidence Inbox, visible nowhere.
        if proceeding is not None:
            UseGrant.objects.create(
                acquisition=acquisition,
                proceeding=proceeding,
                status=UseGrant.Status.APPROVED,
                basis="Imported for this proceeding",
                reviewed_at=timezone.now(),
                reviewed_by=user,
            )
            CaseEvidence.objects.get_or_create(proceeding=proceeding, evidence_item=item)

        from caseorg_core.review.models import InboxEntry

        InboxEntry.objects.create(
            acquisition=acquisition,
            intake_status=InboxEntry.Status.CLASSIFIED if proceeding is not None else InboxEntry.Status.UNREVIEWED,
            batch=batch,
            updated_by=user,
        )
        if batch is not None:
            batch.refresh_counts()

        # Same bytes already on this item: its text is already (being) extracted.
        if new_version:
            from caseorg_core.extraction.jobs import queue_extraction

            queue_extraction(version)

    return ImportResult(
        acquisition=acquisition,
        version=version,
        duplicate_of=duplicate_of,
        duplicate_elsewhere=duplicate_elsewhere,
    )


def _replay(request_id: str) -> ImportResult | None:
    acquisition = (
        Acquisition.objects.select_related("evidence_item", "blob").filter(request_id=request_id).first()
    )
    if acquisition is None:
        return None
    version = acquisition.evidence_item.versions.get(blob=acquisition.blob)
    return ImportResult(acquisition=acquisition, version=version, replayed=True)


def title_from_filename(filename: str) -> str:
    stem = filename.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    return stem.replace("_", " ").strip()[:300] or "Untitled"
