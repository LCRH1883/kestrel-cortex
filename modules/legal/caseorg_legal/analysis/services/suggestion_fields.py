"""Reading a suggestion's fields: limits, references and their resolver, and shape checks."""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from urllib.parse import quote as urlquote

from caseorg_legal.arguments.models import EvidenceUse
from caseorg_legal.arguments.sources import SourceScope
from caseorg_core.cases.models import ClaimIssue, Proceeding, ProceedingParty
from caseorg_core.cases.roles import shown
from caseorg_core.chronology.models import DateQualifier, EventRelation, Precision, RangeMeaning
from caseorg_core.citations.models import Anchor
from caseorg_core.documents import scope
from caseorg_core.review import policy

from ..models import (
    FactualProposition, GraphSuggestion, Incident, InferencePremise, InferenceStep, LegalElement,
    ReasoningSource, SuggestionCitation,
)
from .propositions import visible_propositions
from .common import AnalysisError, text_place

NOT_FOUND = "No such record in this proceeding."
PREFIX = "SG"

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
DATE_KEYS = {"precision", "date_start", "date_end", "range_meaning", "time", "timezone", "date_text", "date_qualifier"}
CAUSAL = {EventRelation.Kind.CAUSES, EventRelation.Kind.CONTRIBUTED_TO, EventRelation.Kind.RESULTED_IN,
          EventRelation.Kind.ALTERNATIVE_EXPLANATION}

# Payload keys the user may edit before accepting (plus "rationale").
EDITABLE: dict[str, list[str]] = {
    Kind.EVENT: ["description", "date", "claim", "incident", "incident_role"],
    Kind.DATE_ASSERTION: ["date", "date_text"],
    Kind.EVENT_RELATION: ["relation_type", "dispute_state"],
    Kind.PROPOSITION: ["text", "event", "claim", "element"],
    Kind.CLAIM_EVENT: ["role"],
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
    # CF7: the reason for a rejection is optional; when given it is kept as ``reject_reason`` and fed back to AI.
    "reject": ((Status.PROPOSED, Status.NEEDS_SOURCES, Status.UNRESOLVED), Status.REJECTED, False),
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
    if place := text_place(anchor):
        return f" {place}"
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
        from caseorg_core.ai.services.scope import anchor_withheld

        return (anchor is not None and self.sc.anchor_visible(anchor) and self.version_ok(anchor.version)
                and not anchor_withheld(anchor, self.proceeding, self.destination))

    def use_ok(self, use) -> bool:
        return (use is not None and use.proceeding_id == self.proceeding.id and self.sc.use_visible(use)
                and self.anchor_ok(use.anchor))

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

        if kind in ("claim", "event") and len(ident) == 36:
            from .claim_events import local_pk
            num = local_pk(kind, ident)
            if num is None:
                return None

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
            obj = by_local(visible_propositions(p))
            return Resolved(kind, obj, f"prop:{obj.local_id}") if obj else None
        if kind == "inference":
            obj = by_local(InferenceStep.objects.filter(proceeding=p))
            return Resolved(kind, obj, f"inference:{obj.local_id}") if obj is not None and self.step_ok(obj) else None
        if kind == "item":
            obj = scope.find_item(p, ident)
            if obj is None or not self.sc.item_visible(obj.id):
                return None
            if self.ai and not policy.decide(self.user, p, item=obj, destination=self.destination).allowed:
                return None
            return Resolved(kind, obj, f"item:{obj.label}")
        if kind == "party":
            obj = (ProceedingParty.objects.select_related("party").filter(id=num, proceeding=p).first()
                   if num else None)
            obj = shown(obj)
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
    if value.get("date_qualifier"):
        data["date_qualifier"] = _choice(value, "date_qualifier", DateQualifier.values)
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
        **({"date_qualifier": out["date_qualifier"]} if out["date_qualifier"] != DateQualifier.ON else {}),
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
    if d.get("date_qualifier") in DateQualifier.values and d["date_qualifier"] != DateQualifier.ON:
        label = f"{DateQualifier(d['date_qualifier']).label} {label}"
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
