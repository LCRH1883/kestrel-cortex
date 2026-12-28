"""Factual propositions: attributed assertions, each party's position on them, and their links to claims.

A proposition is work product of one proceeding: it is listed, searched and
linked only there. Its evidence is the proceeding's own visible evidence uses
(arguments.services.visible_uses), so revoking a grant hides that evidence here
at once without touching the proposition.
"""

from __future__ import annotations

from django.db import IntegrityError, transaction
from django.db.models import ProtectedError, Q

from caseorg_legal.arguments.sources import SourceScope
from caseorg_core.cases.models import ClaimIssue, PleadingParagraph, Position, Proceeding
from caseorg_core.cases.roles import show_kept
from caseorg_legal.register.visibility import visible_legacy_pleadings
from caseorg_core.citations.models import Anchor

from ..models import ElementProposition, FactualProposition, LegalElement, PropositionPosition, ReviewStatus
from .common import (
    AnalysisError,
    bump,
    check_revision,
    next_local_id,
    paragraph_in,
    paragraph_payload,
    party_in,
    party_payload,
)

EDITABLE = ("text", "original_text", "dispute_state", "review_status", "notes")


def permitted_paragraphs(proceeding):
    return visible_legacy_pleadings(proceeding, PleadingParagraph.objects.values("pk"))


def visible_propositions(proceeding):
    """Including historical propositions only while their pleading is still permitted."""
    return FactualProposition.objects.filter(
        Q(paragraph__isnull=True) | Q(paragraph__in=permitted_paragraphs(proceeding)), proceeding=proceeding,
    )


def visible_positions(prop):
    return prop.positions.filter(
        Q(paragraph__isnull=True) | Q(paragraph__in=permitted_paragraphs(prop.proceeding)),
        party__proceeding_id=prop.proceeding_id,
    )


def proposition_or_404(proceeding: Proceeding, local_id: str) -> FactualProposition:
    prop = (
        visible_propositions(proceeding).select_related("advanced_by__party", "paragraph__version", "event")
        .filter(proceeding=proceeding, local_id=local_id)
        .first()
    )
    if prop is None:
        raise AnalysisError("No such proposition in this proceeding.", 404, "not_found")
    return prop


def _event_in(proceeding: Proceeding, event_id: int | None):
    if event_id is None:
        return None
    from caseorg_core.chronology.services import visible_events

    event = visible_events(proceeding).filter(id=event_id).first()
    if event is None:
        raise AnalysisError("That event is not recorded in this proceeding.")
    return event


@transaction.atomic
def create_proposition(*, proceeding: Proceeding, user, data: dict) -> FactualProposition:
    data = dict(data)
    text = (data.pop("text", "") or "").strip()
    if not text:
        raise AnalysisError("State the proposition.")
    advanced_by = party_in(proceeding, data.pop("advanced_by_id", None))
    paragraph = paragraph_in(proceeding, data.pop("paragraph_id", None))
    event = _event_in(proceeding, data.pop("event_id", None))
    link = data.pop("link", None)
    fields = {k: (v.strip() if isinstance(v, str) else v) for k, v in data.items() if k in EDITABLE}
    if paragraph is not None and not fields.get("original_text"):
        fields["original_text"] = paragraph.text
    # Lock the proceeding's propositions so two creates cannot take the same ID.
    existing = list(
        FactualProposition.objects.select_for_update().filter(proceeding=proceeding).values_list("local_id", flat=True)
    )
    prop = FactualProposition.objects.create(
        proceeding=proceeding, local_id=next_local_id(existing, "P", proceeding=proceeding), text=text, advanced_by=advanced_by,
        paragraph=paragraph, event=event, created_by=user, **fields,
    )
    if link:
        claim = ClaimIssue.objects.filter(proceeding=proceeding, local_id=link.get("claim")).first()
        if claim is None:
            raise AnalysisError("That allegation is not in this proceeding.", 404, "not_found")
        link_proposition(
            proposition=prop, claim=claim, element_id=link.get("element_id"), user=user,
            role=link.get("role") or ElementProposition.Role.SUPPORTS, reasoning=link.get("reasoning") or "",
        )
    return prop


