"""Accepting a graph suggestion: create the record through the existing service, with its normal defaults.

``accept(suggestion, user) -> (kind, id, label, href)`` is called by ``services.suggestions`` inside the
review transaction, after edits were applied and re-validated. It never re-implements validation or permission
checks: each kind calls the service the UI uses (chronology, relations, propositions, incidents, inferences,
origins, key-event reviews, tasks, search terms), so an accepted relation is still "proposed" until reviewed on
the map, a proposition is unreviewed, an origin group is proposed and a key-event review is medium priority.
Nothing becomes a finding and nothing widens permission: every reference and cited passage is re-checked
against the proceeding NOW, and anything that became hidden or was deleted refuses the accept with 409
``reference_changed`` (the same message for both, so nothing hidden is confirmed).

Provenance ("From suggestion SG3") goes in a text field of the created record where one exists (notes,
explanation, basis, description), never in a quote or an account's wording.
"""

from __future__ import annotations

from datetime import date, time

from django.db import transaction
from django.http import Http404

from caseorg_core.cases.models import ClaimIssue, Proceeding

from ..models import GraphSuggestion, Incident, KeyEventReview, LegalElement, SuggestionCitation
from . import claim_events
from .common import AnalysisError, text_place

CHANGED = "Something this suggestion refers to has changed; reopen it to edit."
QUOTE_WORDING = 500

K = GraphSuggestion.Kind
Role = SuggestionCitation.Role


def _changed() -> AnalysisError:
    return AnalysisError(CHANGED, 409, "reference_changed")


class _Ctx:
    """One accept: the suggestion, its proceeding, the user and the re-checked citations."""

    def __init__(self, suggestion: GraphSuggestion, user):
        self.sg = suggestion
        self.proceeding: Proceeding = suggestion.proceeding
        self.user = user
        self.payload = suggestion.payload or {}
        self.code = self.proceeding.code
        self.citations = self._citations()

    @property
    def provenance(self) -> str:
        return f"From suggestion {self.sg.local_id}."

    def with_provenance(self, text: str) -> str:
        text = (text or "").strip()
        return f"{text}\n\n{self.provenance}" if text else self.provenance

    def _citations(self) -> list[tuple[SuggestionCitation, object]]:
        """(citation, anchor) pairs; refuses unresolved citations and anchors no longer permitted here."""
        from caseorg_legal.arguments.sources import SourceScope

        sc = SourceScope(self.proceeding)
        out = []
        rows = list(self.sg.citations.select_related("anchor__version__evidence_item").order_by("order", "id"))
        if any(c.anchor_id is None or not c.resolved for c in rows):
            raise AnalysisError("This suggestion has citation problems. Edit it before accepting.", 400,
                                "has_problems")
        for c in rows:
            if not sc.anchor_visible(c.anchor):
                raise _changed()
            out.append((c, c.anchor))
        return out

    def cited(self, *roles) -> list[tuple[SuggestionCitation, object]]:
        return [(c, a) for c, a in self.citations if not roles or c.role in roles]


# ------------------------------------------------------------------ references


def _split(ref, *kinds: str) -> str:
    """The id part of an opaque reference of one of ``kinds`` (``"event:12"``, ``12``, ``{"kind", "id"}``)."""
    aliases = {"proposition": "prop", "evidence_item": "item"}
    if isinstance(ref, dict):
        kind, value = ref.get("kind"), ref.get("id")
    elif isinstance(ref, str) and ":" in ref:
        kind, value = ref.split(":", 1)
    else:
        kind, value = None, ref
    if kind is not None and aliases.get(str(kind), str(kind)) not in kinds:
        raise _changed()
    if value is None or isinstance(value, bool) or str(value).strip() == "":
        raise _changed()
    return str(value).strip()


def _int(ref, *kinds: str) -> int:
    value = _split(ref, *kinds)
    if not value.isdigit():
        raise _changed()
    return int(value)


