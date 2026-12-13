"""A read-only chronology projection of pending, still-permitted fact suggestions."""

from collections import defaultdict

from django.db import transaction

from caseorg_core.ai.services.mention_candidates import find_dates
from caseorg_core.chronology.services import visible_events

from ..models import GraphSuggestion
from . import fact_grounding as grounding, suggestions
from .common import AnalysisError, check_revision

LIMIT = 120


def source_date(written: str) -> dict:
    match = next((m for m in find_dates(written) if m.start == 0 and m.end == len(written)), None)
    readings = list(match.readings) if match else []
    if match and len(readings) == 1 and match.precision in ("day", "month"):
        return {"written": written, "precision": match.precision, "sort": readings[0], "readings": readings}
    return {"written": written, "precision": "unplaced", "sort": None, "readings": readings}


@transaction.atomic
def propose_chronology(proceeding, user, local_id: str, *, revision: int, event=None, description=None):
    original = suggestions.suggestion_or_404(proceeding, local_id, lock=True)
    check_revision(original, revision)
    fact = suggestions.fact_payload(original, suggestions.ReadContext(proceeding, user))
    if original.kind != GraphSuggestion.Kind.PROPOSITION or original.status != GraphSuggestion.Status.PROPOSED or not fact:
        raise AnalysisError("This fact proposal is not available for chronology review.", 409, "fact_unavailable")
    if fact["kind"] != grounding.Kind.REPORTED_EVENT or fact["stance"] != grounding.Stance.REPORTED:
        raise AnalysisError("Only reported occurrences can be proposed as events or date assertions.")
    written = fact["fields"].get("date", "")
    if event and not written:
        raise AnalysisError("This passage did not supply a date to review.")
    if len(written) > suggestions.CAP_DATE_TEXT:
        raise AnalysisError("The date wording is too long to propose. Check the source.")
    inferred = source_date(written)
    precision = inferred["precision"]
    sort = inferred["sort"]
    date = {"precision": precision if sort else "unknown", "date_text": written}
    if sort:
        date["date_start"] = f"{sort}-01" if precision == "month" else sort
    payload = {"event": f"event:{event}", "date_text": written} if event else {"description": description}
    candidate = {
        "kind": GraphSuggestion.Kind.DATE_ASSERTION if event else GraphSuggestion.Kind.EVENT,
        "payload": {**payload, "date": date},
        "rationale": "Check whether this dated account refers to the event. Accepting is not a finding.",
        "citations": suggestions._citations_in(original),
        "idempotency_key": f"{original.idempotency_key}:{event or 'event'}",
    }
    if event and not visible_events(proceeding).filter(pk=event).exists():
        raise suggestions.not_found()
    made, _ = suggestions.propose(
        proceeding, user, candidate, origin=GraphSuggestion.Origin.AI, rule=grounding.SCHEMA,
        provider_name=original.provider_name, model_id=original.model_id, run_id=original.run_id,
        destination=original.destination, fact=original.payload["fact"],
    )
    if not made.citations_ok:
        raise AnalysisError("The original fact passage is no longer available.", 409, "fact_source_pinned")
    return made


def pending(proceeding, user) -> dict:
    qs = GraphSuggestion.objects.filter(proceeding=proceeding, rule=grounding.SCHEMA,
                                        status__in=suggestions.OPEN, kind=GraphSuggestion.Kind.PROPOSITION)
    ctx = suggestions.ReadContext(proceeding, user)
    items = []
    recent = list(qs.prefetch_related("citations__anchor__version__evidence_item")[:LIMIT + 1])
    for proposal in recent[:LIMIT]:
        fact = suggestions.fact_payload(proposal, ctx)
        if fact is None:
            continue
        fields = fact["fields"]
        date = source_date(fields.get("deadline" if fact["kind"] == grounding.Kind.DEADLINE else "date", ""))
        items.append({"id": proposal.local_id, "label": grounding.review_label(fact), "kind": fact["kind"],
                      "action": fields["action"], "date": date,
                      "attribution": fields.get("attribution", "")})

    days = {row["date"]["sort"] for row in items if row["date"]["precision"] == "day"}
    nearby = defaultdict(list)
    if days:
        events = visible_events(proceeding).filter(date_start__in=days, precision="day").order_by("date_start", "id")
        for pk, start, description in events.values_list("pk", "date_start", "description")[:LIMIT]:
            matches = nearby[start.isoformat()]
            if len(matches) < 3:
                matches.append({"id": pk, "label": suggestions.short(description)})
    items.sort(key=lambda row: (row["date"]["sort"] is None, row["date"]["sort"] or "", row["id"]))
    for row in items:
        row["possible_duplicates"] = nearby.get(row["date"]["sort"], [])
    return {"results": items, "limited": len(recent) > LIMIT}
