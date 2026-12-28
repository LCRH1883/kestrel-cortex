"""Filter importance flags by permitted links to claims or propositions."""

from django.db.models import Exists, F, OuterRef, Q
from django.db.models.functions import Coalesce

from caseorg_core.documents.flags import visible_anchors

from .services import scoped_uses


def filter_evidence_links(flags, proceeding, *, linked, direction, target):
    if linked == "no" and (direction or target):
        return flags.none()
    uses = scoped_uses(proceeding, evidence_item_id=OuterRef("evidence_item_id")).filter(
        Q(claim__isnull=True) | Q(claim__proceeding=proceeding),
        Q(proposition__isnull=True) | Q(proposition__proceeding=proceeding),
        anchor__in=visible_anchors(proceeding),
    )
    if direction:
        uses = uses.filter(direction=direction)
    if target:
        uses = uses.filter(Q(claim__local_id=target) | Q(proposition__local_id=target))
    # A file flag covers uses of any visible passage. A passage flag matches its own anchor.
    matches = Exists(uses.filter(anchor_id=Coalesce(OuterRef("anchor_id"), F("anchor_id"))))
    return flags.filter(~matches if linked == "no" else matches)
