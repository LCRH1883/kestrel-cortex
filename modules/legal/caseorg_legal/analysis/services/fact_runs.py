"""Bounded, resumable local document extraction into the existing review queue."""

import hashlib
import json
import uuid

from django.db import transaction

from caseorg_core.ai.services import left_out, sent
from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.services import AnchorError, Segment, create_text_anchor
from caseorg_core.review import policy

from ..models import GraphSuggestion, SuggestionRun
from . import fact_fields, fact_grounding as grounding, fact_model, fact_sources, suggestions
from .common import AnalysisError

SCOPE = "document_facts"
MAX_WINDOWS = 4


def start(proceeding: Proceeding, user, *, label="", version=None, continue_run="") -> SuggestionRun:
    from .suggestion_runs import enqueue

    if fact_model.configured_model() is None:
        raise AnalysisError("Local fact extraction is not enabled.", 503, "fact_disabled")
    if continue_run:
        existing = SuggestionRun.objects.filter(proceeding=proceeding, run_id=continue_run,
                                                status=SuggestionRun.Status.DONE, scope__kind=SCOPE).first()
        if existing is None or not existing.scope.get("next"):
            raise AnalysisError("No remaining source windows for that scan.", 404, "fact_no_continuation")
        chosen, reading = fact_sources.reading(user, proceeding, version_id=existing.scope["id"],
                                               expected_run_id=existing.scope["reading"])
        cursor = existing.scope["next"]
    else:
        chosen, reading = fact_sources.reading(user, proceeding, label=label, number=version)
        first = fact_sources.source_blocks(chosen, reading, proceeding).order_by("order").values_list("pk", flat=True).first()
        if first is None:
            raise AnalysisError("There is no citable text for local fact extraction.", 409, "empty_source")
        cursor = {"block": first, "start": 0}
    run = SuggestionRun.objects.create(
        proceeding=proceeding, run_id=f"sg-facts-{uuid.uuid4().hex[:12]}", destination=policy.LOCAL_AI,
        scope={"kind": SCOPE, "id": chosen.pk, "reading": reading.pk, "cursor": cursor}, created_by=user,
    )
    transaction.on_commit(lambda: enqueue(run.run_id))
    return run


def _next(proceeding, version, reading, source: fact_sources.FactSource) -> dict | None:
    if source.next_start is not None:
        return {"block": source.window.block_id, "start": source.next_start}
    order = reading.blocks.values_list("order", flat=True).get(pk=source.window.block_id)
    next_id = (fact_sources.source_blocks(version, reading, proceeding).filter(order__gt=order).order_by("order", "pk")
               .values_list("pk", flat=True).first())
    return {"block": next_id, "start": 0} if next_id is not None else None


def _anchor(user, version, reading, span: grounding.SourceSpan):
    locator = reading.blocks.filter(pk=span.block_id).values("block_key", "page").first()
    if locator is None:
        raise fact_sources.changed()
    segment = Segment(start=span.start, end=span.end, block=locator["block_key"] or None, page=locator["page"])
    try:
        anchor = create_text_anchor(version=version, run=reading, segments=[segment], user=user)
    except AnchorError:
        raise fact_sources.changed() from None
    saved, = anchor.segments
    if (saved["block_id"], saved["start"], saved["end"], anchor.quote) != (
        span.block_id, span.start, span.end, span.text,
    ):
        raise fact_sources.changed()
    return anchor


def _key(source, claim: grounding.GroundedClaim) -> str:
    # Use the assertion offsets, not the chosen surrounding quote, to dedupe overlap.
    bits = (source.version_id, source.run_id, claim.evidence.block_id, claim.kind, claim.stance,
            sorted((name, span.start, span.end) for name, span in claim.fields.items()))
    return f"{grounding.SCHEMA}:{hashlib.sha256(json.dumps(bits).encode()).hexdigest()}"


