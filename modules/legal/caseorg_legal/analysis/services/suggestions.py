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

import datetime as dt
import re
from dataclasses import dataclass, field
from functools import cached_property
from urllib.parse import quote as urlquote

from django.db import IntegrityError, transaction
from django.utils import timezone

from caseorg_legal.arguments.models import EvidenceUse
from caseorg_legal.arguments.sources import SourceScope
from caseorg_core.cases.models import ClaimIssue, Proceeding, ProceedingParty
from caseorg_core.chronology.models import EventRelation, Precision, RangeMeaning
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import EvidenceItem
from caseorg_core.review import policy

from ..models import (
    FactualProposition,
    GraphSuggestion,
    Incident,
    IncidentEvent,
    InferencePremise,
    InferenceStep,
    KeyEventReview,
    LegalElement,
    PremiseGroup,
    ReasoningSource,
    SearchTerm,
    SuggestionCitation,
    SuggestionReview,
)
from .common import AnalysisError, bump, check_revision, next_local_id
from .origins import OriginIndex, rule_candidate_key

NOT_FOUND = "No such record in this proceeding."
PREFIX = "SG"
LIST_LIMIT = 500

Kind = GraphSuggestion.Kind
Status = GraphSuggestion.Status
Origin = GraphSuggestion.Origin
Role = SuggestionCitation.Role

REF_KINDS = ("event", "anchor", "use", "incident", "claim", "element", "prop", "inference", "item", "party")
CITABLE = ("anchor", "use")
LOCAL_ID_KINDS = ("incident", "claim", "prop", "inference")

# Length caps (characters / items).
CAP_DESCRIPTION = 2000
CAP_TEXT = 10000
CAP_NOTE = 2000
CAP_EXPLANATION = 5000
CAP_RATIONALE = 10000
CAP_QUESTION = 500
MAX_QUESTIONS = 20
MAX_CITATIONS = 20
CAP_TERM = 200
CAP_LABEL = 40
CAP_DATE_TEXT = 200
CAP_REF = 120
CAP_KEY = 160
MAX_ITEMS = 50
MAX_GROUPS = 10
MAX_PREMISES = 20
MAX_ALTERNATIVES = 10
MAX_ELEMENTS = 20

CANDIDATE_KEYS = {"kind", "payload", "rationale", "unresolved_questions", "citations", "idempotency_key"}
CITATION_KEYS = {"ref", "role", "quote"}  # a proposer's "quote" is accepted and ignored
DATE_KEYS = {"precision", "date_start", "date_end", "range_meaning", "time", "timezone", "date_text"}
CAUSAL = {EventRelation.Kind.CAUSES, EventRelation.Kind.CONTRIBUTED_TO, EventRelation.Kind.RESULTED_IN,
          EventRelation.Kind.ALTERNATIVE_EXPLANATION}

# Payload keys the user may edit before accepting (plus "rationale").
EDITABLE: dict[str, list[str]] = {
    Kind.EVENT: ["description", "date", "claim", "incident", "incident_role"],
    Kind.DATE_ASSERTION: ["date", "date_text"],
    Kind.EVENT_RELATION: ["relation_type", "dispute_state"],
    Kind.PROPOSITION: ["text", "event", "claim", "element"],
    Kind.INCIDENT_LINK: ["role"],
    Kind.INFERENCE: ["reasoning"],
    Kind.COMMON_ORIGIN: ["basis"],
    Kind.INCONSISTENCY: ["note", "alternative_explanations"],
    Kind.KEY_EVENT: ["explanation", "elements"],
    Kind.SEARCH_TERM: ["term", "kind"],
}

OPEN = (Status.PROPOSED, Status.NEEDS_SOURCES, Status.UNRESOLVED)
# action -> (allowed from, to, note required)
TRANSITIONS = {
    "reject": ((Status.PROPOSED, Status.NEEDS_SOURCES, Status.UNRESOLVED), Status.REJECTED, True),
    "needs_sources": ((Status.PROPOSED, Status.UNRESOLVED), Status.NEEDS_SOURCES, True),
    "unresolved": ((Status.PROPOSED, Status.NEEDS_SOURCES), Status.UNRESOLVED, True),
    "reopen": ((Status.REJECTED, Status.NEEDS_SOURCES, Status.UNRESOLVED), Status.PROPOSED, False),
    "accept": ((Status.PROPOSED,), Status.ACCEPTED, False),
}
ACTIONS = tuple(TRANSITIONS)