def _event(ctx: _Ctx, ref):
    from caseorg_core.chronology.services import visible_events

    key = _split(ref, "event")
    if key.isdigit():
        event_id = int(key)
    else:
        from .claim_events import local_pk

        event_id = local_pk("event", key)
    event = visible_events(ctx.proceeding).filter(id=event_id).first()
    if event is None:
        raise _changed()
    return event


def _claim(ctx: _Ctx, ref) -> ClaimIssue | None:
    if ref in (None, ""):
        return None
    value = _split(ref, "claim")
    qs = ClaimIssue.objects.filter(proceeding=ctx.proceeding)
    claim = qs.filter(local_id=value).first() or (qs.filter(id=int(value)).first() if value.isdigit() else None)
    if claim is None:
        raise _changed()
    return claim


def _element(ctx: _Ctx, ref) -> LegalElement | None:
    if ref in (None, ""):
        return None
    el = LegalElement.objects.select_related("claim").filter(
        id=_int(ref, "element"), claim__proceeding=ctx.proceeding).first()
    if el is None:
        raise _changed()
    return el


def _incident(ctx: _Ctx, ref) -> Incident | None:
    if ref in (None, ""):
        return None
    value = _split(ref, "incident")
    qs = Incident.objects.filter(proceeding=ctx.proceeding)
    inc = qs.filter(local_id=value).first() or (qs.filter(id=int(value)).first() if value.isdigit() else None)
    if inc is None:
        raise _changed()
    return inc


def _anchor(ctx: _Ctx, ref):
    from caseorg_legal.arguments.sources import SourceScope
    from caseorg_core.citations.models import Anchor

    anchor = Anchor.objects.select_related("version__evidence_item").filter(id=_int(ref, "anchor")).first()
    if anchor is None or not SourceScope(ctx.proceeding).anchor_visible(anchor):
        raise _changed()
    return anchor


def _dates(value) -> dict:
    """Candidate date dict (ISO strings) -> the fields chronology's own date validation expects."""
    value = value if isinstance(value, dict) else {}
    out = {"precision": value.get("precision") or "unknown"}
    try:
        for key in ("date_start", "date_end"):
            v = value.get(key)
            out[key] = date.fromisoformat(v) if isinstance(v, str) and v else (v or None)
        t = value.get("time")
        out["time"] = time.fromisoformat(t) if isinstance(t, str) and t else (t or None)
    except ValueError as exc:
        raise AnalysisError("The suggested date is not a valid date.") from exc
    for key in ("range_meaning", "timezone", "date_text", "date_qualifier"):
        if value.get(key):
            out[key] = value[key]
    return out


def _locator(anchor) -> str:
    label = anchor.version.evidence_item.label
    if place := text_place(anchor):
        return f"{label} {place}"
    if anchor.page_start and anchor.page_end and anchor.page_end != anchor.page_start:
        return f"{label} pp. {anchor.page_start}–{anchor.page_end}"
    if anchor.page_start:
        return f"{label} p. {anchor.page_start}"
    from caseorg_core.citations.services import anchor_locator, locator_label

    where = locator_label(anchor.version, anchor, anchor_locator(anchor))
    return f"{label} · {where}"[:300] if where else label


def _wording(anchor) -> str:
    return (anchor.quote or "")[:QUOTE_WORDING]


ACCOUNT_RELATION = {Role.DESCRIBES: "original", Role.CONTEXT: "original", Role.SUPPORTS: "corroborating",
                    Role.CHALLENGES: "competing"}
RELATION_DIRECTION = {Role.SUPPORTS: "supports", Role.DESCRIBES: "supports", Role.CHALLENGES: "challenges",
                      Role.CONTEXT: "qualifies"}


def _event_label(event) -> str:
    return f"{event.date_label} · {event.description[:100]}"


def _event_href(ctx: _Ctx, event_id: int) -> str:
    return f"/c/{ctx.code}/chronology?event={event_id}"


