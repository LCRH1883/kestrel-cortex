"""How a suggestion is shown: every source is checked again for the reader."""

from __future__ import annotations

from functools import cached_property
from urllib.parse import quote as urlquote

from caseorg_core.ai.services import from_scan
from caseorg_core.cases.models import Proceeding
from caseorg_core.chronology.models import EventRelation
from caseorg_core.review import policy
from caseorg_core.transcripts import places

from ..models import (
    GraphSuggestion, IncidentEvent, PremiseGroup, SearchTerm, StatementPairAnswer, SuggestionCitation,
    SuggestionReview, SuggestionRun,
)
from .common import AnalysisError, text_place
from .origins import OriginIndex, rule_candidate_key
from .suggestion_fields import (
    CAP_REF, EDITABLE, OPEN, Kind, Origin, Resolver, Status, _sg_words, date_label, parse_ref, reader_href,
    short, unavailable_message,
)


def _origin_label(s: GraphSuggestion) -> str:
    if s.origin == Origin.AI:
        label = f"AI: {s.provider_name or 'unnamed provider'}"
        return label + (f" (run {s.run_id})" if s.run_id else "")
    if s.origin == Origin.RULE:
        return f"Rule: {(s.rule or 'unnamed').replace('_', ' ')}"
    return "Import"


class ReadContext:
    """Per-request read state: UI visibility, re-checked now."""

    def __init__(self, proceeding: Proceeding, user=None):
        self.proceeding = proceeding
        self.r = Resolver(proceeding, user, policy.UI)

    @cached_property
    def origins(self) -> OriginIndex:
        return OriginIndex(self.proceeding, self.r.sc)

    def citation_visible(self, c: SuggestionCitation) -> bool:
        return c.resolved and c.anchor is not None and self.r.sc.anchor_visible(c.anchor)

    def thing(self, ref) -> tuple[str, str]:
        """(label, href) of a reference if visible now, else a neutral placeholder."""
        if not ref:
            return "", ""
        try:
            res = self.r.resolve(ref)
        except AnalysisError:
            res = None
        if res is None:
            sg = self._placeholder(ref)
            if sg is not None:
                words = ("source passage unavailable" if (sg.payload or {}).get("fact")
                         and fact_payload(sg, self) is None else _sg_words(sg))
                return (f"{sg.local_id} · {words} (suggestion, {sg.get_status_display().lower()})",
                        f"/c/{urlquote(self.proceeding.code, safe='')}/analysis/suggestions?status=all"
                        f"&sel={urlquote(sg.local_id, safe='')}")
            return "a record not available here", ""
        return self.r.label(res), self.r.href(res)

    def _placeholder(self, ref) -> GraphSuggestion | None:
        try:
            kind, ident = parse_ref(ref)
        except AnalysisError:
            return None
        return self.r.placeholder(kind, ident)

    def problem(self, ref, kinds) -> str:
        """Why a reference does not resolve now ("" when it does), with the same wording validation stores."""
        problems: list[dict] = []
        try:
            self.r.check(ref, kinds, problems)
        except AnalysisError:
            return unavailable_message(str(ref)[:CAP_REF])
        return problems[0]["message"] if problems else ""

    def all_visible(self, refs) -> bool:
        for ref in refs:
            try:
                if self.r.resolve(ref) is None:
                    return False
            except AnalysisError:
                return False
        return True


def _payload_refs(kind: str, p: dict) -> list[str]:
    out = []
    for k in ("event", "from_event", "to_event", "claim", "element", "incident", "target", "a", "b"):
        if isinstance(p.get(k), str) and p.get(k):
            out.append(p[k])
    for k in ("items", "elements"):
        out += [v for v in p.get(k) or [] if isinstance(v, str)]
    if kind == Kind.INFERENCE:
        c = p.get("conclusion") or {}
        if c.get("kind"):
            out.append(f"{c['kind']}:{c.get('id')}")
        for g in p.get("groups") or []:
            out += [f"{q['kind']}:{q.get('id')}" for q in g.get("premises") or [] if q.get("kind")]
    return out


