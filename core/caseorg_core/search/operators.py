"""Query operators for ordinary search.

``parse(q, known_kinds)`` splits a query into free text and filters. ``select(...)`` turns the scoping filters into
the set of result keys (``kind:id`` as search.service builds them) this proceeding may see; search.service then
keeps only results inside that set, or, with no free text, lists the set itself (``listing``). Everything here is
plain database reads: no model, no network, and it works with every AI profile turned off.

Operators (``name:value``; a value with spaces may be quoted, e.g. ``claim:"A1"``):

=====================  ===========================================================================================
``kind:<kind>``        Only results of that kind (``event``, ``claim``, ``proposition``, ``inference`` …; also
                       ``allegation``, ``prop``, ``step``, ``item``, ``passage``, ``note``). Several are or-ed; they
                       narrow the ``kinds`` parameter, never widen it.
``case:<code>``        This proceeding's code: no effect. Any other code matches nothing (search covers one
                       proceeding; it never reaches into another).
``claim:<local id>``   The allegation, its pleaded paragraphs, its arguments, events linked to it, propositions
                       linked to it or its elements (not rejected) and shown reasoning steps that conclude on it, one
                       of its elements, or sit in one of its arguments.
``incident:<local id>`` The incident, its member events and propositions about those events (not rejected).
``event:<id>``         That event (``event:12``; the opaque reference used by the analysis tools).
``has:gap``            Records with a current gap (analysis.services.gaps): the proposition, reasoning step, event
                       or evidence item a gap points at, and every allegation a gap is recorded against.
``review:proposed``    Propositions and shown reasoning steps whose review status is proposed.
``review:reviewed``    Propositions and shown reasoning steps that someone has reviewed.
=====================  ===========================================================================================

Several scoping operators are and-ed (intersection). A ``name:value`` word that is not one of these, or a known
operator with a value it does not take (``has:typo``), stays in the free text as plain words and is reported in
``ignored``; it never turns into a broader query. Correspondence header operators (``from:``, ``to:``, ``subject:``,
``has:attachment``, ``before:``, ``after:``, ``privilege:``, ``type:``; correspondence.services.search) also stay in
the query, where that provider reads them, and are not reported as ignored. A filter naming a record this proceeding does not have (or may
not see) matches nothing, with the same notice for unknown and hidden records.

Visibility: every selected record is checked the way the matching search provider checks it (proceeding-owned
work product; ``visible_events``; ``inference_search.visible_step_ids``; ``Scope.items`` for evidence items;
rejected propositions excluded), so a filter can only remove results. Hidden records are neither listed nor counted.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

OPERATOR = re.compile(r"(?<!\S)(?P<name>[A-Za-z][A-Za-z_-]*):(?P<value>\"[^\"]*\"|“[^”]*”|[^\s\"“”]+)(?!\S)")
QUOTED = re.compile(r"\"[^\"]*\"|“[^”]*”")

SCOPING = ("claim", "incident", "event", "has", "review")
HAS_VALUES = ("gap",)
REVIEW_VALUES = ("proposed", "reviewed")
KIND_ALIASES = {
    "allegation": "claim", "prop": "proposition", "step": "inference", "reasoning": "inference",
    "item": "evidence_item", "document": "evidence_item", "passage": "evidence_passage", "note": "draft",
    "paragraph": "pleading_paragraph", "term": "analysis_term",
}
SUPPORTED = ("kind", "case", *SCOPING)


@dataclass
class Parsed:
    text: str
    kinds: set[str] | None = None  # from kind: operators; None when there were none
    case: str | None = None
    scopes: list[tuple[str, str]] = field(default_factory=list)
    applied: list[dict] = field(default_factory=list)
    ignored: list[str] = field(default_factory=list)

    @property
    def has_filters(self) -> bool:
        return bool(self.applied)


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] in "\"“" and value[-1] in "\"”":
        return value[1:-1].strip()
    return value


def _accept(name: str, value: str, known_kinds: set[str]) -> str | None:
    """The normalised value if ``name:value`` is an operator this module implements, else None."""
    if not value:
        return None
    if name == "kind":
        kind = KIND_ALIASES.get(value.lower(), value.lower())
        return kind if kind in known_kinds else None
    if name == "has":
        return value.lower() if value.lower() in HAS_VALUES else None
    if name == "review":
        return value.lower() if value.lower() in REVIEW_VALUES else None
    if name == "event":
        value = value.removeprefix("event:")
        return value if value.isdigit() else None
    if name in ("case", "claim", "incident"):
        return value[:40]
    return None


def _provider_operator(token: str) -> bool:
    """True when a registered provider reads this ``name:value`` itself (correspondence header operators)."""
    try:
        from caseorg_core.correspondence.services.search import parse_query
    except ImportError:
        return False
    try:
        return bool(parse_query(token).used_operators)
    except Exception:  # noqa: BLE001 - a provider's parser must never break search
        return False


def parse(q: str, known_kinds: set[str]) -> Parsed:
    """Split ``q`` into free text and operators. Words inside a quoted phrase are never operators."""
    q = q or ""
    quoted = [m.span() for m in QUOTED.finditer(q)]
    parsed = Parsed(text="")
    cuts: list[tuple[int, int]] = []
    for m in OPERATOR.finditer(q):
        if any(s <= m.start() < e for s, e in quoted):
            continue
        name, raw = m.group("name").lower(), m.group("value")
        value = _accept(name, _unquote(raw), known_kinds)
        if value is None:
            if not _provider_operator(m.group(0)):
                parsed.ignored.append(m.group(0))
            continue
        cuts.append(m.span())
        parsed.applied.append({"name": name, "value": value})
        if name == "kind":
            parsed.kinds = (parsed.kinds or set()) | {value}
        elif name == "case":
            parsed.case = value
        else:
            parsed.scopes.append((name, value))
    text, pos = [], 0
    for s, e in cuts:
        text.append(q[pos:s])
        pos = e
    text.append(q[pos:])
    parsed.text = " ".join("".join(text).split())
    return parsed


# ------------------------------------------------------------------ selection


@dataclass
class Selection:
    keys: set[str] | None  # None: no scoping filter (only kind:/case:)
    listing: list[dict] = field(default_factory=list)  # hits for ``keys``, used when there is no free text
    notices: list[str] = field(default_factory=list)


class _Visible:
    """Lazily computed visible records of one proceeding (each set built once per search)."""

    def __init__(self, user, proceeding, sc):
        self.user, self.p, self.sc = user, proceeding, sc
        self._events = self._steps = None

    @property
    def events(self) -> set[int]:
        if self._events is None:
            from caseorg_core.chronology.services import visible_events

            self._events = set(visible_events(self.p).values_list("id", flat=True))
        return self._events

    @property
    def steps(self) -> set[int]:
        if self._steps is None:
            from caseorg_legal.analysis.services.inference_search import visible_step_ids

            self._steps = visible_step_ids(self.p)
        return self._steps

    def props(self):
        from caseorg_legal.analysis.models import FactualProposition, ReviewStatus

        return FactualProposition.objects.filter(proceeding=self.p).exclude(review_status=ReviewStatus.REJECTED)


def _claim_keys(v: _Visible, local_id: str) -> set[str] | None:
    from django.db.models import Q

    from caseorg_legal.analysis.models import ElementProposition, InferenceStep
    from caseorg_legal.arguments.models import Argument
    from caseorg_core.cases.models import ClaimIssue
    from caseorg_core.chronology.models import ClaimEvent

    claim = ClaimIssue.objects.filter(proceeding=v.p, local_id__iexact=local_id).first()
    if claim is None:
        return None
    keys = {f"claim:{claim.id}"}
    keys |= {f"para:{pid}" for pid in claim.paragraph_links.values_list("paragraph_id", flat=True)}
    keys |= {f"argument:{aid}" for aid in Argument.objects.filter(proceeding=v.p, claim=claim).values_list("id", flat=True)}
    keys |= {f"event:{eid}" for eid in ClaimEvent.objects.filter(claim=claim).values_list("event_id", flat=True)
             if eid in v.events}
    prop_ids = set(ElementProposition.objects.filter(claim=claim).values_list("proposition_id", flat=True))
    keys |= {f"proposition:{pid}" for pid in v.props().filter(id__in=prop_ids).values_list("id", flat=True)}
    steps = InferenceStep.objects.filter(proceeding=v.p).filter(
        Q(conclusion_claim=claim) | Q(conclusion_element__claim=claim) | Q(argument__claim=claim)
    ).values_list("id", flat=True)
    keys |= {f"inference:{sid}" for sid in steps if sid in v.steps}
    return keys


def _incident_keys(v: _Visible, local_id: str) -> set[str] | None:
    from caseorg_legal.analysis.models import Incident

    inc = Incident.objects.filter(proceeding=v.p, local_id__iexact=local_id).first()
    if inc is None:
        return None
    events = {eid for eid in inc.memberships.values_list("event_id", flat=True) if eid in v.events}
    keys = {f"incident:{inc.id}"} | {f"event:{eid}" for eid in events}
    keys |= {f"proposition:{pid}" for pid in v.props().filter(event_id__in=events).values_list("id", flat=True)}
    return keys


def _event_keys(v: _Visible, value: str) -> set[str] | None:
    return {f"event:{value}"} if int(value) in v.events else None


def _gap_keys(v: _Visible) -> set[str]:
    from caseorg_legal.analysis.services import gaps
    from caseorg_core.cases.models import ClaimIssue

    claim_ids = dict(ClaimIssue.objects.filter(proceeding=v.p).values_list("local_id", "id"))
    prefix = {"prop": "proposition", "inference": "inference", "event": "event", "item": "item"}
    keys: set[str] = set()
    for row in gaps.derive_all(v.p):
        target = row.get("target") or {}
        if target.get("kind") in prefix and target.get("id") is not None:
            keys.add(f"{prefix[target['kind']]}:{target['id']}")
        keys |= {f"claim:{claim_ids[c]}" for c in gaps.claims_of(row) if c in claim_ids}
    # Gaps are derived from visible rows only; check again so a key can never name a hidden record.
    return {k for k in keys if _key_visible(v, k)}


def _review_keys(v: _Visible, status: str) -> set[str]:
    from caseorg_legal.analysis.models import InferenceStep

    keys = {f"proposition:{pid}" for pid in v.props().filter(review_status=status).values_list("id", flat=True)}
    steps = InferenceStep.objects.filter(proceeding=v.p, review_status=status).values_list("id", flat=True)
    return keys | {f"inference:{sid}" for sid in steps if sid in v.steps}


def _key_visible(v: _Visible, key: str) -> bool:
    kind, _, raw = key.partition(":")
    ident = int(raw)
    if kind == "event":
        return ident in v.events
    if kind == "inference":
        return ident in v.steps
    if kind == "item":
        return ident in v.sc.items
    if kind == "proposition":
        return v.props().filter(id=ident).exists()
    return True  # claims are this proceeding's own rows (looked up by proceeding above)


NAMES = {"claim": "allegation", "incident": "incident", "event": "event"}


def select(user, proceeding, sc, parsed: Parsed) -> Selection:
    """The visible result keys the scoping operators allow (intersection), and a notice for each empty filter."""
    sel = Selection(keys=None)
    if parsed.case is not None and parsed.case.casefold() != proceeding.code.casefold():
        sel.keys = set()
        sel.notices.append(f"case:{parsed.case} names another case; this search covers {proceeding.code} only.")
        return sel
    v = _Visible(user, proceeding, sc)
    for name, value in parsed.scopes:
        if name == "claim":
            keys = _claim_keys(v, value)
        elif name == "incident":
            keys = _incident_keys(v, value)
        elif name == "event":
            keys = _event_keys(v, value)
        elif name == "has":
            keys = _gap_keys(v)
        else:
            keys = _review_keys(v, value)
        if keys is None:
            sel.notices.append(f"No {NAMES[name]} {value} in this case.")
            keys = set()
        sel.keys = keys if sel.keys is None else sel.keys & keys
    return sel


# ------------------------------------------------------------------ listing (filters without free text)


def listing(user, proceeding, sc, keys: set[str], wanted: set[str]) -> list[dict]:
    """Result rows for ``keys`` in the shapes search.service and the providers use, in a stable order."""
    from caseorg_legal.analysis.models import FactualProposition, Incident, InferenceStep
    from caseorg_legal.arguments.models import Argument
    from caseorg_core.cases.models import ClaimIssue, PleadingParagraph
    from caseorg_core.chronology.models import Event

    from . import service

    by_kind: dict[str, list[int]] = {}
    for key in keys:
        kind, _, raw = key.partition(":")
        by_kind.setdefault(kind, []).append(int(raw))
    code = proceeding.code
    match = ["filter"]
    out: list[dict] = []

    def ids(kind):
        return sorted(by_kind.get(kind, []))

    if "claim" in wanted:
        claims = ClaimIssue.objects.filter(proceeding=proceeding, id__in=ids("claim")).prefetch_related(
            service._paragraph_prefetch()).order_by("order", "id")
        out += [service.claim_result(proceeding, c, match) for c in claims]
    if "pleading_paragraph" in wanted:
        for para in service._paragraphs(proceeding).filter(id__in=ids("para")):
            out.append(service.paragraph_result(proceeding, para, match,
                                                service.excerpt_around(para.text, [])))
    if "argument" in wanted:
        for a in Argument.objects.filter(proceeding=proceeding, id__in=ids("argument")).select_related("claim"):
            out.append({"kind": "argument", "key": f"argument:{a.id}", "id": a.id,
                        "title": f"{a.claim.local_id} · {a.title}", "excerpt": (a.text or a.title)[:240],
                        "url": f"/c/{code}/claims/{a.claim.local_id}?tab=arguments"})
    if "event" in wanted:
        for e in Event.objects.filter(id__in=ids("event"), links__proceeding=proceeding).distinct().order_by(
                "date_start", "id"):
            out.append({"kind": "event", "key": f"event:{e.id}", "id": e.id,
                        "title": f"{e.date_label} · {e.description[:120]}", "excerpt": e.description[:240],
                        "url": f"/c/{code}/chronology?event={e.id}"})
    if "incident" in wanted:
        for inc in Incident.objects.filter(proceeding=proceeding, id__in=ids("incident")):
            out.append({"kind": "incident", "key": f"incident:{inc.id}", "id": inc.id,
                        "title": f"{inc.local_id} · {inc.label[:120]}", "excerpt": (inc.summary or inc.label)[:240],
                        "url": f"/c/{code}/analysis/map?root=incident:{inc.id}"})
    if "proposition" in wanted:
        for prop in FactualProposition.objects.filter(proceeding=proceeding, id__in=ids("proposition")).exclude(
                review_status="rejected"):
            out.append({"kind": "proposition", "key": f"proposition:{prop.id}", "id": prop.id,
                        "title": f"{prop.local_id} · {prop.text[:120]}", "excerpt": prop.text[:240],
                        "review_status": prop.review_status,
                        "url": f"/c/{code}/analysis/matrix?proposition={prop.local_id}"})
    if "inference" in wanted:
        steps = InferenceStep.objects.filter(proceeding=proceeding, id__in=ids("inference")).select_related(
            "conclusion_claim", "conclusion_element__claim")
        for step in steps:
            claim = step.conclusion_claim or (step.conclusion_element.claim if step.conclusion_element_id else None)
            url = f"/c/{code}/analysis/proof?inference={step.local_id}"
            if claim is not None:
                url = f"/c/{code}/analysis/proof?claim={claim.local_id}&inference={step.local_id}"
            out.append({"kind": "inference", "key": f"inference:{step.id}", "id": step.id,
                        "title": f"{step.local_id} · reasoning step", "excerpt": step.reasoning[:240],
                        "review_status": step.review_status, "url": url})
    if "evidence_item" in wanted:
        for item_id in ids("item"):
            item = sc.items.get(item_id)
            if item is not None:
                out.append(service.item_result(sc, item, match))
    for row in out:
        row.setdefault("match", match)
        row.setdefault("highlights", [])
        row.setdefault("label", "")
        row.setdefault("snippet", row.get("excerpt", ""))
    return out


def result_key(row: dict) -> str:
    """The key a result row stands for; an analysis_term hit stands for its target record."""
    if row.get("kind") == "analysis_term" and row.get("target_kind"):
        prefix = {"prop": "proposition"}.get(row["target_kind"], row["target_kind"])
        return f"{prefix}:{row.get('target_id')}"
    return row["key"]