# ------------------------------------------------------------------ handlers


def _accept_event(ctx: _Ctx):
    from caseorg_core.chronology import services as chronology
    from caseorg_core.chronology.models import ClaimEvent

    from . import incidents

    p = ctx.payload
    claim = _claim(ctx, p.get("claim"))
    incident = _incident(ctx, p.get("incident"))
    from . import link_timeline, timeline_discovery, timeline_titles
    description = str(p.get("description") or "")
    if ctx.sg.rule == timeline_discovery.RULE:
        description = timeline_titles.event_description(p)
    event = chronology.create_event(
        proceeding=ctx.proceeding, user=ctx.user, description=description,
        kind=p.get("event_kind") or "core", dates=_dates(p.get("date")), claim=claim,
        claim_role=p.get("claim_role") or ClaimEvent.Role.CORE, is_synthetic=ctx.proceeding.is_synthetic,
    )
    ledger = ctx.sg.rule == link_timeline.RULE
    use = link_timeline.source_for(ctx.sg, ctx.user, lock=True) if ledger else None
    if ledger and not use:
        raise _changed()
    for c, anchor in ctx.citations:
        if ctx.sg.rule in (link_timeline.RULE, timeline_discovery.RULE) and c.role == Role.CONTEXT:
            # A locator for the date's basis is retained on the proposal.
            continue
        chronology.add_account(event=event, proceeding=ctx.proceeding, user=ctx.user, data={
            **({"use_id": use.pk} if use else {"anchor_id": anchor.id}),
            "relation": ACCOUNT_RELATION.get(c.role, "original"),
            "source_text": _locator(anchor), "wording": _wording(anchor), "notes": ctx.provenance,
            "this_case_only": True,
            **({"date_text": (p.get("date") or {}).get("date_text", "")} if ctx.sg.rule == timeline_discovery.RULE else {}),
        })
    if incident is not None:
        incidents.add_member(incident=incident, data={"event_id": event.id, "role": p.get("incident_role"),
                                                      "note": ctx.provenance})
    return "event", event.id, _event_label(event), _event_href(ctx, event.id)


def _accept_date_assertion(ctx: _Ctx):
    from caseorg_core.chronology import services as chronology

    p = ctx.payload
    event = _event(ctx, p.get("event"))
    dates = _dates(p.get("date"))
    if p.get("date_text"):
        dates["date_text"] = p["date_text"]
    data = {**dates, "notes": ctx.provenance, "this_case_only": True}
    cited = ctx.cited(Role.DESCRIBES, Role.SUPPORTS) or ctx.citations
    if cited:
        c, anchor = cited[0]
        data.update(anchor_id=anchor.id, relation=ACCOUNT_RELATION.get(c.role, "original"),
                    source_text=_locator(anchor), wording=_wording(anchor))
    account = chronology.add_account(event=event, proceeding=ctx.proceeding, user=ctx.user, data=data)
    return ("account", account.id, f"Date assertion on {event.description[:80]}: {account.date_label}",
            _event_href(ctx, event.id))


def _accept_event_relation(ctx: _Ctx):
    from . import relations, timeline_discovery

    p = ctx.payload
    from_event, to_event = _event(ctx, p.get("from_event")), _event(ctx, p.get("to_event"))
    rel = relations.create_relation(proceeding=ctx.proceeding, user=ctx.user, data={
        "from_event": from_event.id, "to_event": to_event.id,
        "kind": str(p.get("relation_type") or "").lower(),
        "dispute_state": p.get("dispute_state") or None,
        "explanation": ctx.with_provenance(ctx.sg.rationale),
        "sources": [{"anchor_id": a.id, "direction": RELATION_DIRECTION.get(c.role, "supports"),
                     "explanation": ctx.provenance} for c, a in ctx.citations],
        "this_case_only": True,
        **({"review_status": "reviewed"} if ctx.sg.rule == timeline_discovery.RULE else {}),
    })
    label = f"{rel.get_kind_display()}: {from_event.description[:60]} → {to_event.description[:60]}"
    return "relation", rel.id, label, f"/c/{ctx.code}/analysis/map?root=event:{from_event.id}&sel=event:{from_event.id}"