def describe(s: GraphSuggestion, ctx: ReadContext) -> tuple[str, list[dict]]:
    """Plain-words title and preview rows of what accepting would create (only visible records are named)."""
    p = s.payload or {}
    rows: list[dict] = []

    def row(label: str, value: str, href: str = "") -> None:
        if value:
            rows.append({"label": label, "value": value, **({"href": href} if href else {})})

    def ref_row(label: str, ref) -> str:
        name, href = ctx.thing(ref)
        row(label, name, href)
        return name

    k = s.kind
    if k == Kind.EVENT:
        from . import link_timeline, timeline_discovery, timeline_titles
        name = timeline_titles.suggestion_title(s) if s.rule == timeline_discovery.RULE else p.get("description", "")
        title = f"New event: {short(name, 80)}"
        description = p.get("description", "")
        if s.rule == timeline_discovery.RULE:
            row("Creates", "One event with one account from the passage. Any separate date citation stays with this suggestion.")
            description = timeline_titles.event_description(p)
        elif s.rule == link_timeline.RULE:
            row("Creates", "One event with one account from the ledger row. The header stays with this suggestion.")
        else:
            row("Creates", "A new event in this proceeding's chronology, with one account per cited passage")
        row("Description", description)
        row("Date", date_label(p.get("date")))
        ref_row("Allegation", p.get("claim"))
        if p.get("incident"):
            name = ref_row("Incident", p.get("incident"))
            if name:
                row("Role in incident", IncidentEvent.Role(p.get("incident_role") or "core").label)
    elif k == Kind.DATE_ASSERTION:
        name, _ = ctx.thing(p.get("event"))
        title = f"Date for event: {short(name, 70)}"
        row("Creates", "A new account on the event carrying this date; the event's own date is not changed")
        ref_row("Event", p.get("event"))
        row("As worded", p.get("date_text", ""))
        row("Date", date_label(p.get("date")))
    elif k == Kind.EVENT_RELATION:
        a, _ = ctx.thing(p.get("from_event"))
        b, _ = ctx.thing(p.get("to_event"))
        rel = EventRelation.Kind(p["relation_type"]).label if p.get("relation_type") in EventRelation.Kind.values else ""
        title = f"{short(a, 50)} {rel.lower()} {short(b, 50)}"
        row("Creates", "An event relationship, proposed until you review it on the map")
        ref_row("From", p.get("from_event"))
        row("Relationship", rel)
        ref_row("To", p.get("to_event"))
        if p.get("dispute_state") in EventRelation.DisputeState.values:
            row("Dispute state", EventRelation.DisputeState(p["dispute_state"]).label)
    elif k == Kind.PROPOSITION:
        title = f"Proposition: {short(p.get('text', ''), 80)}"
        row("Creates", "A factual proposition, unreviewed")
        row("Text", p.get("text", ""))
        ref_row("Event", p.get("event"))
        ref_row("Allegation", p.get("claim"))
        ref_row("Element", p.get("element"))
    elif k == Kind.CLAIM_EVENT:
        from caseorg_core.chronology.models import ClaimEvent

        title = f"Link {short(ctx.thing(p.get('event'))[0], 50)} to {short(ctx.thing(p.get('claim'))[0], 40)}"
        row("Creates", "An allegation link to an existing event")
        ref_row("Allegation", p.get("claim"))
        ref_row("Event", p.get("event"))
        if p.get("role") in ClaimEvent.Role.values:
            row("Role", ClaimEvent.Role(p["role"]).label)
    elif k == Kind.INCIDENT_LINK:
        e, _ = ctx.thing(p.get("event"))
        i, _ = ctx.thing(p.get("incident"))
        title = f"Add {short(e, 50)} to {short(i, 40)}"
        row("Creates", "An incident membership")
        ref_row("Incident", p.get("incident"))
        ref_row("Event", p.get("event"))
        if p.get("role") in IncidentEvent.Role.values:
            row("Role", IncidentEvent.Role(p["role"]).label)
    elif k == Kind.INFERENCE:
        c = p.get("conclusion") or {}
        concl = f"{c.get('kind')}:{c.get('id')}" if c.get("kind") else ""
        name, _ = ctx.thing(concl)
        title = f"Reasoning step towards {short(name, 70)}"
        row("Creates", "A reasoning step, proposed until reviewed")
        ref_row("Conclusion", concl)
        for g in p.get("groups") or []:
            names = [ctx.thing(f"{q['kind']}:{q.get('id')}")[0] for q in g.get("premises") or []]
            kind_label = PremiseGroup.Kind(g["kind"]).label if g.get("kind") in PremiseGroup.Kind.values else ""
            row(f"Group {g.get('label', '')} ({kind_label.lower()})", "; ".join(names))
        row("Reasoning", p.get("reasoning", ""))
    elif k == Kind.COMMON_ORIGIN:
        names = [ctx.thing(v)[0] for v in p.get("items") or []]
        title = f"Possible common origin: {short(', '.join(names), 80)}"
        row("Creates", "A source origin group, proposed until reviewed")
        for v in p.get("items") or []:
            ref_row("Item", v)
        row("Basis", p.get("basis", ""))
    elif k == Kind.INCONSISTENCY:
        a, _ = ctx.thing(p.get("a"))
        b, _ = ctx.thing(p.get("b"))
        title = f"Compare statements: {short(a, 40)} and {short(b, 40)}"
        if p.get("answer"):
            row("Creates", "Your answer to “Do these two agree?”, saved with your name; it is not a finding")
            row("Suggested answer", StatementPairAnswer.Answer(p["answer"]).label)
        else:
            row("Creates", "A task to compare the two passages; it is not a finding")
        ref_row("First passage", p.get("a"))
        ref_row("Second passage", p.get("b"))
        row("Note", p.get("note", ""))
        for alt in p.get("alternative_explanations") or []:
            row("Other possible explanation", alt)
    elif k == Kind.KEY_EVENT:
        name, _ = ctx.thing(p.get("event"))
        title = f"Key-event candidate: {short(name, 70)}"
        row("Creates", "A key-event review at medium priority, which you may change")
        ref_row("Event", p.get("event"))
        row("Explanation", p.get("explanation", ""))
        for v in p.get("elements") or []:
            ref_row("Element", v)
    elif k == Kind.SEARCH_TERM:
        name, _ = ctx.thing(p.get("target"))
        title = f'Search term "{short(p.get("term", ""), 40)}" for {short(name, 50)}'
        row("Creates", "A search term that finds the record in ordinary search")
        row("Term", p.get("term", ""))
        if p.get("kind") in SearchTerm.Kind.values:
            row("Kind", SearchTerm.Kind(p["kind"]).label)
        ref_row("Finds", p.get("target"))
    else:
        title = s.get_kind_display()
    return title, rows


