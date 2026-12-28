"""``element:``, ``pattern:``, ``relation:`` and ``has:shared-source`` in search, and gaps of one element.

Contract: ``operator_keys`` in ``caseorg_core.search.record_filters``. Only records this proceeding may see are
returned, checked as their own screens check them, and a value that names nothing gets the same answer whether the
record is hidden, in another case or absent.
"""

from __future__ import annotations

import re
from collections import defaultdict

from django.db.models import Q

from caseorg_core.chronology.models import ClaimEvent, EventRelation
from caseorg_core.search.record_filters import FilterProblem, Picked, item_passages, page_passages
from caseorg_legal.arguments.models import Argument, ArgumentEvidence

from ..models import (
    ElementProposition,
    GraphSuggestion,
    InferenceStep,
    LegalElement,
    PatternHypothesis,
    ReasoningSource,
    ReviewStatus,
)

# relation: value -> what each kind of recorded link calls it
EVIDENCE = {"supports": "supports", "contradicts": "contradicts", "context": "context"}
PROPOSITION = {"supports": "supports", "contradicts": "challenges", "context": "background", "necessary": "necessary"}
REASONING = {"supports": "supports", "contradicts": "challenges", "qualifies": "qualifies"}
EVENTS = {str(kind): str(label) for kind, label in EventRelation.Kind.choices}
RELATIONS = tuple(dict.fromkeys([*EVIDENCE, *PROPOSITION, *REASONING, *EVENTS]))
ALIASES = {
    "supporting": "supports", "support": "supports", "contradicting": "contradicts", "contradict": "contradicts",
    "challenges": "contradicts", "contrary": "contradicts", "background": "context", "caused": "causes",
    "before": "precedes",
}


def operator_keys(v, name: str, value, *, claim=None, element: str = "", page: str = "") -> Picked | None:
    if name == "element":
        return _element(v, value, claim)
    if name == "gap":
        return _element_gaps(v, claim, element)
    if name == "pattern":
        return _pattern(v, value)
    if name == "relation":
        return _relation(v, value, claim, element)
    if name == "shared-source":
        return _shared_source(v)
    if name == "binder":
        from caseorg_legal.binders import search_provider

        return search_provider.pick(v, value, page)
    if name == "person":
        return _person(v, value)
    return None


def _steps(v) -> set[int]:
    from .search_filters import _steps as visible

    return visible(v)


def _props(v):
    from .search_filters import _props as visible

    return visible(v)


def _source_scope(v):
    from caseorg_legal.arguments.sources import SourceScope

    if "source_scope" not in v.cache:
        v.cache["source_scope"] = SourceScope(v.p)
    return v.cache["source_scope"]


# ------------------------------------------------------------------ element:


def _elements(v, value: str, claim=None) -> dict[int, LegalElement] | None:
    """Elements with this label (else with every word of it) and the elements under them; None when there are none."""
    cached = v.cache.setdefault("elements", {})
    key = (value, claim.id if claim else None)
    if key in cached:
        return cached[key]
    rows = list(LegalElement.objects.filter(claim__proceeding=v.p).exclude(
        review_status=ReviewStatus.REJECTED).select_related("claim"))
    wanted = " ".join(value.casefold().split())
    labels = {e.id: " ".join(e.label.casefold().split()) for e in rows}
    found = {i for i, label in labels.items() if label == wanted}
    if not found:
        words = re.findall(r"\w+", wanted)
        found = {i for i, label in labels.items()
                 if words and all(any(t.startswith(w) for t in re.findall(r"\w+", label)) for w in words)}
    known = bool(found)
    while children := {e.id for e in rows if e.parent_id in found and e.id not in found}:
        found |= children
    out = {e.id: e for e in rows if e.id in found and (claim is None or e.claim_id == claim.id)}
    cached[key] = out if known else None
    return cached[key]


def _element(v, value: str, claim) -> Picked | None:
    elements = _elements(v, value, claim)
    if elements is None:
        return None
    links = ElementProposition.objects.filter(element_id__in=elements).exclude(review_status=ReviewStatus.REJECTED)
    props = set(_props(v).filter(id__in=links.values("proposition_id")).values_list("id", flat=True))
    steps = InferenceStep.objects.filter(proceeding=v.p, conclusion_element_id__in=elements).values_list("id", flat=True)
    keys = {f"claim:{e.claim_id}" for e in elements.values()}
    keys |= {f"proposition:{i}" for i in props} | {f"inference:{i}" for i in steps if i in _steps(v)}
    labels = defaultdict(list)
    for e in elements.values():
        labels[f"claim:{e.claim_id}"].append(e.label)
    return Picked(keys=keys, notes={k: f"Element: {', '.join(found)}" for k, found in labels.items()})


