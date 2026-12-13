"""Repair: a file that was wrongly numbered as evidence but is really correspondence (a letter imported before
correspondence imports kept every file as correspondence).

- Not used as evidence (no marked passages, exhibits, frozen binders): it becomes correspondence (COR-) in every case
  it is in, filed as a letter; its old EV number keeps finding it.
- Already used as evidence: it stays evidence, and Correspondence gets its own copy (COR-) of the file.
"""

from __future__ import annotations

from django.db import transaction

from caseorg_core.documents import copies, numbering
from caseorg_core.documents.models import CaseEvidence, DocumentVersion, EvidenceItem

from .ingest import AREA, file_as_letter

MAIL_KINDS = {DocumentVersion.Kind.EMAIL, DocumentVersion.Kind.MAILBOX}


def plan(item: EvidenceItem) -> str:
    """What ``refile`` would do, in one line."""
    if item.area == AREA:
        return f"{item.label} is already correspondence"
    if item.area:
        return f"{item.label} is not evidence ({item.area}); left alone"
    if item.versions.filter(kind__in=MAIL_KINDS).exists():
        return f"{item.label} is an email; left alone (use the mail upgrade)"
    if copies.used_as_evidence(item):
        return f"{item.label} is used as evidence: stays evidence, Correspondence gets a copy"
    return f"{item.label} becomes correspondence (a letter)"


@transaction.atomic
def refile(item: EvidenceItem, *, user) -> str:
    """Make ``item`` correspondence (see the module docstring). Returns what was done, in one line."""
    item = EvidenceItem.objects.select_for_update().get(pk=item.pk)
    what = plan(item)
    if "left alone" in what or "already" in what:
        return what
    cases = copies.cases_of(item)
    if copies.used_as_evidence(item):
        copy = copies.copy_item(item, AREA, user=user, proceedings=cases)
        file_as_letter(copy)
        return f"{item.label} stays evidence; Correspondence has the copy {copy.label}"
    old = item.label
    label = numbering.renumber(item, AREA)
    for proceeding in cases:
        CaseEvidence.objects.update_or_create(proceeding=proceeding, evidence_item=item, defaults={"placed_in": AREA})
    item.refresh_from_db()
    file_as_letter(item)
    return f"{old} → {label} (letter in Correspondence)"