def _hidden_citations(s: GraphSuggestion, ctx: ReadContext) -> int:
    return sum(1 for c in s.citations.all() if c.resolved and not ctx.citation_visible(c))


def _citations_ok_now(s: GraphSuggestion, ctx: ReadContext) -> bool:
    return s.citations_ok and _hidden_citations(s, ctx) == 0


HIDDEN_CITATION = "This passage is not available to this proceeding."


def _problems_now(s: GraphSuggestion, ctx: ReadContext) -> list[dict]:
    problems = list(s.problems or [])
    for c in s.citations.all():
        if c.resolved and not ctx.citation_visible(c):
            problems.append({"code": "unavailable", "message": unavailable_message(c.reference)})
    return problems


def _comparison_unavailable(s, ctx):
    if s.kind != Kind.INCONSISTENCY:
        return False
    payload = s.payload or {}
    if "answer" in payload:
        from . import statement_ai_answer

        if not statement_ai_answer.names_its_passages(s):
            return True
    refs = (payload.get("a"), payload.get("b"))
    return not all(refs) or refs[0] == refs[1] or not ctx.all_visible(refs)


def _unavailable_title(s, ctx):
    from . import link_timeline, timeline_discovery
    if s.rule == link_timeline.RULE and not link_timeline.source_for(s, ctx.r.user):
        return "Ledger account unavailable"
    if s.rule == timeline_discovery.RULE and not timeline_discovery.available(s, ctx.r.user):
        return "Timeline source unavailable"
    if _comparison_unavailable(s, ctx):
        return "Comparison (sources unavailable)"
    key = rule_candidate_key(s)
    if key is not None and not ctx.origins.has_rule_candidate(key, (s.payload or {}).get("items", [])):
        return "Possible common origin (sources unavailable)"
    return None


