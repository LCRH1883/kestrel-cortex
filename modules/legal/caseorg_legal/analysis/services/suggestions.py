"""Graph suggestions: provider-neutral candidates, server-side resolution, the review queue.

A suggestion is a candidate, never a record. The same candidate schema serves AI tools, deterministic rules,
imports and the API::

    {"kind": "<kind>", "payload": {...}, "rationale": "...", "unresolved_questions": ["..."],
     "citations": [{"ref": "anchor:52", "role": "supports"}], "idempotency_key": "..."}

References are opaque strings (``event:<id>``, ``anchor:<id>``, ``use:<id>``, ``incident:<local id>``,
``claim:<local id>``, ``element:<id>``, ``prop:<local id>``, ``inference:<local id>``, ``item:<label>``,
``party:<proceeding-party id>``). The normalised payload keeps them in canonical form (local ids for incidents,
claims, propositions and steps; numeric ids otherwise; the label for items), so ``Resolver.check`` can resolve them
again at accept time.

Validation outcome:
- a shape error (unknown key, missing field, bad choice, bad date, malformed reference) refuses the call
  (``AnalysisError`` 400, code ``invalid``);
- a reference problem (unknown, hidden, foreign, not permitted for the destination, wrong kind) does not: the
  suggestion is stored with ``problems`` and cannot be accepted until edited. Unknown and hidden references get the
  same generic message, so a problem never confirms that a hidden record exists.

Quotes are always the cited anchor's own text, resolved here; the proposer's wording is never stored as a quote.
Everything shown is re-checked at read time: a citation whose passage became hidden reads as unresolved, without its
quote, and the preview never names a record that is not visible now.

Accepting calls ``suggestion_accept.accept(suggestion, user)`` inside one transaction. The created
record keeps its normal defaults; accepting is not a finding and never widens permission.

Placeholders: ``prop:SG<n>`` and ``inference:SG<n>`` stand for the record a still-open suggestion of the right kind
(``proposition`` / ``inference``) would create (the Argdown import writes them for new statements and chained
steps). Until then they are a problem that names the suggestion and its status (a suggestion is never hidden from
its own queue); any other unresolved reference keeps the generic message. When the suggestion is accepted, every
other open suggestion of the proceeding that refers to the placeholder gets it replaced by the created record's
reference (``prop:P9``), is re-validated and bumps its revision, and a status-preserving history row says so in
words. It keeps its status and is never accepted automatically.
"""

from __future__ import annotations

from django.db import IntegrityError, transaction
from django.utils import timezone

from caseorg_core.cases.models import Proceeding
from caseorg_core.review import policy

from ..models import GraphSuggestion, SuggestionCitation, SuggestionReview
from .common import AnalysisError, bump, check_revision, next_local_id
from .suggestion_fields import (  # noqa: F401
    ACTIONS, CANDIDATE_KEYS, CAP_DATE_TEXT, CAP_DESCRIPTION, CAP_EXPLANATION, CAP_KEY, CAP_LABEL, CAP_NOTE,
    CAP_QUESTION, CAP_RATIONALE, CAP_REF, CAP_TERM, CAP_TEXT, CAUSAL, CITABLE, CITATION_KEYS, DATE_KEYS,
    EDITABLE, LOCAL_ID_KINDS, MAX_ALTERNATIVES, MAX_CITATIONS, MAX_ELEMENTS, MAX_GROUPS, MAX_ITEMS,
    MAX_PREMISES, MAX_QUESTIONS, NOT_FOUND, OPEN, PLACEHOLDER_KINDS, PREFIX, REF_KINDS, RE_PLACEHOLDER,
    TRANSITIONS, Kind, Origin, Resolved, Resolver, Role, Status, _choice, _date, _keys, _list, _or, _pages,
    _ref_field, _sg_words, _shape, _strings, _text, accepted_ref, date_label, not_found, parse_ref,
    placeholder_message, placeholder_suggestion, reader_href, short, unavailable_message,
)
from .suggestion_payloads import (  # noqa: F401
    PAYLOADS, SEARCH_TARGETS, _CONCLUSION_KINDS, _PREMISE_KINDS, CitationRow, Validated, _citations, _dedupe,
    _payload_claim_event, _payload_common_origin, _payload_date_assertion, _payload_event,
    _payload_event_relation, _payload_incident_link, _payload_inconsistency, _payload_inference,
    _payload_key_event, _payload_proposition, _payload_search_term, _require_citations, _typed_ref, validate,
)
from .suggestion_views import (  # noqa: F401
    HIDDEN_CITATION, ReadContext, _accepted_payload, _citations_ok_now, _comparison_unavailable, _date_choices,
    _editable_fields, _hidden_citations, _left_out, _origin_label, _payload_refs, _problems_now,
    _unavailable_title, citation_payload, describe, detail_payload, fact_payload, inference_references,
    review_row, summary_payload,
)

