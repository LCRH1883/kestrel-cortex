"""Case-local filing records for an item already admitted by documents.scope."""

from django.db.models import Q

from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.sync.identity import uuid_for

from . import scope
from .models import CaseEvidence


def filing_record(proceeding, item):
    # Older events use the originating database's integer key. Also require
    # the recorded item label. Disagreement is a gap, never a guessed match.
    legacy = Q(target_id=str(item.pk), target_label=item.label) & ~Q(detail__has_key="item_uuid")
    identity = uuid_for(item)
    target = legacy | Q(detail__item_uuid=str(identity)) if identity else legacy
    events = AuditEvent.objects.filter(
        target, proceeding=proceeding, target_type=item._meta.label_lower,
        action__in=(actions.EVIDENCE_MOVED, actions.EVIDENCE_PLACED),
    ).order_by("at", "pk")
    placement = CaseEvidence.objects.filter(proceeding=proceeding, evidence_item=item).values_list(
        "placed_in", flat=True
    ).first()
    # Relevance reviews can name an individual version. A different receipt of
    # the item must not expose a review of a version hidden from this case.
    decisions = item.review_decisions.filter(
        Q(version__isnull=True) | Q(version__in=scope.visible_versions(proceeding, item)),
        proceeding=proceeding,
    ).select_related("reviewer").order_by("reviewed_at", "pk")
    return {
        "placement": placement,
        "events": list(events.values("id", "action", "at", "actor_label")),
        "reviews": [
            {"id": row.pk, "at": row.reviewed_at, "actor_label": row.reviewer.get_username(),
             "relevance": row.get_relevance_display()}
            for row in decisions
        ],
    }


def audit_target(item):
    identity = uuid_for(item)
    return {"item_uuid": str(identity)} if identity else {}
