"""The payload of each kind of suggestion, its citations, and the validation of a candidate."""

from __future__ import annotations

from dataclasses import dataclass

from caseorg_core.cases.models import Proceeding
from caseorg_core.chronology.models import EventRelation
from caseorg_core.citations.models import Anchor
from caseorg_core.review import policy

from ..models import IncidentEvent, KeyEventReview, PremiseGroup, SearchTerm
from .suggestion_fields import (
    CANDIDATE_KEYS, CAP_DATE_TEXT, CAP_DESCRIPTION, CAP_EXPLANATION, CAP_KEY, CAP_LABEL, CAP_NOTE, CAP_QUESTION,
    CAP_RATIONALE, CAP_TERM, CAP_TEXT, CAUSAL, CITABLE, CITATION_KEYS, MAX_ALTERNATIVES, MAX_CITATIONS,
    MAX_ELEMENTS, MAX_GROUPS, MAX_ITEMS, MAX_PREMISES, MAX_QUESTIONS, Kind, Resolver, Role, _choice, _date,
    _keys, _list, _ref_field, _shape, _strings, _text, parse_ref, unavailable_message,
)


# ------------------------------------------------------------------ payload per kind


def _payload_event(p: dict, r: Resolver, problems: list) -> dict:
    _keys(p, {"description", "date", "claim", "incident", "incident_role"}, "the event payload")
    out = {"description": _text(p, "description", CAP_DESCRIPTION, required=True), "date": _date(p.get("date"))}
    claim, _ = _ref_field(p, "claim", ("claim",), r, problems, required=False)
    incident, _ = _ref_field(p, "incident", ("incident",), r, problems, required=False)
    if claim:
        out["claim"] = claim
    if incident:
        out["incident"] = incident
        out["incident_role"] = _choice(p, "incident_role", IncidentEvent.Role.values, default=IncidentEvent.Role.CORE)
    elif p.get("incident_role") not in (None, ""):
        raise _shape("'incident_role' needs an 'incident'.")
    return out


def _payload_date_assertion(p: dict, r: Resolver, problems: list) -> dict:
    _keys(p, {"event", "date", "date_text"}, "the date assertion payload")
    event, resolved = _ref_field(p, "event", ("event",), r, problems)
    if resolved and len(p["event"].partition(":")[2]) == 36:
        from .claim_events import portable

        event = portable("event", resolved.obj)
    date_text = _text(p, "date_text", CAP_DATE_TEXT, required=True)
    block = dict(p.get("date")) if isinstance(p.get("date"), dict) else p.get("date")
    if isinstance(block, dict):
        block["date_text"] = date_text
    return {"event": event, "date": _date(block), "date_text": date_text}


def _payload_event_relation(p: dict, r: Resolver, problems: list) -> dict:
    _keys(p, {"from_event", "to_event", "relation_type", "dispute_state"}, "the relationship payload")
    from .claim_events import portable

    a, left = _ref_field(p, "from_event", ("event",), r, problems)
    b, right = _ref_field(p, "to_event", ("event",), r, problems)
    if a == b:
        raise _shape("A relationship needs two different events.")
    return {
        "from_event": portable("event", left.obj) if left and len(p["from_event"].partition(":")[2]) == 36 else a,
        "to_event": portable("event", right.obj) if right and len(p["to_event"].partition(":")[2]) == 36 else b,
        "relation_type": _choice(p, "relation_type", EventRelation.Kind.values),
        "dispute_state": _choice(p, "dispute_state", EventRelation.DisputeState.values,
                                 default=EventRelation.DisputeState.UNKNOWN),
    }


def _payload_proposition(p: dict, r: Resolver, problems: list) -> dict:
    _keys(p, {"text", "event", "claim", "element"}, "the proposition payload")
    out = {"text": _text(p, "text", CAP_TEXT, required=True)}
    event, _ = _ref_field(p, "event", ("event",), r, problems, required=False)
    claim, claim_res = _ref_field(p, "claim", ("claim",), r, problems, required=False)
    element, el_res = _ref_field(p, "element", ("element",), r, problems, required=False)
    if el_res is not None and claim_res is not None and el_res.obj.claim_id != claim_res.obj.id:
        problems.append({"code": "mismatch", "message": f"{element} is not an element of {claim}."})
    if el_res is not None and claim is None:
        claim = f"claim:{el_res.obj.claim.local_id}"
    for k, v in (("event", event), ("claim", claim), ("element", element)):
        if v:
            out[k] = v
    return out