LIST_LIMIT = 500


def _write_citations(s: GraphSuggestion, rows: list[CitationRow]) -> None:
    s.citations.all().delete()
    SuggestionCitation.objects.bulk_create([
        SuggestionCitation(suggestion=s, anchor=c.anchor, reference=c.reference[:CAP_REF], role=c.role,
                           quote=c.quote if c.resolved else "", resolved=c.resolved, problem=c.problem[:300],
                           order=i)
        for i, c in enumerate(rows)
    ])


def _citations_in(s: GraphSuggestion) -> list[dict]:
    """Stored citations as candidate input, for re-validation."""
    from . import link_timeline, timeline_discovery
    if s.kind == Kind.CLAIM_EVENT or s.rule in (link_timeline.RULE, timeline_discovery.RULE):
        return [{"ref": f"anchor:{c.anchor_id}" if c.anchor_id else c.reference, "role": c.role}
                for c in s.citations.all()]
    return [{"ref": c.reference, "role": c.role} for c in s.citations.all()]


# ------------------------------------------------------------------ propose


def propose(proceeding: Proceeding, user, candidate, *, origin: str, rule: str = "", provider_name: str = "",
            model_id: str = "", run_id: str = "", destination: str = policy.UI,
            fact: dict | None = None) -> tuple[GraphSuggestion, bool]:
    """Validate, resolve and store one candidate. Returns ``(suggestion, created)``.

    Same ``idempotency_key`` in the proceeding -> ``(existing, False)``, nothing re-validated or changed.
    Shape errors raise ``AnalysisError`` (400, code ``invalid``); reference problems are stored on the suggestion
    (``citations_ok`` / ``problems``) and never confirm whether a hidden record exists.
    """
    if origin not in Origin.values:
        raise _shape(f"Unknown origin {origin!r}.")
    if destination not in policy.DESTINATIONS:
        raise _shape(f"Unknown destination {destination!r}.")
    key = candidate.get("idempotency_key") if isinstance(candidate, dict) else None
    if isinstance(key, str) and key.strip():
        existing = GraphSuggestion.objects.filter(proceeding=proceeding, idempotency_key=key.strip()).first()
        if existing is not None:
            return existing, False
    v = validate(proceeding, user, candidate, destination=destination)
    if "answer" in v.payload and rule != "statement-answer-v1":
        raise _shape("An answer about two statements is suggested on the statement comparison only.")
    payload = {**v.payload, "fact": fact} if fact is not None else v.payload
    try:
        with transaction.atomic():
            taken = list(GraphSuggestion.objects.select_for_update().filter(proceeding=proceeding)
                         .values_list("local_id", flat=True))
            s = GraphSuggestion.objects.create(
                proceeding=proceeding, local_id=next_local_id(taken, PREFIX, proceeding=proceeding), kind=v.kind,
                payload=payload, rationale=v.rationale, unresolved_questions=v.unresolved_questions,
                status=Status.PROPOSED, citations_ok=v.citations_ok, problems=v.problems, origin=origin,
                rule=(rule or "")[:60], provider_name=(provider_name or "")[:120], model_id=(model_id or "")[:200],
                run_id=(run_id or "")[:160], destination=destination, idempotency_key=v.idempotency_key,
                created_by=user,
            )
            _write_citations(s, v.citations)
    except IntegrityError:
        # A concurrent proposal with the same key won the race.
        if v.idempotency_key:
            existing = GraphSuggestion.objects.filter(proceeding=proceeding, idempotency_key=v.idempotency_key).first()
            if existing is not None:
                return existing, False
        raise
    return s, True


# ------------------------------------------------------------------ reads


def visible_queue(proceeding, user):
    """Pinned rule proposals depend on their particular acquisition."""
    from . import link_timeline, timeline_discovery

    base = GraphSuggestion.objects.filter(proceeding=proceeding)
    from . import claim_events
    ctx = ReadContext(proceeding, user)
    special = (base.filter(rule__in=(link_timeline.RULE, timeline_discovery.RULE)) | base.filter(kind=Kind.CLAIM_EVENT)).select_related(
        "proceeding").prefetch_related("citations__anchor__version")
    hidden = [s.pk for s in special if not claim_events.available(s, ctx)]
    return base.exclude(pk__in=hidden)


