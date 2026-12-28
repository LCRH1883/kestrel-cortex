"""Changing which case owns an evidence item, with its files.

Used when an Inbox item is filed in its first case, when one taken out of its case is filed in another, and when a
case is erased while an item it owns is still used in another one. The item keeps its rows (so everything that cites
it still does); only its owner, its stored files and, when the number is already taken there, its label change.
"""

from __future__ import annotations

from django.db import transaction

from caseorg_core.cases.models import Proceeding

from . import numbering, purge, release, trash, vault
from .models import Blob, CaseEvidence, EvidenceItem, LabelAlias, UseGrant


def take_over(item: EvidenceItem, proceeding: Proceeding, *, keep_files: bool = False) -> EvidenceItem:
    """Make ``proceeding`` the owner of ``item``. Files held by the previous owner (or the Inbox) are copied into the
    new owner's vault; files held by neither stay where they are. With ``keep_files`` the previous owner's vault
    keeps its files even when nothing refers to them any more."""
    from caseorg_core.extraction.models import Rendition

    item = EvidenceItem.objects.select_for_update().get(pk=item.pk)
    previous = item.proceeding_id
    if previous == proceeding.pk:
        return item

    moved: dict[int, Blob] = {}

    def repoint(row) -> None:
        blob = row.blob
        if blob is None or blob.proceeding_id != previous:
            return
        if blob.pk not in moved:
            moved[blob.pk], _ = vault.copy_blob_to_case(blob, proceeding)
        row.blob = moved[blob.pk]
        row.save(update_fields=["blob"])

    for rows in (
        item.versions.select_related("blob"),
        item.acquisitions.select_related("blob"),
        Rendition.objects.filter(source_version__evidence_item=item).select_related("blob"),
    ):
        for row in rows:
            repoint(row)

    if not numbering.is_free(item.label, proceeding, ignore=item):
        area = item.area if numbering.is_numbered(item.area) else ""
        item.label = numbering.next_label(area, proceeding=proceeding)
    item.proceeding = proceeding
    item.save(update_fields=["proceeding", "label"])
    for alias in LabelAlias.objects.filter(evidence_item=item):
        if LabelAlias.objects.filter(proceeding=proceeding, label=alias.label).exclude(pk=alias.pk).exists():
            alias.delete()
        else:
            alias.proceeding = proceeding
            alias.save(update_fields=["proceeding"])

    # The previous owner's files go once nothing else needs them.
    gone = [] if keep_files else [
        b for b in Blob.objects.filter(pk__in=moved) if not purge.still_referenced(Blob, b.pk)]
    if gone:
        paths = [trash._path(b) for b in gone]
        Blob.objects.filter(pk__in=[b.pk for b in gone]).delete()
        transaction.on_commit(lambda: trash._unlink_all(paths))
    return item


def release_to(items: list[EvidenceItem], proceeding: Proceeding) -> list[release.Hold]:
    """Hand an email with its attachments (or one file) from the case that owns them to ``proceeding``, when no case
    needs them any more. Returns why not when they must stay; then nothing changed. Call inside a transaction."""
    items = release.lock(items)
    if held := release.holds(items):
        return held
    for item in items:
        take_over(item, proceeding, keep_files=True)
    # The old case's place for them would make them look shared (cases.trash) and hold a number there.
    CaseEvidence.objects.filter(evidence_item__in=items).exclude(proceeding=proceeding).delete()
    return []


def other_user(item: EvidenceItem, leaving: Proceeding) -> Proceeding | None:
    """A case other than ``leaving`` that uses ``item``: an active case with permission first."""
    approved = UseGrant.objects.filter(acquisition__evidence_item=item, status=UseGrant.Status.APPROVED)
    any_grant = UseGrant.objects.filter(acquisition__evidence_item=item)
    placed = CaseEvidence.objects.filter(evidence_item=item)
    for rows in (approved, any_grant, placed):
        cases = Proceeding.all_objects.filter(pk__in=rows.values("proceeding_id")).exclude(pk=leaving.pk)
        found = cases.filter(trashed_at__isnull=True).order_by("pk").first() or cases.order_by("pk").first()
        if found is not None:
            return found
    return None
