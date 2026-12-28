"""Import a file: receive → detect → commit to vault → record item, acquisition, grant, version, job.

Every new acquisition gets a review.InboxEntry: "classified" when the user chose a
proceeding at import, otherwise "unreviewed" (no grant, so invisible everywhere).

Idempotent on request_id: retrying the same upload returns the original
result and never creates a second acquisition.
"""

from dataclasses import dataclass, field
from datetime import date

from django.db import transaction
from django.utils import timezone

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.cases.models import Proceeding
from caseorg_core.platform import document_intelligence

from . import numbering, scope, shared_items, vault
from .detect import UnsupportedFile, detect
from .models import Acquisition, Blob, CaseEvidence, DocumentVersion, EvidenceItem, UseGrant, UseGrantChange
from .reading import is_sheet_format


class DuplicateEvidence(Exception):
    """A checked import found the same bytes already available in this case."""

    def __init__(self, labels: list[str]):
        self.labels = labels
        super().__init__("This file is already in this case's evidence.")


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
    unchanged: bool = False
    duplicate_of: list[str] = field(default_factory=list)
    duplicate_elsewhere: bool = False


def next_label(area: str = "", *, proceeding: Proceeding | None = None) -> str:
    """Next free label of a numbered kind ("" = evidence, EV-NNNN), scoped per case. See documents.numbering."""
    from . import numbering

    return numbering.next_label(area, proceeding=proceeding)


