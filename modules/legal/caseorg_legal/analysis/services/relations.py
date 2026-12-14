"""Event relations for the relationship map: attributed, sourced assertions that one event bears on another.

Direction is meaningful. PRECEDES is temporal order only;
the causal kinds are someone's assertion and are never inferred from dates, so
they need a proponent or at least one source. Review state and dispute state
are separate axes and neither is a finding.

The records are chronology.EventRelation / RelationSource; this module adds the
analysis-side writes and reuses chronology's visibility rules (View): a
relation is readable in a proceeding only when both events are linked there,
it is not tied to another proceeding, and every source is permitted there.
Anything else answers 404 exactly like a missing record.
"""

from __future__ import annotations

from django.db import transaction
from django.db.models import Prefetch, Q
from django.http import Http404

from caseorg_core.cases.models import Party, Proceeding, ProceedingParty
from caseorg_core.chronology.models import Event, EventRelation, RelationSource
from caseorg_core.chronology.services import View, _source_payload, visible_events

from .common import AnalysisError, bump, check_revision

K = EventRelation.Kind
# Causal assertions: need a proponent or a source. DEPENDS_ON and PRECEDES do not.
CAUSAL_KINDS = frozenset({K.CAUSES, K.CONTRIBUTED_TO, K.RESULTED_IN, K.ALTERNATIVE_EXPLANATION})
NOT_FOUND = "No such relationship in this proceeding."


def family_of(kind: str) -> str:
    return "timeline" if kind == K.PRECEDES else "causal"


def _relations_qs():
    return EventRelation.objects.select_related("from_event", "to_event", "proponent").prefetch_related(
        "from_event__links", "to_event__links",
        Prefetch(
            "sources",
            queryset=RelationSource.objects.select_related(
                "anchor__version__evidence_item", "evidence_use__anchor__version__evidence_item",
                "evidence_use__claim", "evidence_use__proposition",
            ),
        ),
    )


def relation_or_404(proceeding: Proceeding, relation_id: int) -> EventRelation:
    rel = _relations_qs().filter(id=relation_id).first()
    view = View(proceeding)
    if rel is None or not view.event_visible(rel.from_event) or not view.relation_visible(rel, rel.to_event):
        raise AnalysisError(NOT_FOUND, 404, "not_found")
    return rel


def list_relations(proceeding: Proceeding, *, event_id: int | None = None, include_rejected: bool = False) -> list[dict]:
    """Relations visible in this proceeding (optionally touching one event); rejected ones only on request."""
    qs = _relations_qs().filter(
        Q(proceeding__isnull=True) | Q(proceeding=proceeding),
        from_event__links__proceeding=proceeding, to_event__links__proceeding=proceeding,
    )
    if event_id is not None:
        qs = qs.filter(Q(from_event_id=event_id) | Q(to_event_id=event_id))
    if not include_rejected:
        qs = qs.exclude(review_status=EventRelation.ReviewStatus.REJECTED)
    view = View(proceeding)
    return [relation_payload(r, proceeding, view) for r in qs.order_by("id") if view.relation_visible(r, r.to_event)]


# ------------------------------------------------------------------ references


def _event_in(proceeding: Proceeding, event_id) -> Event:
    event = visible_events(proceeding).filter(id=event_id).first() if event_id else None
    if event is None:
        raise AnalysisError("No such event in this proceeding.", 404, "not_found")
    return event


def _proponent_in(proceeding: Proceeding, party_id) -> Party | None:
    if party_id is None:
        return None
    party = Party.objects.filter(id=party_id).first()
    if party is None or not ProceedingParty.objects.filter(proceeding=proceeding, party=party).exists():
        raise AnalysisError("That party is not in this proceeding.")
    return party


def _source_refs(proceeding: Proceeding, data: dict) -> dict:
    """The cited evidence use (of this proceeding) or passage (permitted here), as model fields."""
    use_id, anchor_id = data.get("evidence_use_id"), data.get("anchor_id")
    if bool(use_id) == bool(anchor_id):
        raise AnalysisError("Cite either an evidence use or a passage, not both.")
    if use_id:
        from caseorg_legal.arguments.services import visible_uses

        use = next(iter(visible_uses(proceeding, id=use_id)), None)
        if use is None:
            raise AnalysisError("No such evidence use in this proceeding.", 404, "not_found")
        return {"evidence_use": use, "anchor": None}
    from caseorg_core.citations.api import anchor_in_scope

    try:
        return {"evidence_use": None, "anchor": anchor_in_scope(proceeding, anchor_id)}
    except Http404 as exc:
        raise AnalysisError("No such passage in this proceeding.", 404, "not_found") from exc


def _direction(value) -> str:
    value = value or RelationSource.Direction.SUPPORTS
    if value not in RelationSource.Direction.values:
        raise AnalysisError("Choose whether the passage supports, challenges or qualifies the relationship.")
    return value


def _check_attribution(kind: str, proponent_id, source_count: int) -> None:
    if kind in CAUSAL_KINDS and proponent_id is None and source_count == 0:
        raise AnalysisError(
            "A causal relationship is someone's assertion: name who advances it or cite a passage. "
            "It is never inferred from dates."
        )


def _choice(value, choices, message: str) -> str:
    if value not in choices.values:
        raise AnalysisError(message)
    return value


# ------------------------------------------------------------------ writes