def _accept_proposition(ctx: _Ctx):
    from caseorg_legal.arguments.models import EvidenceUse
    from caseorg_legal.arguments.services import UseError, create_use

    from . import propositions

    p = ctx.payload
    event = _event(ctx, p["event"]) if p.get("event") else None
    element = _element(ctx, p.get("element"))
    claim = _claim(ctx, p.get("claim"))
    if element is not None and claim is not None and element.claim_id != claim.id:
        raise AnalysisError("That element is not part of this allegation.")
    claim = claim or (element.claim if element is not None else None)
    data = {"text": p.get("text") or "", "event_id": event.id if event else None, "notes": ctx.provenance}
    if claim is not None:
        data["link"] = {"claim": claim.local_id, "element_id": element.id if element else None,
                        "role": p.get("role") or "supports"}
    prop = propositions.create_proposition(proceeding=ctx.proceeding, user=ctx.user, data=data)
    # Reviewing an extracted assertion does not decide the source's evidentiary direction.
    for c, anchor in ([] if p.get("fact") else ctx.cited(Role.SUPPORTS, Role.DESCRIBES)):
        try:
            create_use(proceeding=ctx.proceeding, anchor=anchor, direction=EvidenceUse.Direction.SUPPORTS,
                       explanation=ctx.provenance, user=ctx.user, proposition=prop)
        except UseError as exc:
            if exc.status == 404:
                raise _changed() from exc
            # Already linked, or no permitted copy: the proposition stands without this use.
    return ("proposition", prop.id, f"{prop.local_id} · {prop.text[:100]}",
            f"/c/{ctx.code}/analysis/matrix?proposition={prop.local_id}")


def _accept_incident_link(ctx: _Ctx):
    from . import incidents

    p = ctx.payload
    incident = _incident(ctx, p.get("incident"))
    if incident is None:
        raise _changed()
    event = _event(ctx, p.get("event"))
    member = incidents.add_member(incident=incident, data={"event_id": event.id, "role": p.get("role"),
                                                           "note": ctx.provenance})
    return ("incident_membership", member.id, f"{incident.local_id}: {event.description[:80]}",
            f"/c/{ctx.code}/analysis/incidents/{incident.local_id}?event={event.id}")


def _inference_ref(value, kinds: tuple[str, ...]) -> dict:
    """``{"kind", "id"}`` for the inference service from a dict or an opaque ``kind:id`` string."""
    if isinstance(value, dict):
        kind, ref = value.get("kind"), value.get("id")
    elif isinstance(value, str) and ":" in value:
        kind, ref = value.split(":", 1)
    else:
        raise _changed()
    kind = {"proposition": "prop"}.get(kind, kind)
    if kind not in kinds or ref in (None, ""):
        raise _changed()
    if isinstance(ref, str) and ":" in ref:  # {"kind": "prop", "id": "prop:P3"}
        ref = _split(ref, kind)
    out = {"kind": kind, "id": ref}
    if isinstance(value, dict) and value.get("note"):
        out["note"] = value["note"]
    return out


def _accept_inference(ctx: _Ctx):
    from . import inferences

    p = ctx.payload
    groups = []
    for g in p.get("groups") or []:
        groups.append({
            "label": g.get("label") or "", "kind": g.get("kind") or "joint",
            "premises": [_inference_ref(x, ("prop", "use", "inference")) for x in g.get("premises") or []],
        })
    data = {
        "conclusion": _inference_ref(p.get("conclusion"), ("prop", "element", "claim")),
        "groups": groups,
        "reasoning": ctx.with_provenance(p.get("reasoning") or ""),
        "review_status": "proposed",
        "sources": [{"anchor_id": a.id, "direction": RELATION_DIRECTION.get(c.role, "supports"),
                     "explanation": ctx.provenance} for c, a in ctx.citations],
    }
    step = inferences.create_inference(proceeding=ctx.proceeding, user=ctx.user, data=data)
    return ("inference", step.id, f"{step.local_id} · {step.reasoning[:100]}",
            f"/c/{ctx.code}/analysis/proof?inference={step.local_id}")


