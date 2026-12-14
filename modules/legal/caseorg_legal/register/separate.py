"""Court documents are not evidence: give the files of court documents saved before that rule their own numbers.

Runs after every ``migrate`` (cheap when there is nothing to do). A stored file that a court document uses (a
version's file, a version's extra file, a draft) and that is still numbered as evidence:

- becomes a court document (CD-0001), placed under Court documents; its old EV number keeps finding it; or,
- when it is already used as evidence (passages marked on it, an exhibit, a frozen binder), it stays evidence with
  its number and everything that uses it, and the court document gets its own copy (CD-) of the file instead.
"""

from __future__ import annotations

import logging

from django.db import transaction

from caseorg_core.documents import copies, numbering
from caseorg_core.documents.models import CaseEvidence, EvidenceItem

from .models import DocumentDraft, DocumentFamilyVersion, VersionFile

log = logging.getLogger(__name__)

AREA = "court_documents"


def _court_items():
    ids = set(
        DocumentFamilyVersion.objects.filter(document_version__isnull=False).values_list(
            "document_version__evidence_item_id", flat=True
        )
    )
    ids |= set(VersionFile.objects.values_list("evidence_item_id", flat=True))
    ids |= set(DocumentDraft.objects.values_list("evidence_item_id", flat=True))
    return EvidenceItem.objects.filter(id__in=ids, area="")


def _used_as_evidence(item: EvidenceItem) -> bool:
    return copies.used_as_evidence(item, skip=("register",))


def _cases(item: EvidenceItem):
    return copies.cases_of(item)


@transaction.atomic
def _split(item: EvidenceItem) -> EvidenceItem:
    """Keep ``item`` as evidence; move the court document onto a CD copy of it."""
    copy = copies.copy_item(item, AREA, user=item.created_by, proceedings=_cases(item))
    by_blob = {v.blob_id: v for v in copy.versions.all()}
    acq_by_blob = {a.blob_id: a for a in copy.acquisitions.all()}
    for dfv in DocumentFamilyVersion.objects.filter(document_version__evidence_item=item):
        new = by_blob[dfv.document_version.blob_id]
        dfv.document_version = new
        dfv.acquisition = acq_by_blob.get(new.blob_id)
        dfv.save(update_fields=["document_version", "acquisition"])
    VersionFile.objects.filter(evidence_item=item).update(evidence_item=copy)
    DocumentDraft.objects.filter(evidence_item=item).update(evidence_item=copy)
    return copy


@transaction.atomic
def _convert(item: EvidenceItem) -> str:
    label = numbering.renumber(item, AREA)
    for proceeding in _cases(item):
        CaseEvidence.objects.update_or_create(proceeding=proceeding, evidence_item=item, defaults={"placed_in": AREA})
    return label


def make_court_file(item: EvidenceItem) -> EvidenceItem:
    """A court document now uses ``item``. A court file (CD-) is used as it is. Evidence (EV-) or correspondence
    (COR-) stays exactly where it is, and the court document gets its own copy (CD-) that records where it came from.
    Returns the item the court document uses."""
    item.refresh_from_db(fields=["area", "label"])
    if item.area == AREA:
        return item
    return _split(item)


def separate_court_files() -> list[str]:
    """Convert every court document file still numbered as evidence. Returns what was done, one line each."""
    done = []
    for item in list(_court_items()):
        old = item.label
        try:
            if _used_as_evidence(item):
                copy = _split(item)
                done.append(f"{old} stays evidence; its court document now uses {copy.label}")
            else:
                done.append(f"{old} → {_convert(item)}")
        except Exception:  # one bad file never stops the upgrade; it is tried again next time
            log.exception("Could not make %s a court document", old)
    return done