def _payload_claim_event(p, r, problems):
    from caseorg_core.chronology.models import ClaimEvent
    from .claim_events import portable

    _keys(p, {"claim", "event", "role"}, "the allegation event payload")
    result = {"role": _choice(p, "role", ClaimEvent.Role.values)}
    for kind in ("claim", "event"):
        ref, resolved = _ref_field(p, kind, (kind,), r, problems)
        result[kind] = portable(kind, resolved.obj) if resolved else ref
    return result


def _payload_incident_link(p: dict, r: Resolver, problems: list) -> dict:
    _keys(p, {"incident", "event", "role"}, "the incident membership payload")
    incident, inc = _ref_field(p, "incident", ("incident",), r, problems)
    event, ev = _ref_field(p, "event", ("event",), r, problems)
    if inc is not None and ev is not None and IncidentEvent.objects.filter(incident=inc.obj, event=ev.obj).exists():
        problems.append({"code": "exists", "message": f"{event} is already part of {incident}."})
    return {"incident": incident, "event": event,
            "role": _choice(p, "role", IncidentEvent.Role.values, default=IncidentEvent.Role.CORE)}


_CONCLUSION_KINDS = {"prop": "prop", "proposition": "prop", "element": "element", "claim": "claim"}
_PREMISE_KINDS = {"prop": "prop", "proposition": "prop", "use": "use", "inference": "inference"}


def _typed_ref(value, kinds: dict, r: Resolver, problems: list, where: str, *, note: bool = False) -> dict:
    if not isinstance(value, dict):
        raise _shape(f"{where} must be an object {{kind, id}}.")
    _keys(value, {"kind", "id", "note"} if note else {"kind", "id"}, where)
    kind = kinds.get(value.get("kind"))
    if kind is None:
        raise _shape(f"{where}: 'kind' must be one of: {', '.join(sorted(set(kinds.values())))}.")
    ident = value.get("id")
    if isinstance(ident, bool) or not isinstance(ident, (int, str)) or str(ident).strip() == "":
        raise _shape(f"{where}: give the record's id.")
    ident = str(ident).strip()
    if ident.lower().startswith(kind + ":"):
        ident = ident.split(":", 1)[1]
    canon, res = r.check(f"{kind}:{ident}", (kind,), problems)
    out = {"kind": kind, "id": canon.split(":", 1)[1]}
    if note:
        n = _text(value, "note", 500)
        if n:
            out["note"] = n
    return out


def _payload_inference(p: dict, r: Resolver, problems: list) -> dict:
    _keys(p, {"conclusion", "groups", "reasoning"}, "the reasoning step payload")
    conclusion = _typed_ref(p.get("conclusion"), _CONCLUSION_KINDS, r, problems, "'conclusion'")
    groups = []
    for i, g in enumerate(_list(p, "groups", MAX_GROUPS, required=True, min_len=1)):
        where = f"group {i + 1}"
        if not isinstance(g, dict):
            raise _shape(f"{where} must be an object.")
        _keys(g, {"label", "kind", "premises"}, where)
        premises = [
            _typed_ref(v, _PREMISE_KINDS, r, problems, f"{where} premise {j + 1}", note=True)
            for j, v in enumerate(_list(g, "premises", MAX_PREMISES, required=True, min_len=1))
        ]
        if conclusion["kind"] == "prop" and any(
            q["kind"] == "prop" and q["id"] == conclusion["id"] for q in premises
        ):
            raise _shape("The conclusion cannot also be a premise.")
        groups.append({"label": _text(g, "label", CAP_LABEL) or chr(ord("A") + i),
                       "kind": _choice(g, "kind", PremiseGroup.Kind.values, default=PremiseGroup.Kind.JOINT),
                       "premises": premises})
    return {"conclusion": conclusion, "groups": groups, "reasoning": _text(p, "reasoning", CAP_TEXT, required=True)}