def _accept_common_origin(ctx: _Ctx):
    from caseorg_core.documents import scope
    from caseorg_core.documents.models import EvidenceItem

    from ..api_origins import _visible_items
    from ..models import SourceOriginGroup, SourceOriginMember
    from . import origins
    from .common import next_local_id

    p = ctx.payload
    key = origins.rule_candidate_key(ctx.sg)
    if key is not None and not origins.OriginIndex(ctx.proceeding).has_rule_candidate(key, p.get("items", [])):
        raise _changed()
    ids = []
    for ref in p.get("items") or []:
        value = _split(ref, "item")
        item = (
            scope.find_item(ctx.proceeding, value)
            or (EvidenceItem.objects.filter(id=int(value)).first() if value.isdigit() else None)
        )
        if item is None:
            raise _changed()
        ids.append(item.id)
    if len(set(ids)) < 2:
        raise AnalysisError("A common origin needs at least two evidence items.")
    items, _ = _visible_items(ctx.proceeding, ids)
    label = (p.get("label") or "").strip() or ("Possible common origin: " + ", ".join(i.label for i in items))
    existing = list(SourceOriginGroup.objects.select_for_update().filter(proceeding=ctx.proceeding)
                    .values_list("local_id", flat=True))
    group = SourceOriginGroup.objects.create(
        proceeding=ctx.proceeding, local_id=next_local_id(existing, "SO", proceeding=ctx.proceeding),
        label=label[:300], basis=ctx.with_provenance(p.get("basis") or ""),
        review_status=SourceOriginGroup.ReviewStatus.PROPOSED, created_by=ctx.user,
    )
    for item in items:
        SourceOriginMember.objects.create(group=group, evidence_item=item)
    origins.forget(ctx.proceeding)
    return "origin_group", group.id, f"{group.local_id} · {group.label}", f"/c/{ctx.code}/analysis/gaps?origin={group.local_id}"


def _accept_inconsistency(ctx: _Ctx):
    from caseorg_core.tasks.models import Task
    from caseorg_core.tasks.services import infer_source_fields

    p = ctx.payload
    if "answer" in p:
        from . import statement_ai_answer

        return statement_ai_answer.accept(ctx)
    Proceeding.objects.select_for_update().get(pk=ctx.proceeding.pk)
    a, b = _anchor(ctx, p.get("a")), _anchor(ctx, p.get("b"))
    if a.pk == b.pk:
        raise AnalysisError("Compare two different passages.")
    for anchor in (a, b):
        infer_source_fields(ctx.proceeding, {"anchor_id": anchor.pk}, user=ctx.user)
    gap_key = f"compare:{min(a.id, b.id)}-{max(a.id, b.id)}:other"
    if Task.objects.filter(proceeding=ctx.proceeding, gap_key=gap_key).exists():
        raise AnalysisError("A task to compare these two passages already exists.", 409, "exists")
    lines = [f"Possible inconsistency to check (not a finding): {_locator(a)} and {_locator(b)}."]
    if p.get("note"):
        lines += ["", str(p["note"]).strip()]
    alternatives = [str(x).strip() for x in p.get("alternative_explanations") or [] if str(x).strip()]
    if alternatives:
        lines += ["", "Other explanations to consider:"] + [f"- {x}" for x in alternatives]
    lines += ["", ctx.provenance]
    task = Task.objects.create(
        proceeding=ctx.proceeding, title=f"Compare statements in {_locator(a)} and {_locator(b)}"[:300],
        description="\n".join(lines), gap_type=Task.GapType.OTHER, gap_key=gap_key, source_kind="comparison",
        review_anchor=a, comparison_anchor=b, created_by=ctx.user,
    )
    return "task", task.id, task.title, f"/c/{ctx.code}/tasks?id={task.id}"