def not_found() -> AnalysisError:
    return AnalysisError(NOT_FOUND, 404, "not_found")


def _shape(message: str) -> AnalysisError:
    return AnalysisError(message, 400, "invalid")


def unavailable_message(ref: str) -> str:
    """The one message for unknown, hidden, foreign and destination-denied references."""
    return f"{ref} is not available to this proceeding."


def short(text: str, n: int = 80) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def reader_href(code: str, anchor: Anchor) -> str:
    label = urlquote(anchor.version.evidence_item.label, safe="")
    href = f"/c/{code}/read/{label}?v={anchor.version.number}"
    if anchor.page_start:
        href += f"&page={anchor.page_start}"
    return href + f"&anchor={anchor.id}"


def _pages(anchor: Anchor) -> str:
    if not anchor.page_start:
        return ""
    if anchor.page_end and anchor.page_end != anchor.page_start:
        return f" pp. {anchor.page_start}–{anchor.page_end}"
    return f" p. {anchor.page_start}"


# ------------------------------------------------------------------ references


def parse_ref(value) -> tuple[str, str]:
    """``"event:12"`` -> ``("event", "12")``. Malformed references are shape errors."""
    if not isinstance(value, str) or ":" not in value or len(value) > CAP_REF:
        raise _shape("References look like 'event:12', 'anchor:52' or 'prop:P3'.")
    kind, _, ident = value.strip().partition(":")
    kind, ident = kind.strip().lower(), ident.strip()
    if kind not in REF_KINDS or not ident:
        raise _shape(f"Unknown reference '{short(value, 40)}'. Use one of: {', '.join(k + ':' for k in REF_KINDS)}.")
    return kind, ident


# Placeholder reference kind -> the suggestion kind whose accepted record it stands for.
PLACEHOLDER_KINDS = {"prop": Kind.PROPOSITION, "inference": Kind.INFERENCE}
RE_PLACEHOLDER = re.compile(r"^SG\d+$")


def placeholder_suggestion(proceeding: Proceeding, kind: str, ident: str) -> GraphSuggestion | None:
    """The suggestion a ``prop:SG<n>`` / ``inference:SG<n>`` placeholder names (of the matching kind), else None."""
    if kind not in PLACEHOLDER_KINDS or not RE_PLACEHOLDER.match(ident or ""):
        return None
    return GraphSuggestion.objects.filter(proceeding=proceeding, local_id=ident, kind=PLACEHOLDER_KINDS[kind]).first()


def accepted_ref(sg: GraphSuggestion) -> str | None:
    """``prop:P9`` / ``inference:I7`` for an accepted proposition or reasoning-step suggestion, else None."""
    if sg.status != Status.ACCEPTED or not sg.accepted_id:
        return None
    if sg.accepted_kind == "proposition":
        local = FactualProposition.objects.filter(id=sg.accepted_id).values_list("local_id", flat=True).first()
        return f"prop:{local}" if local else None
    if sg.accepted_kind == "inference":
        local = InferenceStep.objects.filter(id=sg.accepted_id).values_list("local_id", flat=True).first()
        return f"inference:{local}" if local else None
    return None


def placeholder_message(raw: str, sg: GraphSuggestion) -> str:
    if sg.status == Status.ACCEPTED:
        made = accepted_ref(sg)
        return (f"{raw} stands for suggestion {sg.local_id}, which was accepted"
                + (f" as {made}; choose {made}." if made else "; choose the record it created."))
    if sg.status == Status.REJECTED:
        return f"{raw} stands for suggestion {sg.local_id}, which was rejected; choose another record."
    return (f"{raw} stands for suggestion {sg.local_id}, which is not accepted yet; it is replaced by the new "
            f"record's reference when {sg.local_id} is accepted.")


