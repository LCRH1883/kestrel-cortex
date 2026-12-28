"""Shared pieces of the synthetic analysis records: a proposition, a source, a link, an event, a relation."""

from __future__ import annotations

from caseorg_legal.arguments.models import EvidenceUse
from caseorg_core.cases.models import Proceeding, ProceedingParty
from caseorg_core.documents import scope

from .models import ElementProposition, FactualProposition, Incident, IncidentEvent, PropositionPosition

D = EvidenceUse.Direction
R = ElementProposition.Role

A12_ELEMENTS = [
    ("Northgate gave an instruction to stop work", "Who gave the instruction, when, and to whom."),
    ("The instruction had no decided basis", "Whether any approval decision or written reason existed on May 8, 2024."),
    ("Loss resulted from the stoppage", "Causation and the losses claimed; kept separate from the amount."),
]


def _party(proceeding: Proceeding, role: str) -> ProceedingParty | None:
    return proceeding.parties.filter(role=role).first()


def _use(user, proceeding, proposition, anchor, direction, explanation) -> EvidenceUse | None:
    if anchor is None:
        return None
    version = anchor.version
    acquisition = (
        scope.visible_acquisitions(proceeding)
        .filter(evidence_item=version.evidence_item, blob_id=version.blob_id)
        .order_by("created_at", "id")
        .first()
    )
    if acquisition is None:
        return None
    use, _ = EvidenceUse.objects.get_or_create(
        proposition=proposition, anchor=anchor,
        defaults={
            "proceeding": proceeding, "evidence_item": version.evidence_item, "acquisition": acquisition,
            "direction": direction, "explanation": explanation, "author": user,
            "review_status": EvidenceUse.ReviewStatus.REVIEWED,
        },
    )
    return use


def _prop(user, proceeding, local_id, text, **fields) -> FactualProposition:
    prop, _ = FactualProposition.objects.get_or_create(
        proceeding=proceeding, local_id=local_id, defaults={"text": text, "created_by": user, **fields}
    )
    return prop


def _position(user, prop, party, stance, summary=""):
    if party is None:
        return
    if not prop.positions.filter(party=party).exists():
        PropositionPosition.objects.create(proposition=prop, party=party, stance=stance, summary=summary,
                                           created_by=user)


def _link(user, claim, element, prop, role, reasoning=""):
    ElementProposition.objects.get_or_create(
        claim=claim, element=element, proposition=prop,
        defaults={"role": role, "reasoning": reasoning, "created_by": user},
    )


def _map_event(user, proceedings, description, *, kind, precision, start=None):
    from caseorg_core.chronology.models import EventLink
    from caseorg_core.chronology.seed import _event

    event, _ = _event(description, user, kind=kind, precision=precision, start=start)
    for p in proceedings:
        EventLink.objects.get_or_create(event=event, proceeding=p)
    return event


def _incident(user, proceeding, spec, members):
    local_id, label, summary = spec
    incident, _ = Incident.objects.get_or_create(
        proceeding=proceeding, local_id=local_id, defaults={"label": label, "summary": summary, "created_by": user},
    )
    for event, role, note in members:
        if event is not None:
            IncidentEvent.objects.get_or_create(incident=incident, event=event, defaults={"role": role, "note": note})
    return incident


def _relation(user, proceeding, from_event, to_event, kind, explanation, proponent=None, **fields):
    from caseorg_core.chronology.models import EventRelation

    if from_event is None or to_event is None:
        return None
    rel = EventRelation.objects.filter(
        from_event=from_event, to_event=to_event, kind=kind, proponent=proponent, proceeding=proceeding
    ).first()
    if rel is None:
        rel = EventRelation.objects.create(
            from_event=from_event, to_event=to_event, kind=kind, explanation=explanation, proponent=proponent,
            proceeding=proceeding, created_by=user, **fields,
        )
    return rel


def _relation_source(user, rel, direction, explanation, *, anchor=None, use=None):
    from caseorg_core.chronology.models import RelationSource

    if rel is None or (anchor is None and use is None):
        return None
    src, _ = RelationSource.objects.get_or_create(
        relation=rel, anchor=anchor, evidence_use=use, direction=direction,
        defaults={"explanation": explanation, "created_by": user},
    )
    return src


def _date(y, m, d):
    from datetime import date

    return date(y, m, d)


def _timeline_event(user, c1, description, *, kind, precision, start=None, end=None, **dates):
    """Get or create a synthetic C1 event; date details (range_meaning, time, timezone, date_text) included."""
    from caseorg_core.chronology.models import Event, EventLink

    event = Event.objects.filter(is_synthetic=True, description=description).first()
    if event is None:
        event = Event.objects.create(description=description, kind=kind, precision=precision, date_start=start,
                                     date_end=end, is_synthetic=True, created_by=user, **dates)
    EventLink.objects.get_or_create(event=event, proceeding=c1)
    return event