def _qs():
    return GraphSuggestion.objects.select_related("created_by", "reviewed_by").prefetch_related(
        "citations__anchor__version__evidence_item", "reviews__reviewer"
    )


def suggestion_or_404(proceeding: Proceeding, local_id: str, *, lock: bool = False) -> GraphSuggestion:
    if lock:
        # Rule publishers lock the case before the grants and suggestion rows.
        Proceeding.objects.select_for_update(no_key=True).get(pk=proceeding.pk)
    qs = GraphSuggestion.objects.select_for_update() if lock else _qs()
    s = qs.filter(proceeding=proceeding, local_id=local_id).first()
    if s is None:
        raise not_found()
    return s


def detail(proceeding: Proceeding, user, local_id: str) -> dict:
    s = suggestion_or_404(proceeding, local_id)
    return detail_payload(s, ReadContext(proceeding, user))


def list_suggestions(proceeding: Proceeding, user, *, status: str | None = "proposed", kind: str | None = None,
                     origin: str | None = None, include_waiting: bool = False) -> dict:
    status = status or Status.PROPOSED
    if status != "all" and status not in Status.values:
        raise _shape(f"'status' must be one of: all, {', '.join(Status.values)}.")
    if kind and kind not in Kind.values:
        raise _shape(f"'kind' must be one of: {', '.join(Kind.values)}.")
    if origin and origin not in Origin.values:
        raise _shape(f"'origin' must be one of: {', '.join(Origin.values)}.")
    base = visible_queue(proceeding, user)
    if kind:
        base = base.filter(kind=kind)
    if origin:
        base = base.filter(origin=origin)
    counts = {st: 0 for st in Status.values}
    for st in base.values_list("status", flat=True):
        counts[st] += 1
    qs = _qs().filter(id__in=base.values("id"))
    if status != "all":
        qs = qs.filter(status=status)
    rows = list(qs.order_by("-created_at", "-id")[: LIST_LIMIT + 1])
    listed = rows[:LIST_LIMIT]
    if include_waiting and len(rows) > LIST_LIMIT:
        waiting = qs.filter(status__in=[Status.PROPOSED, Status.NEEDS_SOURCES, Status.UNRESOLVED])
        listed.extend(waiting.exclude(pk__in=[s.pk for s in listed]))
    ctx = ReadContext(proceeding, user)
    return {"results": [summary_payload(s, ctx) for s in listed], "counts": counts,
            "truncated": sum(counts.values()) > len(listed) if status == "all" else len(rows) > LIST_LIMIT}


# ------------------------------------------------------------------ edit and review


def _merged_candidate(s: GraphSuggestion, *, payload_patch: dict | None = None, rationale=None,
                      citations=None, questions=None) -> dict:
    payload = dict(s.payload or {})
    payload.pop("fact", None)
    if payload_patch:
        for k, v in payload_patch.items():
            if v is None:
                payload.pop(k, None)
            else:
                payload[k] = v
    return {
        "kind": s.kind,
        "payload": payload,
        "rationale": s.rationale if rationale is None else rationale,
        "unresolved_questions": s.unresolved_questions if questions is None else questions,
        "citations": _citations_in(s) if citations is None else citations,
    }


def _changes(s: GraphSuggestion, v: Validated) -> dict:
    out = {}
    old = {key: val for key, val in (s.payload or {}).items() if key != "fact"}
    for k in sorted(set(old) | set(v.payload)):
        if old.get(k) != v.payload.get(k):
            out[k] = [old.get(k), v.payload.get(k)]
    if s.rationale != v.rationale:
        out["rationale"] = [s.rationale, v.rationale]
    if (s.unresolved_questions or []) != v.unresolved_questions:
        out["unresolved_questions"] = [s.unresolved_questions or [], v.unresolved_questions]
    old_c = _citations_in(s)
    new_c = [{"ref": c.reference, "role": c.role} for c in v.citations]
    if old_c != new_c:
        out["citations"] = [old_c, new_c]
    return out


def _apply(s: GraphSuggestion, v: Validated, *, rewrite_citations: bool) -> None:
    fact = (s.payload or {}).get("fact")
    s.payload = {**v.payload, "fact": fact} if fact is not None else v.payload
    s.rationale = v.rationale
    s.unresolved_questions = v.unresolved_questions
    s.problems = v.problems
    s.citations_ok = v.citations_ok
    if rewrite_citations:
        _write_citations(s, v.citations)