def create_relation(*, proceeding: Proceeding, user, data: dict) -> EventRelation:
    kind = _choice(data.get("kind"), K, "Choose the kind of relationship.")
    with transaction.atomic():
        from_event = _event_in(proceeding, data.get("from_event"))
        to_event = _event_in(proceeding, data.get("to_event"))
        if from_event.id == to_event.id:
            raise AnalysisError("An event cannot be related to itself.")
        proponent = _proponent_in(proceeding, data.get("proponent_id"))
        sources = [
            {**_source_refs(proceeding, s), "direction": _direction(s.get("direction")),
             "explanation": (s.get("explanation") or "").strip()}
            for s in data.get("sources") or []
        ]
        _check_attribution(kind, proponent and proponent.id, len(sources))
        dispute = data.get("dispute_state") or EventRelation.DisputeState.UNKNOWN
        _choice(dispute, EventRelation.DisputeState, "Unknown dispute state.")
        if any(s["direction"] == RelationSource.Direction.CHALLENGES for s in sources):
            dispute = EventRelation.DisputeState.DISPUTED
        rel = EventRelation.objects.create(
            from_event=from_event, to_event=to_event, kind=kind,
            explanation=(data.get("explanation") or "").strip(), proponent=proponent,
            review_status=_choice(data.get("review_status") or EventRelation.ReviewStatus.PROPOSED,
                                  EventRelation.ReviewStatus, "Unknown review state."),
            dispute_state=dispute,
            proceeding=proceeding if data.get("this_case_only", True) else None,
            created_by=user,
        )
        for s in sources:
            RelationSource.objects.create(relation=rel, created_by=user, **s)
    return relation_or_404(proceeding, rel.id)


def update_relation(*, proceeding: Proceeding, relation: EventRelation, data: dict) -> EventRelation:
    with transaction.atomic():
        rel = EventRelation.objects.select_for_update().get(id=relation.id)
        check_revision(rel, data.get("revision"))
        if "kind" in data:
            rel.kind = _choice(data["kind"], K, "Choose the kind of relationship.")
        if "explanation" in data:
            rel.explanation = (data["explanation"] or "").strip()
        if "proponent_id" in data:
            rel.proponent = _proponent_in(proceeding, data["proponent_id"])
        if "review_status" in data:
            rel.review_status = _choice(data["review_status"], EventRelation.ReviewStatus, "Unknown review state.")
        if "dispute_state" in data:
            rel.dispute_state = _choice(data["dispute_state"], EventRelation.DisputeState, "Unknown dispute state.")
        _check_attribution(rel.kind, rel.proponent_id, rel.sources.count())
        bump(rel)
        rel.save()
    return relation_or_404(proceeding, rel.id)


def delete_relation(relation: EventRelation) -> None:
    with transaction.atomic():
        relation.delete()  # sources cascade


def add_source(*, proceeding: Proceeding, relation: EventRelation, user, data: dict) -> EventRelation:
    with transaction.atomic():
        rel = EventRelation.objects.select_for_update().get(id=relation.id)
        refs = _source_refs(proceeding, data)
        direction = _direction(data.get("direction"))
        RelationSource.objects.create(
            relation=rel, direction=direction, explanation=(data.get("explanation") or "").strip(),
            created_by=user, **refs,
        )
        if direction == RelationSource.Direction.CHALLENGES:
            rel.dispute_state = EventRelation.DisputeState.DISPUTED
        bump(rel)
        rel.save()
    return relation_or_404(proceeding, rel.id)


def remove_source(*, proceeding: Proceeding, relation: EventRelation, source_id: int) -> EventRelation:
    with transaction.atomic():
        rel = EventRelation.objects.select_for_update().get(id=relation.id)
        source = rel.sources.filter(id=source_id).first()
        if source is None:
            raise AnalysisError("No such source on this relationship.", 404, "not_found")
        if rel.kind in CAUSAL_KINDS and rel.proponent_id is None and rel.sources.count() == 1:
            raise AnalysisError(
                "This is the only support for a causal relationship with no named proponent. "
                "Name who advances it, or cite another passage, before removing this one."
            )
        source.delete()
        bump(rel)
        rel.save()
    return relation_or_404(proceeding, rel.id)


# ------------------------------------------------------------------ payloads


def _event_ref(event: Event) -> dict:
    return {"id": event.id, "description": event.description, "date_label": event.date_label,
            "precision": event.precision}


def source_payload(src: RelationSource, view: View) -> dict:
    out = {"id": src.id, "direction": src.direction, "direction_label": src.get_direction_display(),
           "explanation": src.explanation, "evidence_use_id": src.evidence_use_id, "anchor_id": None}
    out.update(_source_payload(src, view) or {})
    return out


def relation_payload(rel: EventRelation, proceeding: Proceeding, view: View | None = None) -> dict:
    view = view or View(proceeding)
    return {
        "id": rel.id,
        "revision": rel.revision,
        "from_event": _event_ref(rel.from_event),
        "to_event": _event_ref(rel.to_event),
        "kind": rel.kind,
        "kind_label": rel.get_kind_display(),
        "family": family_of(rel.kind),
        "explanation": rel.explanation,
        "proponent": (
            {"id": rel.proponent.id, "name": rel.proponent.name, "short_name": rel.proponent.short_name}
            if rel.proponent_id else None
        ),
        "review_status": rel.review_status,
        "dispute_state": rel.dispute_state,
        "dispute_label": rel.get_dispute_state_display(),
        "this_case_only": rel.proceeding_id is not None,
        "sources": [source_payload(s, view) for s in rel.sources.all()],
    }
