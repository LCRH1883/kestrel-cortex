"""A separate copy of a stored file as another kind: "Mark as evidence" on a court document or a letter makes an
evidence copy (EV-) that says where it came from. The bytes are not stored twice (the copy points at the same blob);
everything else is its own: its number, versions, passages, tags, Trash. It starts with the original's privilege tag
and restrictions, and gets any added to the original later (``review/copy_protection.py``). The original never changes.
"""

from __future__ import annotations

import uuid

from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404
from django.utils import timezone

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.sync.identity import pk_for_uuid, uuid_for

from . import numbering, scope, vault
from .models import Acquisition, CaseEvidence, DocumentVersion, EvidenceItem, UseGrant, UseGrantChange
from .safeguards import carry_safeguards


class CopyProvenanceUnavailable(Exception):
    """The selected copy could not be recorded with its original acquisition."""


def _sync_id(record):
    identity = uuid_for(record)
    if identity is None:
        raise CopyProvenanceUnavailable
    return str(identity)


@transaction.atomic
def copy_item(item: EvidenceItem, area: str, *, user, proceedings, versions=None, title: str = "",
              source_acquisition: Acquisition | None = None) -> EvidenceItem:
    """Copy ``item`` as a new item of ``area`` ("" = evidence) within one case.

    ``versions`` (default: all) are the versions copied, renumbered from 1 in order. Text already read from the same
    bytes is reused; otherwise it is extracted again.
    """
    proceedings = list(proceedings)
    versions = sorted(versions if versions is not None else item.versions.all(), key=lambda v: v.number)
    if not versions:
        raise ValueError("Nothing to copy: the file has no versions.")
    if source_acquisition is not None and (area != numbering.EVIDENCE_AREA or len(versions) != 1 or len(proceedings) != 1):
        raise ValueError("Select one version and proceeding for an exact evidence copy.")
    owner = proceedings[0] if len(proceedings) == 1 else item.proceeding
    copy = EvidenceItem.objects.create(
        proceeding=owner,
        label=numbering.next_label(area, proceeding=owner),
        title=(title or item.title)[:300],
        is_synthetic=item.is_synthetic,
        created_by=user,
        area=area,
        copied_from=item,
        copied_from_version=versions[-1].number if len(versions) == 1 else None,
    )
    now = timezone.now()
    parent = None
    new_versions = []  # (source, copy)
    acquisitions = item.acquisitions.all()
    if area == numbering.EVIDENCE_AREA:
        # Identical bytes may also have arrived under a different case's terms.
        for proceeding in proceedings:
            acquisitions = acquisitions.filter(pk__in=scope.visible_acquisitions(proceeding))
    if source_acquisition is not None:
        acquisitions = acquisitions.filter(pk=source_acquisition.pk)
    for n, v in enumerate(versions, start=1):
        source = acquisitions.filter(blob=v.blob).order_by("created_at").first()
        if area == numbering.EVIDENCE_AREA and source is None:
            raise Http404("No visible version to copy.")
        filename = source.original_filename if area == numbering.EVIDENCE_AREA else v.original_name
        dst_blob = v.blob
        # A copy within the case that has the file shares it, wherever it is stored; another case gets its own.
        if owner is not None and item.proceeding_id != owner.pk and dst_blob.proceeding_id != owner.pk:
            dst_blob, _ = vault.copy_blob_to_case(dst_blob, owner)
        parent = DocumentVersion.objects.create(
            evidence_item=copy, number=n, blob=dst_blob, parent=parent, original_name=filename, kind=v.kind,
            created_by=user,
        )
        new_versions.append((v, parent))
        acq = Acquisition.objects.create(
            evidence_item=copy, blob=dst_blob, original_filename=filename,
            method=source.method if source else Acquisition.Method.OTHER,
            received_from=source.received_from if source else "",
            received_on=source.received_on if source else None,
            conditions=source.conditions if source else "",
            request_id=f"copy-{uuid.uuid4().hex}",
            created_by=user,
        )
        for proceeding in proceedings:
            grant = UseGrant.objects.create(
                acquisition=acq, proceeding=proceeding, status=UseGrant.Status.APPROVED,
                basis=f"Copy of {item.label}", reviewed_at=now, reviewed_by=user,
            )
            UseGrantChange.objects.create(grant=grant, from_status="", to_status=UseGrant.Status.APPROVED,
                                          reason=grant.basis, changed_by=user, changed_at=now)
    for proceeding in proceedings:
        carry_safeguards(item, copy, source_proceeding=proceeding, target_proceeding=proceeding, user=user)
        CaseEvidence.objects.update_or_create(proceeding=proceeding, evidence_item=copy, defaults={"placed_in": area})
        detail = {"copy_of": item.label, "versions": [v.number for v in versions]}
        if source_acquisition is not None:
            detail.update(source_acquisition_uuid=_sync_id(source_acquisition), copy_acquisition_uuid=_sync_id(acq))
        event = audit.record(user, actions.EVIDENCE_IMPORTED, target=copy, proceeding=proceeding, detail=detail)
        if source_acquisition is not None and event is None:
            raise CopyProvenanceUnavailable

    from caseorg_core.extraction.jobs import queue_extraction
    from caseorg_core.extraction.reuse import copy_text

    for source, v in new_versions:
        if not copy_text(source, v):
            transaction.on_commit(lambda v=v: queue_extraction(v))
    return copy