@transaction.atomic
def update_proposition(*, proposition: FactualProposition, data: dict) -> FactualProposition:
    prop = FactualProposition.objects.select_for_update().get(id=proposition.id)
    data = dict(data)
    check_revision(prop, data.pop("revision", None))
    if "advanced_by_id" in data:
        prop.advanced_by = party_in(prop.proceeding, data.pop("advanced_by_id"))
    if "paragraph_id" in data:
        prop.paragraph = paragraph_in(prop.proceeding, data.pop("paragraph_id"))
    if "event_id" in data:
        prop.event = _event_in(prop.proceeding, data.pop("event_id"))
    for k, v in data.items():
        if k in EDITABLE:
            setattr(prop, k, v.strip() if isinstance(v, str) else v)
    if not prop.text:
        raise AnalysisError("State the proposition.")
    bump(prop)
    prop.save()
    return prop


def delete_proposition(proposition: FactualProposition) -> None:
    try:
        with transaction.atomic():
            proposition.delete()
    except ProtectedError as exc:
        raise AnalysisError(
            "Passages, reasoning steps or challenges still rely on this proposition. Remove those links first.", 409,
            "has_dependents"
        ) from exc


# ------------------------------------------------------------------ positions


def add_position(*, proposition: FactualProposition, user, data: dict) -> PropositionPosition:
    proceeding = proposition.proceeding
    party = party_in(proceeding, data.get("party_id"))
    if party is None:
        raise AnalysisError("Choose the party taking this position.")
    stance = data.get("stance")
    if stance not in Position.Stance.values:
        raise AnalysisError("Choose a stance.")
    paragraph = paragraph_in(proceeding, data.get("paragraph_id"))
    anchor = None
    if data.get("anchor_id"):
        anchor = Anchor.objects.select_related("version").filter(id=data["anchor_id"]).first()
        if anchor is None or not SourceScope(proceeding).anchor_visible(anchor):
            raise AnalysisError("That passage is not available in this proceeding.", 404, "not_found")
    try:
        with transaction.atomic():
            return PropositionPosition.objects.create(
                proposition=proposition, party=party, stance=stance, summary=(data.get("summary") or "").strip(),
                paragraph=paragraph, anchor=anchor, created_by=user,
            )
    except IntegrityError as exc:
        raise AnalysisError("That party's position at that paragraph is already recorded.", 409, "duplicate") from exc


def position_or_404(proceeding: Proceeding, position_id: int) -> PropositionPosition:
    pos = PropositionPosition.objects.filter(id=position_id, proposition__proceeding=proceeding).first()
    if pos is None:
        raise AnalysisError("No such position in this proceeding.", 404, "not_found")
    return pos


# ------------------------------------------------------------------ links to claims and elements


def link_proposition(
    *, proposition: FactualProposition, claim: ClaimIssue, user, element_id: int | None = None,
    role: str = ElementProposition.Role.SUPPORTS, reasoning: str = "",
) -> ElementProposition:
    if claim.proceeding_id != proposition.proceeding_id:
        raise AnalysisError("That allegation belongs to another proceeding.", 404, "not_found")
    element = None
    if element_id is not None:
        element = LegalElement.objects.filter(id=element_id, claim=claim).first()
        if element is None:
            raise AnalysisError("That element is not part of this allegation.")
    if role not in ElementProposition.Role.values:
        raise AnalysisError("Choose how the proposition bears on the issue.")
    try:
        with transaction.atomic():
            return ElementProposition.objects.create(
                claim=claim, element=element, proposition=proposition, role=role, reasoning=reasoning.strip(),
                created_by=user,
            )
    except IntegrityError as exc:
        raise AnalysisError("The proposition is already linked there.", 409, "duplicate") from exc