def _payload_common_origin(p: dict, r: Resolver, problems: list) -> dict:
    _keys(p, {"items", "basis"}, "the common origin payload")
    refs = []
    for v in _list(p, "items", MAX_ITEMS, required=True, min_len=2):
        canon, _ = r.check(v, ("item",), problems, field_name="items")
        if canon not in refs:
            refs.append(canon)
    if len(refs) < 2:
        raise _shape("A common origin needs at least two different items.")
    return {"items": refs, "basis": _text(p, "basis", CAP_EXPLANATION)}


def _payload_inconsistency(p: dict, r: Resolver, problems: list) -> dict:
    _keys(p, {"a", "b", "note", "alternative_explanations", "answer", "comparison"}, "the inconsistency payload")
    a, _ = _ref_field(p, "a", ("anchor",), r, problems)
    b, _ = _ref_field(p, "b", ("anchor",), r, problems)
    if a == b:
        raise _shape("Compare two different passages.")
    alts = _strings(_list(p, "alternative_explanations", MAX_ALTERNATIVES), "alternative_explanations", 500)
    out = {"a": a, "b": b, "note": _text(p, "note", CAP_NOTE), "alternative_explanations": alts}
    if "answer" in p or "comparison" in p:
        from . import statement_ai_answer

        out |= statement_ai_answer.payload(p, r, problems)
    return out


def _payload_key_event(p: dict, r: Resolver, problems: list) -> dict:
    _keys(p, {"event", "explanation", "elements"}, "the key-event payload")
    event, ev = _ref_field(p, "event", ("event",), r, problems)
    elements = []
    for v in _list(p, "elements", MAX_ELEMENTS):
        canon, _ = r.check(v, ("element",), problems, field_name="elements")
        if canon not in elements:
            elements.append(canon)
    if ev is not None and KeyEventReview.objects.filter(proceeding=r.proceeding, event=ev.obj).exists():
        problems.append({"code": "exists", "message": f"{event} already has a key-event review."})
    return {"event": event, "explanation": _text(p, "explanation", CAP_EXPLANATION), "elements": elements}


SEARCH_TARGETS = ("event", "prop", "incident", "claim", "element", "item", "inference")


def _payload_search_term(p: dict, r: Resolver, problems: list) -> dict:
    _keys(p, {"term", "kind", "target"}, "the search term payload")
    term = _text(p, "term", CAP_TERM, required=True)
    kind = _choice(p, "kind", SearchTerm.Kind.values, default=SearchTerm.Kind.ALIAS)
    target, res = _ref_field(p, "target", SEARCH_TARGETS, r, problems)
    if res is not None and SearchTerm.objects.filter(
        proceeding=r.proceeding, term__iexact=term, target_kind=res.kind, target_id=res.obj.id
    ).exists():
        problems.append({"code": "exists", "message": f'"{term}" is already a search term for {target}.'})
    return {"term": term, "kind": kind, "target": target}


PAYLOADS = {
    Kind.EVENT: _payload_event,
    Kind.DATE_ASSERTION: _payload_date_assertion,
    Kind.EVENT_RELATION: _payload_event_relation,
    Kind.PROPOSITION: _payload_proposition,
    Kind.CLAIM_EVENT: _payload_claim_event,
    Kind.INCIDENT_LINK: _payload_incident_link,
    Kind.INFERENCE: _payload_inference,
    Kind.COMMON_ORIGIN: _payload_common_origin,
    Kind.INCONSISTENCY: _payload_inconsistency,
    Kind.KEY_EVENT: _payload_key_event,
    Kind.SEARCH_TERM: _payload_search_term,
}


# ------------------------------------------------------------------ citations


@dataclass
class CitationRow:
    reference: str
    role: str
    anchor: Anchor | None = None
    quote: str = ""
    resolved: bool = False
    problem: str = ""