CORRESPONDENCE = "correspondence"
# Emails and mailboxes are correspondence (COR-), never evidence, whichever import brings them in.
MAIL_AREAS = {DocumentVersion.Kind.EMAIL: CORRESPONDENCE, DocumentVersion.Kind.MAILBOX: CORRESPONDENCE}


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
    area: str = "",
    area_by_kind: dict[str, str] | None = None,
    check_duplicate: bool = False,
    replace_file: bool = False,
) -> ImportResult:
    """Import one file. With a proceeding, the user's choice at import is an explicit
    decision to use it there (approved grant). Without one, it waits in the Evidence
    Inbox, visible in no proceeding. Either way an InboxEntry records its review state;
    `batch` (review.models.ImportBatch) groups files brought in together.
    If `fallback_kind` is given (e.g. Kind.OTHER), unrecognised types are stored with
    that kind and media type application/octet-stream instead of raising UnsupportedFile.
    A caller that already knows the format (chat import) passes `kind` and `media_type` and skips
    detection; `max_bytes` raises the size cap for files read from an import folder.
    `area` files a new item as another numbered kind than evidence (e.g. "court_documents": CD-0001) and places it
    there in the proceeding. `area_by_kind` picks the area from the detected kind instead (mail import: an email is
    correspondence, COR-0001; any other file keeps `area`)."""
    meta = meta or ImportMeta()

    replay = _replay(request_id)
    if replay:
        return replay

    temp = vault.receive(stream, max_bytes or vault.MAX_UPLOAD_BYTES, proceeding=proceeding)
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

    stored_only = is_sheet_format(kind, media_type) and not document_intelligence.enabled(
        document_intelligence.Feature.SPREADSHEET_IMPORT,
    )
    if stored_only:
        if fallback_kind is None:
            temp.discard()
            raise UnsupportedFile("New spreadsheet imports are disabled on this installation.")
        # Preserve container attachments and their provenance without scheduling a spreadsheet reading.
        kind = DocumentVersion.Kind.OTHER

    if area_by_kind and kind in area_by_kind:
        area = area_by_kind[kind]

    vault_proceeding = proceeding if proceeding is not None else (
        attach_to.proceeding if attach_to is not None else None
    )
    blob, _ = vault.commit(temp, media_type, proceeding=vault_proceeding)

    with transaction.atomic():
        checking = check_duplicate and proceeding is not None and not area and attach_to is None
        if checking:
            # Two simultaneous checked uploads of the same file must not both see an empty list.
            Blob.objects.select_for_update().get(pk=blob.pk)
        if attach_to is not None:
            # Serialise version numbering and identical replacements of the same item.
            attach_to = EvidenceItem.objects.select_for_update().get(pk=attach_to.pk)
            if (
                attach_to.proceeding_id is not None
                and proceeding is not None
                and attach_to.proceeding_id != proceeding.pk
            ):
                raise ValueError(
                    "Cannot attach a file to an evidence item owned by another case; send a copy instead."
                )
            if replace_file:
                scope.require_item(proceeding, attach_to)
        # Re-check inside the transaction: a concurrent retry may have committed.
        replay = _replay(request_id)
        if replay:
            return replay

        # Only name matches in this area with permission for these exact bytes.
        # A grant on a different version of the item is insufficient.
        same_bytes = EvidenceItem.objects.filter(versions__blob__sha256=blob.sha256).distinct()
        if attach_to is not None:
            same_bytes = same_bytes.exclude(pk=attach_to.pk)
        duplicate_of, named = [], [attach_to] if attach_to is not None else []
        if proceeding is not None:
            visible = scope.visible_acquisitions(proceeding).filter(blob__sha256=blob.sha256)
            if replace_file and attach_to is not None:
                # Replacing differs from recording another source for the same bytes.
                existing = visible.filter(evidence_item=attach_to).first()
                if existing is not None:
                    return ImportResult(
                        acquisition=existing, version=attach_to.versions.filter(blob__sha256=blob.sha256).first(), unchanged=True,
                    )
            matches = same_bytes.filter(
                area=attach_to.area if attach_to is not None else area,
                pk__in=visible.values("evidence_item_id"),
            )
            named += matches
            duplicate_of = sorted(match.label for match in matches)
            if checking and duplicate_of:
                raise DuplicateEvidence(duplicate_of)
        duplicate_elsewhere = shared_items.held_elsewhere(user, blob.sha256, besides=named)

        if attach_to is not None:
            item = attach_to
        else:
            item = EvidenceItem.objects.create(
                proceeding=proceeding,
                label=label or next_label(area if numbering.is_numbered(area) else "", proceeding=proceeding),
                title=meta.title or title_from_filename(filename),
                is_synthetic=synthetic,
                area=area if numbering.is_numbered(area) else "",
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
            link = approve_here(acquisition, proceeding, user)
            if area and attach_to is None and link.placed_in != area:
                link.placed_in = area
                link.save(update_fields=["placed_in"])

        from caseorg_core.review.models import InboxEntry

        InboxEntry.objects.create(
            acquisition=acquisition,
            intake_status=InboxEntry.Status.CLASSIFIED if proceeding is not None else InboxEntry.Status.UNREVIEWED,
            batch=batch,
            updated_by=user,
        )
        if batch is not None:
            batch.refresh_counts()
        audit.record(
            user, actions.EVIDENCE_IMPORTED, target=item, proceeding=proceeding,
            detail={"version": version.number, "kind": kind, "filename": filename[:255], "method": meta.method,
                    "acquisition": acquisition.id, "attached_to_existing": attach_to is not None,
                    "batch": getattr(batch, "id", None), "synthetic": synthetic},
        )

        # Same bytes already on this item: its text is already (being) extracted.
        if new_version:
            from caseorg_core.extraction.jobs import queue_extraction

            queue_extraction(version, stored_only=stored_only)

    return ImportResult(
        acquisition=acquisition,
        version=version,
        duplicate_of=duplicate_of,
        duplicate_elsewhere=duplicate_elsewhere,
    )


def duplicates_in_case(user, proceeding: Proceeding, item: EvidenceItem) -> list[str]:
    """Import's ``duplicate_of`` for an existing item: other items of its kind in this case holding its bytes.

    Separate acquisitions of the same bytes stay separate items. When synchronization brings an identical
    import from another device, the import-time check never ran for it, so the item shows its twin from here.
    Only twins this user may read here are listed (scope and policy layer: trashed, sealed, restricted and
    revoked copies are absent), in one query."""
    from caseorg_core.review import policy

    versions = scope.all_visible_versions(proceeding).filter(
        blob_id__in=item.versions.values("blob_id"), evidence_item__area=item.area,
    ).exclude(evidence_item=item)
    readable = policy.readable_versions(user, proceeding, versions, policy.UI)
    return list(readable.order_by("evidence_item__label").values_list("evidence_item__label", flat=True).distinct())


def approve_here(acquisition: Acquisition, proceeding: Proceeding, user, basis: str = "Imported for this proceeding"):
    """The user's choice of a case at import: an approved grant (with its first history entry) and the case link."""
    now = timezone.now()
    grant = UseGrant.objects.create(
        acquisition=acquisition,
        proceeding=proceeding,
        status=UseGrant.Status.APPROVED,
        basis=basis,
        reviewed_at=now,
        reviewed_by=user,
    )
    UseGrantChange.objects.create(
        grant=grant,
        from_status="",
        to_status=UseGrant.Status.APPROVED,
        reason=grant.basis,
        changed_by=user,
        changed_at=now,
    )
    link, _ = CaseEvidence.objects.get_or_create(proceeding=proceeding, evidence_item=acquisition.evidence_item)
    return link


def _replay(request_id: str) -> ImportResult | None:
    acquisition = (
        Acquisition.objects.select_related("evidence_item", "blob").filter(request_id=request_id).first()
    )
    if acquisition is None:
        return None
    if acquisition.blob_id is None:
        # A placeholder (physical item) used this request ID; a file upload cannot reuse it.
        raise UnsupportedFile("This request ID is already in use.")
    version = acquisition.evidence_item.versions.get(blob=acquisition.blob)
    return ImportResult(acquisition=acquisition, version=version, replayed=True)


def title_from_filename(filename: str) -> str:
    stem = filename.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    return stem.replace("_", " ").strip()[:300] or "Untitled"