def summary_payload(s: GraphSuggestion, ctx: ReadContext) -> dict:
    fact_unavailable = (s.payload or {}).get("fact") and fact_payload(s, ctx) is None
    unavailable = _unavailable_title(s, ctx)
    title = unavailable or ("Source fact (passage unavailable)" if fact_unavailable else describe(s, ctx)[0])
    return {
        "id": s.id,
        "local_id": s.local_id,
        "kind": s.kind,
        "kind_label": s.get_kind_display(),
        "status": s.status,
        "status_label": s.get_status_display(),
        "title": title,
        "citations_ok": not unavailable and _citations_ok_now(s, ctx),
        "problem_count": 1 if unavailable else len(_problems_now(s, ctx)),
        "origin": s.origin,
        "origin_label": _origin_label(s),
        "created_at": s.created_at.isoformat(),
        "revision": s.revision,
    }


def citation_payload(c: SuggestionCitation, ctx: ReadContext) -> dict:
    out = {"id": c.id, "reference": c.reference, "role": c.role, "resolved": False, "problem": c.problem,
           "anchor_id": None, "item_label": None, "version": None, "page_start": None, "page_end": None,
           "place": "", "quote": "", "reader_href": None}
    if not c.resolved:
        return out
    if not ctx.citation_visible(c):
        out["problem"] = HIDDEN_CITATION
        return out
    a = c.anchor
    out.update({"resolved": True, "problem": "", "anchor_id": a.id, "item_label": a.version.evidence_item.label,
                "version": a.version.number, "page_start": a.page_start, "page_end": a.page_end,
                "place": text_place(a),
                "quote": a.quote or a.description, **places.words_field(a), "reader_href": reader_href(ctx.proceeding.code, a)})
    return out


def fact_payload(s: GraphSuggestion, ctx: ReadContext, *, include_message_date=False) -> dict | None:
    fact = (s.payload or {}).get("fact")
    if not fact:
        return None
    citations = list(s.citations.all())
    if len(citations) != 1 or not ctx.citation_visible(citations[0]):
        return None
    anchor = citations[0].anchor
    if anchor.version.kind == anchor.version.Kind.CHAT:
        from caseorg_core.chats.services.case_scope import out_blocks

        if out_blocks(ctx.proceeding, [part["block_id"] for part in anchor.segments]):
            return None
    out = {"kind": fact["kind"], "stance": fact["stance"],
           "fields": {key: anchor.quote[start:end] for key, (start, end) in fact["fields"].items()},
           # CF7: "matches", or "corrected" with the extractor's own wording beside the source's.
           "quote_check": fact.get("quote_check") or "matches"}
    if anchor.origin in from_scan.SCANNED:
        out["scan"] = True
    if fact.get("ai_quote"):
        out["ai_quote"] = fact["ai_quote"]
    if include_message_date:
        from .fact_sources import message_date

        out["message_date"] = message_date(anchor)
    return out


def _accepted_payload(s: GraphSuggestion, ctx: ReadContext) -> dict | None:
    if s.status != Status.ACCEPTED or not s.accepted_kind:
        return None
    from . import timeline_sync

    if timeline_sync.portable_review(s):
        return timeline_sync.local_result(s)
    stored = {}
    for rev in s.reviews.all():
        val = (rev.changes or {}).get("accepted")
        if isinstance(val, list) and len(val) == 2 and isinstance(val[1], dict):
            stored = val[1]
    label, href = stored.get("label") or s.get_kind_display(), stored.get("href") or ""
    if not ctx.all_visible(_payload_refs(s.kind, s.payload or {})):
        label, href = "Created record (not available here)", ""
    return {"kind": s.accepted_kind, "id": s.accepted_id, "label": label, "href": href}


def review_row(rev: SuggestionReview) -> dict:
    changes = {k: v for k, v in (rev.changes or {}).items() if k != "accepted"}
    return {"reviewer": rev.reviewer.username, "from_status": rev.from_status, "to_status": rev.to_status,
            "note": rev.note, "changes": changes, "created_at": rev.created_at.isoformat()}