def _selected_acquisition(item, user, proceeding, acquisition_id):
    # Acquire the grant lock before the evidence item lock, in the same order as grant withdrawal.
    grants = scope.approved_grants(proceeding).filter(
        acquisition_id=acquisition_id, acquisition__evidence_item=item, purpose=UseGrant.Purpose.LITIGATION,
    ).select_for_update(of=("self",)).order_by("pk")
    if not list(grants.values_list("pk", flat=True)):
        raise Http404("No permitted source copy.")
    acquisition = scope.visible_acquisitions(proceeding).filter(pk=acquisition_id, evidence_item=item).first()
    if acquisition is None or not scope.decide(user, proceeding, acquisition=acquisition).allowed:
        raise Http404("No permitted source copy.")
    return acquisition


def _copies_from_acquisition(proceeding, acquisition):
    """Resolve derivative copy UUIDs from the append-only copy events for this case."""
    events = AuditEvent.objects.filter(
        proceeding=proceeding, action=actions.EVIDENCE_IMPORTED, target_type=EvidenceItem._meta.label_lower,
        detail__source_acquisition_uuid=_sync_id(acquisition),
    ).values_list("detail__copy_acquisition_uuid", flat=True)
    ids = set()
    for identity in events:
        if identity:
            try:
                pk = pk_for_uuid(Acquisition, identity)
            except ValidationError:
                continue
            if pk is not None:
                ids.add(pk)
    approved = scope.approved_grants(proceeding).filter(purpose=UseGrant.Purpose.LITIGATION)
    return scope.visible_acquisitions(proceeding).filter(pk__in=ids, blob_id=acquisition.blob_id).filter(
        pk__in=approved.values("acquisition_id"),
    ).values("evidence_item_id")


@transaction.atomic
def evidence_copy(item: EvidenceItem, *, user, proceeding, version: DocumentVersion | None = None,
                  acquisition_id: int | None = None) -> EvidenceItem:
    """Mark ``item`` (a court document, a letter or an email) as evidence: its evidence copy of ``version`` (default:
    the newest). Marking the same version again returns the copy already made, unless that copy is in the Trash."""
    source = _selected_acquisition(item, user, proceeding, acquisition_id) if acquisition_id is not None else None
    EvidenceItem.objects.select_for_update().get(pk=item.pk)
    visible = scope.visible_versions(proceeding, item)
    version = visible.filter(pk=version.pk).first() if version else visible.order_by("-number").first()
    if version is None:
        raise Http404("No visible version to copy.")
    existing = scope.visible_items(proceeding).filter(
        copied_from=item, copied_from_version=version.number, area="", trashed_at__isnull=True,
        versions__blob=version.blob,
    )
    if source is not None:
        if source.blob_id != version.blob_id or not scope.decide(
            user, proceeding, version=version, acquisition=source,
        ).allowed:
            raise Http404("No permitted source copy.")
        existing = existing.filter(pk__in=_copies_from_acquisition(proceeding, source))
    copy = existing.order_by("id").first()
    if copy is not None:
        return copy
    return copy_item(item, "", user=user, proceedings=[proceeding], versions=[version], source_acquisition=source)


def cases_of(item: EvidenceItem) -> list:
    """Every case the item is in (filed there or allowed there)."""
    from django.db.models import Q

    from caseorg_core.cases.models import Proceeding

    return list(Proceeding.objects.filter(
        Q(evidence__evidence_item=item) | Q(grants__acquisition__evidence_item=item)
    ).distinct())


def used_as_evidence(item: EvidenceItem, skip=()) -> bool:
    """Is ``item`` already used as evidence (passages marked on it, an exhibit, a frozen binder)? Such an item keeps
    its EV number when its kind is sorted out after the fact; the other kind gets a copy instead."""
    from caseorg_core.citations.models import Anchor

    from . import kept_uses

    if item.links_as_first.exists() or item.links_as_second.exists():
        return True
    if Anchor.objects.filter(version__evidence_item=item).exists():
        return True
    return bool(kept_uses.everywhere(item, skip=skip))