def _sg_words(sg: GraphSuggestion) -> str:
    p = sg.payload or {}
    return short(p.get("text") or p.get("reasoning") or sg.get_kind_display(), 70)


@dataclass
class Resolved:
    kind: str
    obj: object
    ref: str  # canonical


@dataclass
class Resolver:
    """Resolves opaque references for one proceeding, user and destination, re-reading visibility each request.

    Under an AI destination every source a reference rests on must also pass ``review.policy.decide`` for that
    destination; a derived record (reasoning step) whose sources are not all permitted is unavailable.
    """

    proceeding: Proceeding
    user: object = None
    destination: str = policy.UI
    sc: SourceScope = field(init=False)
    _cache: dict = field(default_factory=dict, init=False)
    _versions: dict = field(default_factory=dict, init=False)
    _steps: set | None = field(default=None, init=False)

    def __post_init__(self):
        self.sc = SourceScope(self.proceeding)

    @property
    def ai(self) -> bool:
        return self.destination != policy.UI

    @property
    def code(self) -> str:
        return self.proceeding.code

    # -- destination checks
    def version_ok(self, version) -> bool:
        if not self.ai:
            return True
        if version.id not in self._versions:
            self._versions[version.id] = policy.decide(
                self.user, self.proceeding, version=version, destination=self.destination
            ).allowed
        return self._versions[version.id]

    def anchor_ok(self, anchor) -> bool:
        return anchor is not None and self.sc.anchor_visible(anchor) and self.version_ok(anchor.version)

    def use_ok(self, use) -> bool:
        return (use is not None and use.proceeding_id == self.proceeding.id and self.sc.use_visible(use)
                and self.version_ok(use.anchor.version))

    @property
    def step_ids(self) -> set[int]:
        if self._steps is None:
            from .inference_search import visible_step_ids

            self._steps = visible_step_ids(self.proceeding)
        return self._steps

    def step_ok(self, step: InferenceStep) -> bool:
        if step.id not in self.step_ids:
            return False
        if not self.ai:
            return True
        seen, todo = set(), [step.id]
        while todo:
            sid = todo.pop()
            if sid in seen:
                continue
            seen.add(sid)
            for p in InferencePremise.objects.filter(group__inference_id=sid).select_related(
                "evidence_use__anchor__version"
            ):
                if p.evidence_use_id and not self.version_ok(p.evidence_use.anchor.version):
                    return False
                if p.inference_id:
                    todo.append(p.inference_id)
            for src in ReasoningSource.objects.filter(inference_id=sid).select_related(
                "evidence_use__anchor__version", "anchor__version"
            ):
                anchor = src.evidence_use.anchor if src.evidence_use_id else src.anchor
                if anchor is not None and not self.version_ok(anchor.version):
                    return False
        return True

    # -- lookup
    def _lookup(self, kind: str, ident: str) -> Resolved | None:
        p = self.proceeding
        num = int(ident) if ident.isdigit() else None

        def by_local(qs):
            return qs.filter(id=num).first() if num is not None else qs.filter(local_id=ident).first()

        if kind == "event":
            from caseorg_core.chronology.services import visible_events

            obj = visible_events(p).filter(id=num).first() if num is not None else None
            return Resolved(kind, obj, f"event:{obj.id}") if obj else None
        if kind == "anchor":
            obj = Anchor.objects.select_related("version__evidence_item").filter(id=num).first() if num else None
            return Resolved(kind, obj, f"anchor:{obj.id}") if obj is not None and self.anchor_ok(obj) else None
        if kind == "use":
            obj = (EvidenceUse.objects.select_related("anchor__version__evidence_item", "claim", "proposition")
                   .filter(id=num, proceeding=p).first()) if num else None
            return Resolved(kind, obj, f"use:{obj.id}") if obj is not None and self.use_ok(obj) else None
        if kind == "incident":
            obj = by_local(Incident.objects.filter(proceeding=p))
            return Resolved(kind, obj, f"incident:{obj.local_id}") if obj else None
        if kind == "claim":
            obj = by_local(ClaimIssue.objects.filter(proceeding=p))
            return Resolved(kind, obj, f"claim:{obj.local_id}") if obj else None
        if kind == "element":
            obj = (LegalElement.objects.select_related("claim").filter(id=num, claim__proceeding=p).first()
                   if num else None)
            return Resolved(kind, obj, f"element:{obj.id}") if obj else None
        if kind == "prop":
            obj = by_local(FactualProposition.objects.filter(proceeding=p))
            return Resolved(kind, obj, f"prop:{obj.local_id}") if obj else None
        if kind == "inference":
            obj = by_local(InferenceStep.objects.filter(proceeding=p))
            return Resolved(kind, obj, f"inference:{obj.local_id}") if obj is not None and self.step_ok(obj) else None
        if kind == "item":
            obj = EvidenceItem.objects.filter(label=ident).first()
            if obj is None or not self.sc.item_visible(obj.id):
                return None
            if self.ai and not policy.decide(self.user, p, item=obj, destination=self.destination).allowed:
                return None
            return Resolved(kind, obj, f"item:{obj.label}")
        if kind == "party":
            obj = (ProceedingParty.objects.select_related("party").filter(id=num, proceeding=p).first()
                   if num else None)
            return Resolved(kind, obj, f"party:{obj.id}") if obj else None
        return None

    def resolve(self, value, kinds=REF_KINDS) -> Resolved | None:
        """The visible record behind a reference, or None. Raises a shape error if it is malformed."""
        kind, ident = parse_ref(value)
        if kind not in kinds:
            return None
        key = (kind, ident)
        if key not in self._cache:
            self._cache[key] = self._lookup(kind, ident)
        return self._cache[key]

    def check(self, value, kinds, problems: list, *, field_name: str = "") -> tuple[str, Resolved | None]:
        """Canonical reference and its record; a problem (never a refusal) when it does not resolve."""
        kind, ident = parse_ref(value)
        raw = f"{kind}:{ident}"
        if kind not in kinds:
            where = f" for '{field_name}'" if field_name else ""
            problems.append({"code": "wrong_kind",
                             "message": f"{raw} is the wrong kind of record{where}; expected {_or(kinds)}."})
            return raw, None
        res = self.resolve(value, kinds)
        if res is None:
            sg = self.placeholder(kind, ident)
            if sg is not None:
                problems.append({"code": "placeholder", "message": placeholder_message(raw, sg)})
            else:
                problems.append({"code": "unavailable", "message": unavailable_message(raw)})
            return raw, None
        return res.ref, res

    def placeholder(self, kind: str, ident: str) -> GraphSuggestion | None:
        key = ("placeholder", kind, ident)
        if key not in self._cache:
            self._cache[key] = placeholder_suggestion(self.proceeding, kind, ident)
        return self._cache[key]

    # -- plain labels (only for records resolved here)
    def label(self, res: Resolved) -> str:
        o = res.obj
        if res.kind == "event":
            return f"{short(o.description, 80)} ({o.date_label})"
        if res.kind == "anchor":
            return f"{o.version.evidence_item.label}{_pages(o)}"
        if res.kind == "use":
            return f"Evidence use {o.id} ({o.anchor.version.evidence_item.label}{_pages(o.anchor)})"
        if res.kind == "incident":
            return f"{o.local_id} · {o.label}"
        if res.kind == "claim":
            return f"{o.local_id} · {o.title}"
        if res.kind == "element":
            return f"{o.claim.local_id} · {o.label}"
        if res.kind == "prop":
            return f"{o.local_id} · {short(o.text)}"
        if res.kind == "inference":
            return f"{o.local_id} · {short(o.reasoning)}"
        if res.kind == "item":
            return f"{o.label} · {o.title}"
        if res.kind == "party":
            return o.party.name
        return res.ref

    def href(self, res: Resolved) -> str:
        o, c = res.obj, self.code
        if res.kind == "event":
            return f"/c/{c}/analysis/timeline?event={o.id}"
        if res.kind == "anchor":
            return reader_href(c, o)
        if res.kind == "use":
            return reader_href(c, o.anchor)
        if res.kind == "incident":
            return f"/c/{c}/analysis/incidents/{urlquote(o.local_id, safe='')}"
        if res.kind == "claim":
            return f"/c/{c}/claims/{urlquote(o.local_id, safe='')}"
        if res.kind == "element":
            return f"/c/{c}/analysis/matrix?claim={urlquote(o.claim.local_id, safe='')}&element={o.id}"
        if res.kind == "prop":
            return f"/c/{c}/analysis/matrix?proposition={urlquote(o.local_id, safe='')}"
        if res.kind == "inference":
            return f"/c/{c}/analysis/proof?inference={urlquote(o.local_id, safe='')}"
        if res.kind == "item":
            return f"/c/{c}/evidence/{urlquote(o.label, safe='')}"
        return ""