def update(proceeding: Proceeding, user, local_id: str, data: dict) -> GraphSuggestion:
    """PATCH ``{revision, rationale?, payload?, citations?, unresolved_questions?}`` while open; re-validates under
    the UI destination (the user acting on their own working analysis)."""
    if not isinstance(data, dict):
        raise _shape("Send an object.")
    _keys(data, {"revision", "rationale", "payload", "citations", "unresolved_questions"}, "the update")
    if data.get("payload") is not None and not isinstance(data["payload"], dict):
        raise _shape("'payload' must be an object.")
    with transaction.atomic():
        s = suggestion_or_404(proceeding, local_id, lock=True)
        from . import claim_events, link_timeline, timeline_discovery
        if not claim_events.available(s, ReadContext(proceeding, user), lock=True):
            raise not_found()
        if s.rule in (link_timeline.RULE, claim_events.RULE, timeline_discovery.RULE):
            raise AnalysisError("The source for this suggestion is pinned.", 409, "source_pinned")
        check_revision(s, data.get("revision"))
        if s.status not in OPEN:
            raise AnalysisError(f"This suggestion was {s.get_status_display().lower()} and can no longer be edited."
                                + (" Reopen it first." if s.status == Status.REJECTED else ""), 409, "read_only")
        if (s.payload or {}).get("fact") and data.get("citations") is not None:
            raise AnalysisError("A fact proposal's source cannot be replaced.", 400, "fact_source_pinned")
        v = validate(proceeding, user, _merged_candidate(
            s, payload_patch=data.get("payload"), rationale=data.get("rationale"), citations=data.get("citations"),
            questions=data.get("unresolved_questions")), destination=policy.UI)
        changes = _changes(s, v)
        # Always store the fresh resolution (a passage may have become visible or hidden since).
        _apply(s, v, rewrite_citations=True)
        if changes:
            s.edited = True
        bump(s)
        s.save()
        if changes:
            SuggestionReview.objects.create(suggestion=s, reviewer=user, from_status=s.status, to_status=s.status,
                                            note="Edited", changes=changes)
    return suggestion_or_404(proceeding, local_id)


def _accept(suggestion: GraphSuggestion, user):
    """Per-kind record creation from ``suggestion_accept`` (lazy import)."""
    try:
        from . import suggestion_accept
    except ImportError as exc:
        raise AnalysisError("Accepting suggestions is not available yet.", 501, "not_available") from exc
    return suggestion_accept.accept(suggestion, user)


def _swap(value, kind: str, old: str, new: str):
    """``value`` with every ``kind:old`` reference (opaque string or ``{kind, id}``) pointing at ``new`` instead."""
    if isinstance(value, str):
        return f"{kind}:{new}" if value.strip() == f"{kind}:{old}" else value
    if isinstance(value, list):
        return [_swap(v, kind, old, new) for v in value]
    if isinstance(value, dict):
        k = {"proposition": "prop"}.get(value.get("kind"), value.get("kind"))
        ident = value.get("id")
        if k == kind and isinstance(ident, str) and ident.strip() in (old, f"{kind}:{old}"):
            return {**value, "id": new}
        return {key: _swap(v, kind, old, new) for key, v in value.items()}
    return value


def replace_placeholders(proceeding: Proceeding, user, accepted: GraphSuggestion) -> list[str]:
    """After ``accepted`` was accepted: point every other open suggestion's ``prop:SG<n>`` / ``inference:SG<n>``
    placeholder for it at the created record. Each one is re-validated, its revision bumped and a status-preserving
    history row added; none changes status or is accepted. Returns the local ids changed.

    A suggestion whose payload would no longer validate after the replacement is left as it was (its placeholder
    then reads "was accepted as prop:P9; choose prop:P9").
    """
    made = accepted_ref(accepted)
    if made is None:
        return []
    kind, new = made.split(":", 1)
    old = accepted.local_id
    needle = old
    ids = [i for i, payload in GraphSuggestion.objects.filter(proceeding=proceeding, status__in=OPEN)
           .exclude(id=accepted.id).values_list("id", "payload")
           if needle in str(payload) and _swap(payload, kind, old, new) != payload]
    changed = []
    for o in GraphSuggestion.objects.select_for_update().filter(id__in=ids, status__in=OPEN).order_by("id"):
        payload = _swap(o.payload or {}, kind, old, new)
        if payload == o.payload:
            continue
        try:
            v = validate(proceeding, user, _merged_candidate(o, payload_patch=payload), destination=policy.UI)
        except AnalysisError:
            continue
        changes = _changes(o, v)
        _apply(o, v, rewrite_citations=True)
        o.edited = True
        bump(o)
        o.save()
        SuggestionReview.objects.create(
            suggestion=o, reviewer=user, from_status=o.status, to_status=o.status,
            note=f"Reference {kind}:{old} replaced by {made} when {old} was accepted", changes=changes,
        )
        changed.append(o.local_id)
    return changed