def _citations(value, r: Resolver, problems: list) -> list[CitationRow]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise _shape("'citations' must be a list.")
    if len(value) > MAX_CITATIONS:
        raise _shape(f"Cite at most {MAX_CITATIONS} passages.")
    rows: list[CitationRow] = []
    seen = set()
    for i, c in enumerate(value):
        if isinstance(c, str):
            c = {"ref": c}
        if not isinstance(c, dict):
            raise _shape(f"Citation {i + 1} must be an object {{ref, role}}.")
        _keys(c, CITATION_KEYS, f"citation {i + 1}")
        role = _choice(c, "role", Role.values, default=Role.SUPPORTS)
        kind, ident = parse_ref(c.get("ref"))
        raw = f"{kind}:{ident}"
        if kind not in CITABLE:
            msg = f"{raw} cannot be cited; cite a passage (anchor:<id>) or an evidence use (use:<id>)."
            problems.append({"code": "wrong_kind", "message": msg})
            row = CitationRow(reference=raw, role=role, problem=msg)
        else:
            res = r.resolve(raw, CITABLE)
            if res is None:
                msg = unavailable_message(raw)
                problems.append({"code": "unavailable", "message": msg})
                row = CitationRow(reference=raw, role=role, problem=msg)
            else:
                anchor = res.obj if res.kind == "anchor" else res.obj.anchor
                row = CitationRow(reference=res.ref, role=role, anchor=anchor, quote=anchor.quote or anchor.description,
                                  resolved=True)
        key = (row.reference, row.role)
        if key in seen:
            continue
        seen.add(key)
        rows.append(row)
    return rows


def _require_citations(kind: str, payload: dict, rows: list[CitationRow]) -> None:
    roles = {c.role for c in rows}
    if kind == Kind.EVENT and not roles & {Role.DESCRIBES, Role.SUPPORTS}:
        raise _shape("An event needs at least one cited passage that describes or supports it.")
    if kind == Kind.CLAIM_EVENT and not rows:
        raise _shape("An allegation event link needs a cited passage.")
    if kind == Kind.DATE_ASSERTION and not rows:
        raise _shape("A date assertion needs the passage that words the date.")
    if kind == Kind.EVENT_RELATION and payload.get("relation_type") in CAUSAL and not rows:
        raise _shape("A causal relationship needs at least one cited passage.")


# ------------------------------------------------------------------ validation


@dataclass
class Validated:
    kind: str
    payload: dict
    rationale: str
    unresolved_questions: list[str]
    citations: list[CitationRow]
    problems: list[dict]
    idempotency_key: str

    @property
    def citations_ok(self) -> bool:
        return all(c.resolved for c in self.citations)


def validate(proceeding: Proceeding, user, candidate, *, destination: str = policy.UI) -> Validated:
    """Shape-check and resolve one candidate. Shape errors raise; reference problems are collected."""
    if not isinstance(candidate, dict):
        raise _shape("Send a candidate object with 'kind' and 'payload'.")
    _keys(candidate, CANDIDATE_KEYS, "the candidate")
    kind = _choice(candidate, "kind", Kind.values)
    payload = candidate.get("payload")
    if not isinstance(payload, dict):
        raise _shape("'payload' must be an object.")
    r = Resolver(proceeding, user, destination)
    problems: list[dict] = []
    normalised = PAYLOADS[kind](payload, r, problems)
    rows = _citations(candidate.get("citations"), r, problems)
    _require_citations(kind, normalised, rows)
    questions = _strings(_list(candidate, "unresolved_questions", MAX_QUESTIONS), "unresolved_questions",
                         CAP_QUESTION)
    key = candidate.get("idempotency_key")
    if key is not None and not isinstance(key, str):
        raise _shape("'idempotency_key' must be text.")
    key = (key or "").strip()
    if len(key) > CAP_KEY:
        raise _shape(f"Keep 'idempotency_key' under {CAP_KEY} characters.")
    return Validated(kind=kind, payload=normalised, rationale=_text(candidate, "rationale", CAP_RATIONALE),
                     unresolved_questions=questions, citations=rows, problems=_dedupe(problems),
                     idempotency_key=key)


def _dedupe(problems: list[dict]) -> list[dict]:
    out, seen = [], set()
    for p in problems:
        k = (p["code"], p["message"])
        if k not in seen:
            seen.add(k)
            out.append(p)
    return out