def _or(kinds) -> str:
    names = [f"{k}:<id>" for k in kinds]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]


# ------------------------------------------------------------------ shape helpers


def _keys(d: dict, allowed: set, where: str) -> None:
    extra = sorted(set(d) - allowed)
    if extra:
        raise _shape(f"Unknown field{'s' if len(extra) > 1 else ''} in {where}: {', '.join(extra)}.")


def _text(d: dict, key: str, cap: int, *, required: bool = False) -> str:
    v = d.get(key)
    if v is None:
        if required:
            raise _shape(f"'{key}' is required.")
        return ""
    if not isinstance(v, str):
        raise _shape(f"'{key}' must be text.")
    v = v.strip()
    if required and not v:
        raise _shape(f"'{key}' is required.")
    if len(v) > cap:
        raise _shape(f"Keep '{key}' under {cap} characters.")
    return v


def _choice(d: dict, key: str, choices, *, default=None) -> str:
    v = d.get(key)
    if v in (None, "") and default is not None:
        return default
    if v not in list(choices):
        raise _shape(f"'{key}' must be one of: {', '.join(choices)}.")
    return v


def _list(d: dict, key: str, cap: int, *, required: bool = False, min_len: int = 0) -> list:
    v = d.get(key)
    if v is None:
        if required:
            raise _shape(f"'{key}' is required.")
        return []
    if not isinstance(v, list):
        raise _shape(f"'{key}' must be a list.")
    if len(v) > cap:
        raise _shape(f"'{key}' may have at most {cap} entries.")
    if len(v) < min_len:
        raise _shape(f"'{key}' needs at least {min_len} entries.")
    return v


