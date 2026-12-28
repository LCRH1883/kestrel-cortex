"""Where an item belongs within one case.

Every item a case may use is part of its working file (``CaseEvidence``). An item's *kind* (evidence EV-,
court document CD-, correspondence COR-: ``EvidenceItem.area``) is fixed when it is created and never changes here:
evidence, court documents and correspondence are kept apart. Turning one into another always makes a separate copy
(``copies.evidence_copy``, ``copies.copy_item``) and leaves the original where it was. ``placed_in`` only records
the item's own area in this case, or an unnumbered area the app names for an evidence item.
"""

from __future__ import annotations

import re

from django.db import transaction

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.cases.models import Proceeding

from . import filing_history, numbering
from .models import CaseEvidence, EvidenceItem

AREA = re.compile(r"^[a-z][a-z0-9_]{0,29}$")


def _area(area: str) -> str:
    area = (area or "").strip()
    if area and not AREA.match(area):
        raise ValueError("Unknown area.")
    return area


@transaction.atomic
def place(proceeding: Proceeding, item: EvidenceItem, area: str, *, user=None) -> str:
    """Put ``item`` in ``area`` of ``proceeding`` ("" = back in the evidence list). Returns the area."""
    area = _area(area)
    if numbering.is_numbered(area) and area != item.area:
        raise ValueError(
            f"{item.label} is {_kind(item.area)} and stays {_kind(item.area)}: nothing is moved between evidence, "
            f"court documents and correspondence. Make a copy as {_kind(area)} instead; the original stays where it is."
        )
    if item.area and area != item.area:
        raise ValueError(f"{item.label} is {_kind(item.area)}; it can't be placed elsewhere.")
    link, _ = CaseEvidence.objects.select_for_update().get_or_create(proceeding=proceeding, evidence_item=item)
    if link.placed_in != area:
        link.placed_in = area
        link.save(update_fields=["placed_in"])
        if user is not None:
            audit.record(user, actions.EVIDENCE_PLACED, target=item, proceeding=proceeding, detail={"area": area, **filing_history.audit_target(item)})
    return area


def _kind(area: str) -> str:
    return {"": "evidence", "court_documents": "a court document", "correspondence": "correspondence"}.get(
        area, area.replace("_", " "))


def areas(proceeding: Proceeding, item_ids) -> dict[int, str]:
    """{item id: area} for the placed items among ``item_ids``."""
    return dict(
        CaseEvidence.objects.filter(proceeding=proceeding, evidence_item_id__in=list(item_ids))
        .exclude(placed_in="")
        .values_list("evidence_item_id", "placed_in")
    )