def _element_gaps(v, claim, element: str) -> Picked | None:
    """Records with a gap that concerns this element: the claim only when the gap is the element's own."""
    from . import gaps
    from .search_filters import _key_visible

    elements = _elements(v, element, claim)
    if elements is None:
        return None
    # Only these gaps can concern what an element selects (its claim, propositions and reasoning steps).
    if "element_gap_rows" not in v.cache:
        c = gaps._Ctx(v.p)
        v.cache["element_gap_rows"] = [
            row for derive in (gaps._premise_gaps, gaps._contested_gaps, gaps._element_gaps) for row in derive(c)]
    keys: set[str] = set()
    notes: dict[str, str] = {}
    prefix = {"prop": "proposition", "inference": "inference"}
    for row in v.cache["element_gap_rows"]:
        target = row["target"]
        if target["kind"] in prefix:
            key = f"{prefix[target['kind']]}:{target['id']}"
            if not _key_visible(v, key):
                continue
        elif target["kind"] == "element" and target["id"] in elements:
            key = f"claim:{elements[target['id']].claim_id}"
        else:
            continue
        keys.add(key)
        if row["message"] not in notes.get(key, ""):
            notes[key] = " ".join(filter(None, (notes.get(key), row["message"])))
    return Picked(keys=keys, notes=notes)


# ------------------------------------------------------------------ pattern:


def _pattern(v, value: str) -> Picked | None:
    """The members recorded for a pattern: candidate and reviewed instances, counterexamples and context."""
    from .patterns import visible_members

    def plain(local_id: str) -> str:  # PAT-001 and pat-1 are the same pattern
        return re.sub(r"\d+", lambda m: str(int(m.group())), local_id.casefold())

    wanted = value.casefold()
    patterns = [p for p in PatternHypothesis.objects.filter(proceeding=v.p).select_related("proceeding")
                if plain(p.local_id) == plain(wanted) or p.label.casefold() == wanted]
    if not patterns:
        return None
    keys, notes, pages = set(), {}, defaultdict(set)
    for pattern in patterns:
        for member in visible_members(pattern):
            key = f"event:{member.event_id}" if member.event_id else f"incident:{member.incident_id}"
            if member.event_id and member.event_id not in v.events:
                continue
            keys.add(key)
            notes[key] = f"{member.get_relation_display()} in {pattern.local_id}"
            if member.anchor_id and _source_scope(v).anchor_visible(member.anchor):
                _add_pages(pages, member.anchor)
    return Picked(keys=keys, passages=page_passages(v.sc, pages), notes=notes)


def _add_pages(pages, anchor) -> None:
    if anchor.page_start:
        pages[anchor.version_id].update(range(anchor.page_start, (anchor.page_end or anchor.page_start) + 1))


# ------------------------------------------------------------------ relation:


def _relation(v, value: str, claim, element: str) -> Picked | None:
    """Evidence, arguments, propositions, reasoning steps and events recorded with this relationship.

    With ``claim`` or ``element``, only links that bear on it."""
    kind = re.sub(r"[\s-]+", "_", value.casefold())
    kind = ALIASES.get(kind, kind)
    if kind not in RELATIONS:
        choices = ", ".join(r.replace("_", "-") for r in RELATIONS)
        raise FilterProblem(f"relation:{value} is not a relationship this search knows. Use one of: {choices}.")
    elements = None
    if element and (elements := _elements(v, element, claim)) is None:
        raise FilterProblem(f"No element {element} in this case.")
    links = ElementProposition.objects.filter(claim__proceeding=v.p).exclude(review_status=ReviewStatus.REJECTED)
    if claim is not None:
        links = links.filter(claim=claim)
    if elements is not None:
        links = links.filter(element_id__in=elements)
    linked = set(links.values_list("proposition_id", flat=True)) if claim is not None or elements is not None else None

    keys: set[str] = set()
    notes: dict[str, str] = {}
    pages = defaultdict(set)
    if kind in EVIDENCE:
        _evidence(v, EVIDENCE[kind], claim, elements, linked, keys, notes, pages)
    if kind in PROPOSITION:
        ids = links.filter(role=PROPOSITION[kind]).values("proposition_id")
        keys |= {f"proposition:{i}" for i in _props(v).filter(id__in=ids).values_list("id", flat=True)}
    if kind in REASONING:
        keys |= {f"inference:{i}" for i in _reasoned(v, REASONING[kind], claim, elements)}
    if kind in EVENTS:
        _event_relations(v, kind, claim, linked, keys, notes)
    return Picked(keys=keys, passages=page_passages(v.sc, pages), notes=notes)