def _strings(values: list, key: str, cap: int) -> list[str]:
    out = []
    for v in values:
        if not isinstance(v, str):
            raise _shape(f"Each entry of '{key}' must be text.")
        v = v.strip()
        if len(v) > cap:
            raise _shape(f"Keep each entry of '{key}' under {cap} characters.")
        if v:
            out.append(v)
    return out


def _ref_field(d: dict, key: str, kinds, r: Resolver, problems: list, *, required: bool = True):
    v = d.get(key)
    if v in (None, ""):
        if required:
            raise _shape(f"'{key}' is required.")
        return None, None
    return r.check(v, kinds, problems, field_name=key)


def _date(value, *, where: str = "date") -> dict:
    """Validate a date block with chronology's own rules; return it with ISO strings."""
    from caseorg_core.chronology.services import ChronologyError, _dates

    if not isinstance(value, dict):
        raise _shape(f"'{where}' must be an object with at least 'precision'.")
    _keys(value, DATE_KEYS, f"'{where}'")
    data = {}
    data["precision"] = _choice(value, "precision", Precision.values)
    for k in ("date_start", "date_end"):
        raw = value.get(k)
        if raw in (None, ""):
            data[k] = None
            continue
        try:
            data[k] = dt.date.fromisoformat(raw) if isinstance(raw, str) else None
        except ValueError:
            data[k] = None
        if data[k] is None:
            raise _shape(f"'{k}' must be a date like 2024-03-15.")
    raw_time = value.get("time")
    if raw_time in (None, ""):
        data["time"] = None
    else:
        try:
            data["time"] = dt.time.fromisoformat(raw_time) if isinstance(raw_time, str) else None
        except ValueError:
            data["time"] = None
        if data["time"] is None:
            raise _shape("'time' must be a time like 14:30.")
    if value.get("range_meaning") not in (None, ""):
        data["range_meaning"] = _choice(value, "range_meaning", RangeMeaning.values)
    data["timezone"] = _text(value, "timezone", 64)
    data["date_text"] = _text(value, "date_text", CAP_DATE_TEXT)
    try:
        out = _dates(data)
    except ChronologyError as exc:
        raise _shape(str(exc)) from exc
    return {
        "precision": out["precision"],
        "date_start": out["date_start"].isoformat() if out["date_start"] else None,
        "date_end": out["date_end"].isoformat() if out["date_end"] else None,
        "range_meaning": out["range_meaning"],
        "time": out["time"].isoformat(timespec="minutes") if out["time"] else None,
        "timezone": out["timezone"],
        "date_text": out["date_text"],
    }