def _problem_text(problems: list[dict]) -> str:
    msgs = [p.get("message", "") for p in problems if p.get("message")]
    return " ".join(msgs[:5]) + (f" (and {len(msgs) - 5} more)" if len(msgs) > 5 else "")


def rejected_reasons(proceeding: Proceeding, limit: int) -> list[tuple]:
    """Rejected suggestions with a reason, newest first, for ``caseorg_core.ai.services.rejections``."""
    rows = (GraphSuggestion.objects.filter(proceeding=proceeding, status=Status.REJECTED)
            .exclude(reject_reason="").order_by("-reviewed_at", "-id")[:limit])
    return [(s.reviewed_at, f"{s.get_kind_display()} {s.local_id}", s.reject_reason) for s in rows]


def review(proceeding: Proceeding, user, local_id: str, data: dict) -> GraphSuggestion:
    """POST ``{revision, action, note?, edits?}``. Accept runs the ACCEPT service in the same transaction."""
    if not isinstance(data, dict):
        raise _shape("Send an object.")
    _keys(data, {"revision", "action", "note", "edits"}, "the review")
    action = data.get("action")
    if action not in ACTIONS:
        raise _shape(f"'action' must be one of: {', '.join(ACTIONS)}.")
    note = data.get("note")
    if note is not None and not isinstance(note, str):
        raise _shape("'note' must be text.")
    note = (note or "").strip()
    if len(note) > CAP_NOTE:
        raise _shape(f"Keep the note under {CAP_NOTE} characters.")
    edits = data.get("edits")
    if edits is not None:
        if action != "accept":
            raise _shape("Edits can only be sent with accept; use the edit form otherwise.")
        if not isinstance(edits, dict):
            raise _shape("'edits' must be an object.")
    allowed_from, to_status, needs_note = TRANSITIONS[action]
    with transaction.atomic():
        s = suggestion_or_404(proceeding, local_id, lock=True)
        from . import claim_events
        if not claim_events.available(s, ReadContext(proceeding, user), lock=True):
            raise not_found()
        check_revision(s, data.get("revision"))
        if s.status not in allowed_from:
            if s.status == Status.ACCEPTED:
                msg = "This suggestion was accepted; it is read-only."
            elif action == "accept":
                msg = (f"This suggestion is {s.get_status_display().lower()}; reopen it before accepting.")
            else:
                msg = f"A suggestion that is {s.get_status_display().lower()} cannot be changed that way."
            raise AnalysisError(msg, 409, "invalid_transition")
        if needs_note and not note:
            raise AnalysisError("Add a note saying why.", 400, "note_required")
        from_status = s.status
        changes: dict = {}
        if action == "accept":
            if (s.payload or {}).get("fact") and fact_payload(s, ReadContext(proceeding, user)) is None:
                raise AnalysisError("The original fact passage is no longer available.", 409, "fact_source_pinned")
            edits = dict(edits or {})
            editable = set(_editable_fields(s))
            bad = sorted(set(edits) - editable)
            if bad:
                raise _shape(f"These fields cannot be edited here: {', '.join(bad)}.")
            rationale = edits.pop("rationale", None)
            if rationale is not None and not isinstance(rationale, str):
                raise _shape("'rationale' must be text.")
            v = validate(proceeding, user, _merged_candidate(s, payload_patch=edits, rationale=rationale),
                         destination=policy.UI)
            if v.problems or not v.citations_ok:
                raise AnalysisError("This suggestion cannot be accepted until its problems are resolved: "
                                    + _problem_text(v.problems), 400, "has_problems")
            changes = _changes(s, v)
            if changes:
                _apply(s, v, rewrite_citations=False)
                s.edited = True
                s.save()
            kind, rec_id, label, href = _accept(s, user)
            s.accepted_kind, s.accepted_id = kind, rec_id
            changes["accepted"] = [None, {"kind": kind, "id": rec_id, "label": label, "href": href}]
        s.status = to_status
        s.reviewed_by = user
        s.reviewed_at = timezone.now()
        if action == "reject":
            s.reject_reason = note
        elif action == "reopen":
            s.reject_reason = ""
        bump(s)
        s.save()
        SuggestionReview.objects.create(suggestion=s, reviewer=user, from_status=from_status, to_status=to_status,
                                        note=note, changes=changes)
        if action == "accept":
            replace_placeholders(proceeding, user, s)
    return suggestion_or_404(proceeding, local_id)