def _accept_key_event(ctx: _Ctx):
    from ..api_key_events import _claim_and_elements

    p = ctx.payload
    event = _event(ctx, p.get("event"))
    if KeyEventReview.objects.filter(proceeding=ctx.proceeding, event=event).exists():
        raise AnalysisError("A priority review already exists for this event; edit that one instead.", 409,
                            "exists")
    data = {}
    if p.get("claim"):
        data["claim"] = _claim(ctx, p["claim"]).local_id
    if p.get("elements"):
        data["element_ids"] = [_element(ctx, e).id for e in p["elements"]]
    claim, elements = _claim_and_elements(ctx.proceeding, data)
    review = KeyEventReview.objects.create(
        proceeding=ctx.proceeding, event=event, priority=KeyEventReview.Priority.MEDIUM,
        explanation=ctx.with_provenance(p.get("explanation") or ""), claim=claim,
        created_by=ctx.user, reviewed_by=ctx.user,
    )
    if elements:
        review.elements.set(elements)
    return ("key_event_review", review.id, f"Medium priority: {event.description[:80]}",
            f"/c/{ctx.code}/analysis/key-events?event={event.id}")


def _accept_search_term(ctx: _Ctx):
    from . import search_terms

    p = ctx.payload
    term = search_terms.add_term(proceeding=ctx.proceeding, user=ctx.user, term=p.get("term"),
                                 kind=p.get("kind"), target=p.get("target"), note=ctx.provenance,
                                 suggestion=ctx.sg)
    target = search_terms.resolve_target(ctx.proceeding, term.target_kind, term.target_id)
    return "search_term", term.id, f"“{term.term}” → {target.label}", target.href


HANDLERS = {
    K.CLAIM_EVENT: claim_events.accept,
    K.EVENT: _accept_event,
    K.DATE_ASSERTION: _accept_date_assertion,
    K.EVENT_RELATION: _accept_event_relation,
    K.PROPOSITION: _accept_proposition,
    K.INCIDENT_LINK: _accept_incident_link,
    K.INFERENCE: _accept_inference,
    K.COMMON_ORIGIN: _accept_common_origin,
    K.INCONSISTENCY: _accept_inconsistency,
    K.KEY_EVENT: _accept_key_event,
    K.SEARCH_TERM: _accept_search_term,
}


def accept(suggestion: GraphSuggestion, user) -> tuple[str, int, str, str]:
    """Create the suggested record with its normal defaults. Returns (kind, id, label, href).

    Raises AnalysisError: 409 ``reference_changed`` when a reference or cited passage is no longer visible
    (unknown and hidden alike), 400 for citation problems or the service's own validation, 409 ``exists`` /
    ``duplicate`` when the record is already there. Nothing is written when it raises.
    """
    from caseorg_core.chronology.services import ChronologyError

    handler = HANDLERS.get(suggestion.kind)
    if handler is None:
        raise AnalysisError("This kind of suggestion cannot be accepted.")
    if suggestion.problems:
        raise AnalysisError("This suggestion has problems to resolve. Edit it before accepting.", 400,
                            "has_problems")
    try:
        with transaction.atomic():
            return handler(_Ctx(suggestion, user))
    except AnalysisError as exc:
        if exc.status == 404:
            raise _changed() from exc
        raise
    except ChronologyError as exc:
        if exc.status == 404:
            raise _changed() from exc
        raise AnalysisError(str(exc), exc.status) from exc
    except Http404 as exc:
        raise _changed() from exc
    except (KeyError, TypeError, ValueError) as exc:  # a payload CORE should have refused; never a 500
        raise AnalysisError("This suggestion is incomplete. Edit it before accepting.") from exc