def link_or_404(proceeding: Proceeding, link_id: int) -> ElementProposition:
    link = ElementProposition.objects.select_related("claim", "element").filter(
        id=link_id, claim__proceeding=proceeding
    ).first()
    if link is None:
        raise AnalysisError("No such link in this proceeding.", 404, "not_found")
    return link


def update_link(*, link: ElementProposition, data: dict) -> ElementProposition:
    if "role" in data:
        if data["role"] not in ElementProposition.Role.values:
            raise AnalysisError("Choose how the proposition bears on the issue.")
        link.role = data["role"]
    if "reasoning" in data:
        link.reasoning = (data["reasoning"] or "").strip()
    if "review_status" in data:
        if data["review_status"] not in ReviewStatus.values:
            raise AnalysisError("Unknown review state.")
        link.review_status = data["review_status"]
    link.save()
    return link


# ------------------------------------------------------------------ payloads


def position_payload(pos: PropositionPosition, sc: SourceScope) -> dict:
    anchor = pos.anchor
    visible = anchor is not None and sc.anchor_visible(anchor)
    return {
        "id": pos.id,
        "party": party_payload(pos.party),
        "stance": pos.stance,
        "stance_label": pos.get_stance_display(),
        "summary": pos.summary,
        "paragraph": paragraph_payload(pos.paragraph),
        # A passage that is no longer permitted here is withheld, not deleted.
        "source": (
            {"anchor_id": anchor.id, "label": anchor.version.evidence_item.label, "version": anchor.version.number,
             "page_start": anchor.page_start}
            if visible else None
        ),
        "source_hidden": anchor is not None and not visible,
    }


def proposition_summary(prop: FactualProposition) -> dict:
    """The proposition's own fields, without evidence or positions."""
    event = prop.event
    return {
        "id": prop.id,
        "local_id": prop.local_id,
        "text": prop.text,
        "original_text": prop.original_text,
        "advanced_by": party_payload(prop.advanced_by),
        "paragraph": paragraph_payload(prop.paragraph),
        "event": (
            {"id": event.id, "description": event.description, "date_label": event.date_label} if event else None
        ),
        "review_status": prop.review_status,
        "dispute_state": prop.dispute_state,
        "dispute_label": prop.get_dispute_state_display(),
        "notes": prop.notes,
        "revision": prop.revision,
    }


def list_propositions(proceeding: Proceeding, query: str = "") -> list[dict]:
    qs = visible_propositions(proceeding).select_related(
        "advanced_by__party", "paragraph__version", "event"
    )
    tokens = query.lower().split()
    found = [prop for prop in qs
             if all(t in f"{prop.local_id} {prop.text} {prop.original_text}".lower() for t in tokens)]
    show_kept((found, "advanced_by"))
    return [proposition_summary(prop) for prop in found]


# ------------------------------------------------------------------ search


def search_provider(*, user, proceeding: Proceeding, query: str, normalized: str, limit: int) -> list[dict]:
    """Propositions are this proceeding's own work product; other proceedings never see them."""
    from caseorg_core.extraction.pdf import normalize_for_search

    tokens = normalized.split()
    if not tokens:
        return []
    hits = []
    for prop in visible_propositions(proceeding).exclude(
        review_status=ReviewStatus.REJECTED
    ):
        text = normalize_for_search(" ".join((prop.local_id, prop.text, prop.original_text, prop.notes)))
        if not all(t in text for t in tokens):
            continue
        hits.append({
            "kind": "proposition",
            "id": prop.id,
            "title": f"{prop.local_id} · {prop.text[:120]}",
            "snippet": prop.text[:240],
            "url": f"/c/{proceeding.code}/analysis/matrix?proposition={prop.local_id}",
            "score": sum(text.count(t) for t in tokens),
        })
        if len(hits) >= limit:
            break
    return hits
