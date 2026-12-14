"""A separate copy of a stored file as another kind: "Mark as evidence" on a court document or a letter makes an
evidence copy (EV-) that says where it came from. The bytes are not stored twice (the copy points at the same blob);
everything else is its own: its number, versions, passages, tags, Trash. The original never changes.
"""

from __future__ import annotations

import uuid

from django.db import transaction
from django.http import Http404
from django.utils import timezone

from caseorg_core import audit
from caseorg_core.audit import actions

from . import numbering, scope
from .models import Acquisition, CaseEvidence, DocumentVersion, EvidenceItem, UseGrant, UseGrantChange


@transaction.atomic
def copy_item(item: EvidenceItem, area: str, *, user, proceedings, versions=None, title: str = "") -> EvidenceItem:
    """Copy ``item`` as a new item of ``area`` ("" = evidence), visible in ``proceedings``.

    ``versions`` (default: all) are the versions copied, renumbered from 1 in order. Text already read from the same
    bytes is reused; otherwise it is extracted again.
    """
    versions = sorted(versions if versions is not None else item.versions.all(), key=lambda v: v.number)
    if not versions:
        raise ValueError("Nothing to copy: the file has no versions.")
    copy = EvidenceItem.objects.create(
        label=numbering.next_label(area),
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
    for n, v in enumerate(versions, start=1):
        source = acquisitions.filter(blob=v.blob).order_by("created_at").first()
        if area == numbering.EVIDENCE_AREA and source is None:
            raise Http404("No visible version to copy.")
        filename = source.original_filename if area == numbering.EVIDENCE_AREA else v.original_name
        parent = DocumentVersion.objects.create(
            evidence_item=copy, number=n, blob=v.blob, parent=parent, original_name=filename, kind=v.kind,
            created_by=user,
        )
        new_versions.append((v, parent))
        acq = Acquisition.objects.create(
            evidence_item=copy, blob=v.blob, original_filename=filename,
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
        CaseEvidence.objects.update_or_create(proceeding=proceeding, evidence_item=copy, defaults={"placed_in": area})
        audit.record(user, actions.EVIDENCE_IMPORTED, target=copy, proceeding=proceeding,
                     detail={"copy_of": item.label, "versions": [v.number for v in versions]})

    from caseorg_core.extraction.jobs import queue_extraction
    from caseorg_core.extraction.reuse import copy_text

    for source, v in new_versions:
        if not copy_text(source, v):
            transaction.on_commit(lambda v=v: queue_extraction(v))
    return copy


@transaction.atomic
def evidence_copy(item: EvidenceItem, *, user, proceeding, version: DocumentVersion | None = None) -> EvidenceItem:
    """Mark ``item`` (a court document, a letter or an email) as evidence: its evidence copy of ``version`` (default:
    the newest). Marking the same version again returns the copy already made, unless that copy is in the Trash."""
    EvidenceItem.objects.select_for_update().get(pk=item.pk)
    visible = scope.visible_versions(proceeding, item)
    version = visible.filter(pk=version.pk).first() if version else visible.order_by("-number").first()
    if version is None:
        raise Http404("No visible version to copy.")
    existing = (
        scope.visible_items(proceeding)
        .filter(copied_from=item, copied_from_version=version.number, area="", trashed_at__isnull=True,
                versions__blob=version.blob)
        .order_by("id")
        .first()
    )
    if existing is not None:
        return existing
    return copy_item(item, "", user=user, proceedings=[proceeding], versions=[version])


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