def inference_references(s: GraphSuggestion, ctx: ReadContext) -> list[dict]:
    """Each conclusion and premise reference of a reasoning-step suggestion, with its label and problem now.

    ``{slot: "conclusion"|"premise", group, index, kind, id, ref, label, href, problem}``; ``group`` is the group's
    position and ``index`` the premise's position in it (both 0-based, None for the conclusion).
    """
    if s.kind != Kind.INFERENCE:
        return []
    p = s.payload or {}
    rows: list[dict] = []

    def add(slot: str, kinds: tuple, q, group=None, index=None) -> None:
        if not isinstance(q, dict) or not q.get("kind"):
            return
        ref = f"{q['kind']}:{q.get('id')}"
        label, href = ctx.thing(ref)
        rows.append({"slot": slot, "group": group, "index": index, "kind": q["kind"], "id": str(q.get("id")),
                     "ref": ref, "label": label, "href": href, "problem": ctx.problem(ref, kinds)})

    add("conclusion", ("prop", "element", "claim"), p.get("conclusion"))
    for gi, g in enumerate(p.get("groups") or []):
        for j, q in enumerate((g or {}).get("premises") or []):
            add("premise", ("prop", "use", "inference"), q, gi, j)
    return rows


def _editable_fields(s):
    from . import timeline_discovery

    if "answer" in (s.payload or {}):
        return ["answer", "note"]
    fields = EDITABLE.get(s.kind, []) + ["rationale"]
    if s.kind == Kind.EVENT_RELATION and s.rule == timeline_discovery.RULE:
        return [field for field in fields if field != "relation_type"]
    return fields


def _date_choices(s):
    """The days the user can pick from when the source's date has two readings (events found by the date rule)."""
    from . import timeline_discovery, timeline_states

    written = (s.payload or {}).get("date")
    if s.kind != Kind.EVENT or s.rule != timeline_discovery.RULE or s.status not in OPEN or not isinstance(written, dict):
        return []
    return timeline_states.choices(written)


def _left_out(s: GraphSuggestion, ctx: ReadContext) -> dict:
    """What the AI run that made this was not given, for whoever looks now."""
    from caseorg_core.ai.services.left_out_tools import shown

    if s.origin != GraphSuggestion.Origin.AI or not s.run_id:
        return {}
    scope = SuggestionRun.objects.filter(proceeding=s.proceeding, run_id=s.run_id).values_list("scope", flat=True).first()
    return shown(ctx.r.user, s.proceeding, scope) if isinstance(scope, dict) and ctx.r.user else {}


def detail_payload(s: GraphSuggestion, ctx: ReadContext) -> dict:
    out = summary_payload(s, ctx)
    fact = fact_payload(s, ctx, include_message_date=True)
    unavailable = _unavailable_title(s, ctx)
    hide = unavailable or (bool((s.payload or {}).get("fact")) and fact is None)
    citations = [] if unavailable else list(s.citations.all())
    places.prime([c.anchor for c in citations])
    out.update({
        "payload": {} if hide else {k: v for k, v in s.payload.items() if k != "fact"},
        "fact": fact,
        "preview": [] if hide else describe(s, ctx)[1],
        "rationale": "" if hide else s.rationale,
        "unresolved_questions": [] if hide else s.unresolved_questions or [],
        "problems": ([{"code": "reference_changed", "message": "The sources are no longer available together."}]
                     if unavailable else _problems_now(s, ctx)),
        "citations": [citation_payload(c, ctx) for c in citations],
        "provenance": {"origin": s.origin, "rule": s.rule, "provider_name": s.provider_name, "model_id": s.model_id,
                       "run_id": s.run_id, "destination": s.destination,
                       "idempotency_key": "" if unavailable else s.idempotency_key},
        "edited": s.edited,
        "reject_reason": "" if hide else s.reject_reason,
        "accepted": None if hide else _accepted_payload(s, ctx),
        "reviews": [] if hide else [review_row(r) for r in s.reviews.all()],
        "editable_fields": _editable_fields(s) if not hide and s.status in OPEN else [],
        "references": inference_references(s, ctx),
        "date_choices": [] if hide else _date_choices(s),
        **({} if hide else _left_out(s, ctx)),
    })
    return out
