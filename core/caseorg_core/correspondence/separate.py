"""Number legacy files explicitly placed in Correspondence.

An existing evidence use preserves the EV label. Parsing email metadata on an
evidence file does not change its filing destination.
"""

from __future__ import annotations

import logging

from django.db import transaction

from caseorg_core.documents import copies, numbering
from caseorg_core.documents.models import CaseEvidence, EvidenceItem

log = logging.getLogger(__name__)

AREA = "correspondence"


def _candidates() -> list[EvidenceItem]:
    placed = CaseEvidence.objects.filter(placed_in=AREA).values("evidence_item_id")
    return list(EvidenceItem.objects.filter(id__in=placed, area="").order_by("id"))


@transaction.atomic
def _convert(item: EvidenceItem) -> str:
    label = numbering.renumber(item, AREA)
    for proceeding in copies.cases_of(item):
        CaseEvidence.objects.update_or_create(proceeding=proceeding, evidence_item=item, defaults={"placed_in": AREA})
    return label


def separate_correspondence() -> list[str]:
    """Number every correspondence file still numbered as evidence. Returns what was done, one line each."""
    done = []
    for item in _candidates():
        old = item.label
        try:
            if copies.used_as_evidence(item):
                continue
            done.append(f"{old} → {_convert(item)}")
        except Exception:  # one bad file never stops the upgrade; it is tried again next time
            log.exception("Could not make %s correspondence", old)
    return done