def date_label(d: dict) -> str:
    """Plain words for a normalised date block."""
    from caseorg_core.chronology.models import format_date

    if not isinstance(d, dict):
        return ""
    precision = d.get("precision") or Precision.UNKNOWN
    start = dt.date.fromisoformat(d["date_start"]) if d.get("date_start") else None
    end = dt.date.fromisoformat(d["date_end"]) if d.get("date_end") else None
    label = format_date(start, precision)
    if end and end != start:
        if d.get("range_meaning") == RangeMeaning.BETWEEN:
            label = f"Between {label} and {format_date(end, precision)}"
        else:
            label = f"{label} – {format_date(end, precision)}"
    if d.get("time") and precision == Precision.DAY:
        label += f", {d['time']}"
        if d.get("timezone"):
            label += f" ({d['timezone']})"
    if d.get("date_text"):
        label += f' (worded "{d["date_text"]}")'
    return label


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
    event, _ = _ref_field(p, "event", ("event",), r, problems)
    date_text = _text(p, "date_text", CAP_DATE_TEXT, required=True)
    block = dict(p.get("date")) if isinstance(p.get("date"), dict) else p.get("date")
    if isinstance(block, dict):
        block["date_text"] = date_text
    return {"event": event, "date": _date(block), "date_text": date_text}


def _payload_event_relation(p: dict, r: Resolver, problems: list) -> dict:
    _keys(p, {"from_event", "to_event", "relation_type", "dispute_state"}, "the relationship payload")
    a, _ = _ref_field(p, "from_event", ("event",), r, problems)
    b, _ = _ref_field(p, "to_event", ("event",), r, problems)
    if a == b:
        raise _shape("A relationship needs two different events.")
    return {
        "from_event": a,
        "to_event": b,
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
    _keys(p, {"a", "b", "note", "alternative_explanations"}, "the inconsistency payload")
    a, _ = _ref_field(p, "a", ("anchor",), r, problems)
    b, _ = _ref_field(p, "b", ("anchor",), r, problems)
    if a == b:
        raise _shape("Compare two different passages.")
    alts = _strings(_list(p, "alternative_explanations", MAX_ALTERNATIVES), "alternative_explanations", 500)
    return {"a": a, "b": b, "note": _text(p, "note", CAP_NOTE), "alternative_explanations": alts}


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


def _qs():
    return GraphSuggestion.objects.select_related("created_by", "reviewed_by").prefetch_related(
        "citations__anchor__version__evidence_item", "reviews__reviewer"
    )


def suggestion_or_404(proceeding: Proceeding, local_id: str, *, lock: bool = False) -> GraphSuggestion:
    qs = GraphSuggestion.objects.select_for_update() if lock else _qs()
    s = qs.filter(proceeding=proceeding, local_id=local_id).first()
    if s is None:
        raise not_found()
    return s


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
        title = f"New event: {short(p.get('description', ''), 80)}"
        row("Creates", "A new event in this proceeding's chronology, with one account per cited passage")
        row("Description", p.get("description", ""))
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
    refs = (payload.get("a"), payload.get("b"))
    return not all(refs) or refs[0] == refs[1] or not ctx.all_visible(refs)


def _unavailable_title(s, ctx):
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
           "quote": "", "reader_href": None}
    if not c.resolved:
        return out
    if not ctx.citation_visible(c):
        out["problem"] = HIDDEN_CITATION
        return out
    a = c.anchor
    out.update({"resolved": True, "problem": "", "anchor_id": a.id, "item_label": a.version.evidence_item.label,
                "version": a.version.number, "page_start": a.page_start, "page_end": a.page_end,
                "quote": a.quote or a.description, "reader_href": reader_href(ctx.proceeding.code, a)})
    return out