def _propose(run, version, reading, source, claim, anchors, model):
    key = _key(source, claim)
    if GraphSuggestion.objects.filter(proceeding=run.proceeding, idempotency_key=key).exists():
        return
    span = claim.evidence
    coords = (span.block_id, span.start, span.end)
    if coords not in anchors:
        anchors[coords] = _anchor(run.created_by, version, reading, span)
    anchor = anchors[coords]
    fact = {"kind": claim.kind, "stance": claim.stance, "fields": {
        name: [field.start - span.start, field.end - span.start] for name, field in claim.fields.items()
    }}
    literal = fact_fields.literal_event(source.window.text) is not None
    if claim.quote_check != grounding.quote_check.MATCHES:
        fact.update(quote_check=claim.quote_check, ai_quote=claim.ai_quote[:500])
    proposal, created = suggestions.propose(
        run.proceeding, run.created_by, {
            "kind": GraphSuggestion.Kind.PROPOSITION, "payload": {"text": grounding.review_label(fact)},
            "rationale": "Check the source wording and attribution. A proposed fact is not an established event.",
            "idempotency_key": key, "citations": [{"ref": f"anchor:{anchor.pk}", "role": "describes"}],
        },
        origin=GraphSuggestion.Origin.RULE if literal else GraphSuggestion.Origin.AI,
        destination=policy.LOCAL_AI, rule=grounding.SCHEMA,
        provider_name="" if literal else model.name,
        model_id="" if literal else model.model_id, run_id=run.run_id,
        fact=fact,
    )
    if created and not proposal.citations_ok:
        raise fact_sources.changed()


def _context(source) -> tuple:
    """The words around a window that are sent with it, without any that give orders to an AI."""
    rows = source.context
    if source.kind == fact_sources.Kind.CHAT:
        # Messages are read in order, so nothing before one that was left out is kept either.
        after = max((i + 1 for i, row in enumerate(rows) if _orders(row)), default=0)
        return rows[after:] if after < len(rows) else ()
    return tuple(row for row in rows if not _orders(row))


def _orders(row) -> bool:
    return any(left_out.spans(text) for text in row if text)


def execute(run: SuggestionRun) -> dict:
    """Keep the entire bounded batch off the queue if any output, reading or grant changes."""
    model = fact_model.configured_model()
    if model is None or run.destination != policy.LOCAL_AI:
        raise AnalysisError("Local fact extraction is not enabled.", 503, "fact_disabled")
    model.check_model()
    user, proceeding = run.created_by, run.proceeding
    selection = {"version_id": run.scope["id"], "expected_run_id": run.scope["reading"]}
    cursor = run.scope["cursor"]
    replies = []
    logged = False
    unread = []
    try:
        for _ in range(MAX_WINDOWS):
            version, reading = fact_sources.reading(user, proceeding, **selection)
            source = fact_sources.read_window(user, proceeding, block_id=cursor["block"], start=cursor["start"],
                                              **selection)
            output = {"schema": grounding.SCHEMA, "claims": []}
            text = source.window.text
            page = reading.blocks.values_list("page", flat=True).get(pk=cursor["block"])
            place = {"label": version.evidence_item.label, "version": version.number, "page": page}
            literal = fact_fields.literal_event(text) is not None  # read by a rule, without AI
            left = [] if literal else left_out.split([{**place, "quote": text, "block_id": cursor["block"],
                                                       "offset": source.window.start}])[1]
            unread += left
            if text.strip() and not left:
                if not logged and not fact_fields.literal_event(source.window.text):
                    sent.record(user, model, "document_fact_extraction", proceeding=proceeding, run_id=run.run_id)
                    logged = True
                context = _context(source)
                if len(context) < len(source.context) and not literal:
                    unread.append(place)
                options = {"context": context} if context else {}
                if source.kind in fact_sources.SPREADSHEET_KINDS:
                    options["exact"] = True
                output = model.extract(source.window.text, **options)
            # Stop at the first invalid reply instead of sending more evidence.
            fact_sources.validate_reply(user, proceeding, source, output, example_passages=fact_model.EXAMPLE_PASSAGES)
            replies.append((source, output))
            cursor = _next(proceeding, version, reading, source)
            if cursor is None:
                break
        model.check_model()
        with transaction.atomic():
            version, reading = fact_sources.reading(user, proceeding, **selection)
            anchors = {}
            for source, output in replies:
                claims = fact_sources.validate_reply(user, proceeding, source, output,
                                                     example_passages=fact_model.EXAMPLE_PASSAGES)
                for claim in claims:
                    _propose(run, version, reading, source, claim, anchors, model)
    except grounding.GroundingError as exc:
        raise AnalysisError("The local model returned an ungrounded result; no proposals were saved.",
                            422, "fact_invalid_output") from exc
    return {**run.scope, "next": cursor, **({"left_out": pages} if (pages := left_out.listed(unread)) else {})}