def _evidence(v, direction, claim, elements, linked, keys, notes, pages) -> None:
    from caseorg_legal.arguments.services import visible_uses

    shown = set(_props(v).values_list("id", flat=True))
    targets = defaultdict(set)
    for use in visible_uses(v.p, direction=direction):
        if use.proposition_id and use.proposition_id not in shown:
            continue
        by_claim = claim is not None and elements is None and use.claim_id == claim.id
        if linked is not None and not by_claim and use.proposition_id not in linked:
            continue
        targets[f"item:{use.evidence_item_id}"].add(use.target_label)
        _add_pages(pages, use.anchor)
    keys.update(targets)
    word = direction.capitalize() if direction != "context" else "Context for"
    notes.update({key: f"{word} {', '.join(sorted(names))}" for key, names in targets.items()})
    if elements is not None:
        return  # an argument is recorded on an allegation, not on one element
    arguments = ArgumentEvidence.objects.filter(
        role=direction, argument__proceeding=v.p, evidence_use_id__in=_source_scope(v).use_ids)
    if claim is not None:
        arguments = arguments.filter(argument__claim=claim)
    keys.update(f"argument:{i}" for i in arguments.values_list("argument_id", flat=True))


def _reasoned(v, direction, claim, elements) -> set[int]:
    """Shown steps with a cited source of this direction (a step is shown only when all its sources are)."""
    steps = InferenceStep.objects.filter(proceeding=v.p, id__in=ReasoningSource.objects.filter(
        direction=direction, inference__isnull=False).values("inference_id"))
    if claim is not None:
        steps = steps.filter(Q(conclusion_claim=claim) | Q(conclusion_element__claim=claim) | Q(argument__claim=claim))
    if elements is not None:
        steps = steps.filter(conclusion_element_id__in=elements)
    return {i for i in steps.values_list("id", flat=True) if i in _steps(v)}


def _event_relations(v, kind, claim, linked, keys, notes) -> None:
    from caseorg_core.chronology.services import View

    from .relations import _relations_qs

    near = None
    if linked is not None:
        near = set(_props(v).filter(id__in=linked, event__isnull=False).values_list("event_id", flat=True))
        if claim is not None:
            near |= set(ClaimEvent.objects.filter(claim=claim).values_list("event_id", flat=True))
    view = View(v.p)
    found = _relations_qs().filter(
        Q(proceeding__isnull=True) | Q(proceeding=v.p), kind=kind,
        from_event__in=v.events, to_event__in=v.events,
    ).exclude(review_status=EventRelation.ReviewStatus.REJECTED)
    for rel in found:
        if near is not None and not near & {rel.from_event_id, rel.to_event_id}:
            continue
        if not view.relation_visible(rel, rel.to_event):
            continue
        said = f"{rel.from_event.description[:60]} — {EVENTS[kind].lower()} — {rel.to_event.description[:60]}"
        for event in (rel.from_event_id, rel.to_event_id):
            keys.add(f"event:{event}")
            notes.setdefault(f"event:{event}", said)


# ------------------------------------------------------------------ has:shared-source


def _shared_source(v) -> Picked:
    """Evidence recorded as one source with other evidence shown here.

    Counts the same file held twice, groups a person reviewed as one origin, and common origins a person accepted from
    a suggestion. A suggestion nobody accepted, a group only proposed, and one reviewed as independent do not count.
    A group with only one member shown here is not mentioned: that would tell that another one exists."""
    from .origins import PROPOSED, REVIEWED, OriginIndex

    index = OriginIndex(v.p)
    accepted = set(GraphSuggestion.objects.filter(
        proceeding=v.p, kind=GraphSuggestion.Kind.COMMON_ORIGIN, status=GraphSuggestion.Status.ACCEPTED,
        accepted_kind="origin_group",
    ).values_list("accepted_id", flat=True))
    together: list[tuple[str, set[int]]] = []
    by_blob = defaultdict(set)
    for item, blob in index.sc.pairs:
        by_blob[blob].add(item)
    together += [("Same file as", items) for items in by_blob.values()]
    for group in index.groups:
        if group.review_status == REVIEWED or (group.review_status == PROPOSED and group.id in accepted):
            members = {m.evidence_item_id for m in index.visible_members[group.id]}
            together.append((f"{group.local_id}: same source as", members))
    keys, notes = set(), {}
    for words, found in together:
        items = {i for i in found if i in v.sc.items}
        if len(items) < 2:
            continue
        for item in items:
            key = f"item:{item}"
            others = sorted(v.sc.items[i].label for i in items - {item})
            more = f" and {len(others) - 5} more" if len(others) > 5 else ""
            keys.add(key)
            notes[key] = "; ".join(filter(None, (notes.get(key), f"{words} {', '.join(others[:5])}{more}")))
    return Picked(keys=keys, passages=item_passages(v.sc, {int(k.removeprefix("item:")) for k in keys}), notes=notes)


# ------------------------------------------------------------------ person:


def _person(v, party_ids: set[int]) -> Picked:
    """Arguments a party advances and propositions it puts forward."""
    arguments = Argument.objects.filter(proceeding=v.p, party__party_id__in=party_ids).values_list("id", flat=True)
    props = _props(v).filter(advanced_by__party_id__in=party_ids).values_list("id", flat=True)
    return Picked(keys={f"argument:{i}" for i in arguments} | {f"proposition:{i}" for i in props})