def fact_payload(s: GraphSuggestion, ctx: ReadContext, *, include_message_date=False) -> dict | None:
    fact = (s.payload or {}).get("fact")
    if not fact:
        return None
    citations = list(s.citations.all())
    if len(citations) != 1 or not ctx.citation_visible(citations[0]):
        return None
    anchor = citations[0].anchor
    out = {"kind": fact["kind"], "stance": fact["stance"],
           "fields": {key: anchor.quote[start:end] for key, (start, end) in fact["fields"].items()}}
    if include_message_date:
        from .fact_sources import message_date

        out["message_date"] = message_date(anchor)
    return out


def _accepted_payload(s: GraphSuggestion, ctx: ReadContext) -> dict | None:
    if s.status != Status.ACCEPTED or not s.accepted_kind:
        return None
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


def detail_payload(s: GraphSuggestion, ctx: ReadContext) -> dict:
    out = summary_payload(s, ctx)
    fact = fact_payload(s, ctx, include_message_date=True)
    unavailable = _unavailable_title(s, ctx)
    hide = unavailable or (bool((s.payload or {}).get("fact")) and fact is None)
    out.update({
        "payload": {} if hide else {k: v for k, v in s.payload.items() if k != "fact"},
        "fact": fact,
        "preview": [] if hide else describe(s, ctx)[1],
        "rationale": "" if hide else s.rationale,
        "unresolved_questions": [] if hide else s.unresolved_questions or [],
        "problems": ([{"code": "reference_changed", "message": "The sources are no longer available together."}]
                     if unavailable else _problems_now(s, ctx)),
        "citations": [] if unavailable else [citation_payload(c, ctx) for c in s.citations.all()],
        "provenance": {"origin": s.origin, "rule": s.rule, "provider_name": s.provider_name, "model_id": s.model_id,
                       "run_id": s.run_id, "destination": s.destination,
                       "idempotency_key": "" if unavailable else s.idempotency_key},
        "edited": s.edited,
        "accepted": None if hide else _accepted_payload(s, ctx),
        "reviews": [] if hide else [review_row(r) for r in s.reviews.all()],
        "editable_fields": (EDITABLE.get(s.kind, []) + ["rationale"]) if not hide and s.status in OPEN else [],
        "references": inference_references(s, ctx),
    })
    return out


def detail(proceeding: Proceeding, user, local_id: str) -> dict:
    s = suggestion_or_404(proceeding, local_id)
    return detail_payload(s, ReadContext(proceeding, user))


def list_suggestions(proceeding: Proceeding, user, *, status: str | None = "proposed", kind: str | None = None,
                     origin: str | None = None) -> dict:
    status = status or Status.PROPOSED
    if status != "all" and status not in Status.values:
        raise _shape(f"'status' must be one of: all, {', '.join(Status.values)}.")
    if kind and kind not in Kind.values:
        raise _shape(f"'kind' must be one of: {', '.join(Kind.values)}.")
    if origin and origin not in Origin.values:
        raise _shape(f"'origin' must be one of: {', '.join(Origin.values)}.")
    base = GraphSuggestion.objects.filter(proceeding=proceeding)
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
    ctx = ReadContext(proceeding, user)
    return {"results": [summary_payload(s, ctx) for s in rows[:LIST_LIMIT]], "counts": counts,
            "truncated": len(rows) > LIST_LIMIT}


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
            editable = set(EDITABLE.get(s.kind, [])) | {"rationale"}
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
        bump(s)
        s.save()
        SuggestionReview.objects.create(suggestion=s, reviewer=user, from_status=from_status, to_status=to_status,
                                        note=note, changes=changes)
        if action == "accept":
            replace_placeholders(proceeding, user, s)
    return suggestion_or_404(proceeding, local_id)
