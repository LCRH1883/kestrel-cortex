"""Deterministic suggestion rules: candidates computed from recorded facts, never from a model.

Each rule yields candidate dicts in the provider-neutral schema (the same one AI tools and imports use) and
``run`` stores them through ``suggestions.propose(..., origin="rule", rule=<name>, destination="ui")``. Every
candidate carries an idempotency key ``rule:<name>:<stable target key>``, so running the rules again returns
the existing suggestion (accepted, rejected or still open) instead of creating a new one.

Rules read only what the proceeding may see now (chronology.View, arguments SourceScope, OriginIndex):

- ``shared_passage``: two visible events whose visible accounts cite the same passage and that have no
  relation between them (in either direction, any kind or review state) -> an ``event_relation`` candidate of
  kind ``precedes`` in date order, citing the shared passage(s) as ``describes``. A pair whose order the
  recorded dates do not settle (an unknown date, or overlapping periods) is skipped: the rule never invents
  an order.
- ``origin_candidates``: an origin candidate (OriginIndex) that still needs review and that no origin group
  covers -> a ``common_origin`` candidate with the candidate's items and its recorded reason as the basis.
- ``undated_with_wording``: an event with an unknown date whose visible account gives the date in words
  (``date_text``) and cites a passage -> a ``date_assertion`` keeping that wording with unknown precision (no
  invented day), citing that passage.
"""

from __future__ import annotations

from collections import defaultdict
from itertools import combinations, islice

from caseorg_core.cases.models import Proceeding
from caseorg_core.transcripts import places

from . import receipt_review
from .common import text_place

RULES = (
    ("shared_passage", "Shared passage"),
    ("origin_candidates", "Possible common origin"),
    ("undated_with_wording", "Undated event with date wording"),
    ("invoice_receipt", "Possible invoice receipt discrepancy (latest 240 attributed accounts)"),
)
SHARED_QUESTION = "What connects these events, if anything?"
MAX_PER_RULE = 200


def _account_anchor(acc):
    if acc.anchor_id:
        return acc.anchor
    if acc.evidence_use_id:
        return acc.evidence_use.anchor
    return None


def _locator(anchor) -> str:
    label = anchor.version.evidence_item.label
    if place := text_place(anchor):
        return f"{label} {place}"
    return f"{label} p. {anchor.page_start}" if anchor.page_start else label


def _visible_events(proceeding: Proceeding):
    from caseorg_core.chronology.services import View, _events_qs

    view = View(proceeding)
    return view, list(_events_qs().filter(links__proceeding=proceeding).order_by("id"))


def shared_passage(proceeding: Proceeding) -> list[dict]:
    from caseorg_core.chronology.models import EventRelation
    from django.db.models import Q

    from .incidents import period_end

    view, events = _visible_events(proceeding)
    by_id = {e.id: e for e in events}
    cited: dict[int, set[int]] = defaultdict(set)  # anchor id -> event ids
    anchors = {}
    for event in events:
        for acc in event.accounts.all():
            if not view.account_visible(acc):
                continue
            anchor = _account_anchor(acc)
            if anchor is not None:
                cited[anchor.id].add(event.id)
                anchors[anchor.id] = anchor
    pairs: dict[tuple[int, int], set[int]] = defaultdict(set)
    for anchor_id, ids in cited.items():
        for a, b in combinations(sorted(ids), 2):
            pairs[(a, b)].add(anchor_id)
    if not pairs:
        return []
    places.prime(anchors.values())
    ids = {i for pair in pairs for i in pair}
    related = set()
    for f, t in EventRelation.objects.filter(
        Q(proceeding__isnull=True) | Q(proceeding=proceeding), from_event_id__in=ids, to_event_id__in=ids,
    ).values_list("from_event_id", "to_event_id"):
        related.add((min(f, t), max(f, t)))
    out = []
    for (a, b), anchor_ids in sorted(pairs.items()):
        if (a, b) in related:
            continue
        ea, eb = by_id[a], by_id[b]
        end_a, end_b = period_end(ea), period_end(eb)
        if end_a is not None and eb.date_start is not None and end_a < eb.date_start:
            first, second = ea, eb
        elif end_b is not None and ea.date_start is not None and end_b < ea.date_start:
            first, second = eb, ea
        else:
            continue  # order not settled by the recorded dates
        refs = sorted(anchor_ids)
        where = ", ".join(_locator(anchors[i]) for i in refs)
        out.append({
            "kind": "event_relation",
            "payload": {"from_event": f"event:{first.id}", "to_event": f"event:{second.id}",
                        "relation_type": "precedes"},
            "rationale": (f"Both events are described by the same passage ({where}). The recorded dates put "
                          f"one before the other; this records order in time only."),
            "unresolved_questions": [SHARED_QUESTION],
            "citations": [{"ref": f"anchor:{i}", "role": "describes"} for i in refs],
            "idempotency_key": f"rule:shared_passage:event:{a}-event:{b}",
        })
    return out


def origin_candidates(proceeding: Proceeding) -> list[dict]:
    from . import origins

    origins.forget(proceeding)
    out = []
    for c in origins.OriginIndex.for_request(proceeding).candidates():
        if c["counted_once"] or c["group"]:
            continue
        out.append({
            "kind": "common_origin",
            "payload": {"items": [f"item:{i['label']}" for i in c["items"]], "basis": c["message"]},
            "rationale": c["message"],
            "unresolved_questions": ["Do these items share one origin, or are they independent?"],
            "citations": [],
            "idempotency_key": f"{origins.RULE_PREFIX}{c['key']}",
        })
    return out


def undated_with_wording(proceeding: Proceeding) -> list[dict]:
    from caseorg_core.chronology.models import Precision

    view, events = _visible_events(proceeding)
    out = []
    for event in events:
        if event.precision != Precision.UNKNOWN:
            continue
        for acc in event.accounts.all():
            wording = (acc.date_text or "").strip()
            if not wording or not view.account_visible(acc):
                continue
            anchor = _account_anchor(acc)
            if anchor is None:
                continue  # a date assertion needs the passage that words the date
            source = f" ({acc.source_text})" if acc.source_text else ""
            out.append({
                "kind": "date_assertion",
                "payload": {"event": f"event:{event.id}", "date": {"precision": "unknown", "date_text": wording},
                            "date_text": wording},
                "rationale": (f"The event has no recorded date, but an account{source} words it as "
                              f"“{wording}”. Kept as worded; no day is assumed."),
                "unresolved_questions": ["Can the date be fixed more precisely from another source?"],
                "citations": [{"ref": f"anchor:{anchor.id}", "role": "describes"}],
                "idempotency_key": f"rule:undated_with_wording:account:{acc.id}",
            })
    return out


GENERATORS = {
    "shared_passage": shared_passage,
    "origin_candidates": origin_candidates,
    "undated_with_wording": undated_with_wording,
}


def _candidates(name, proceeding, user):
    if name == "invoice_receipt":
        return list(islice(receipt_review.candidates(proceeding, user), MAX_PER_RULE)) if user else []
    return GENERATORS[name](proceeding)[:MAX_PER_RULE]


def candidates(proceeding: Proceeding, user=None) -> dict[str, list[dict]]:
    """Every rule's candidates (bounded per rule), without storing anything."""
    return {name: _candidates(name, proceeding, user) for name, _ in RULES}


def run(proceeding: Proceeding, user) -> dict:
    """Store every rule's candidates as suggestions (origin ``rule``). Returns ``RuleRunResult``."""
    from .suggestions import propose

    out = []
    for name, label in RULES:
        created = existing = 0
        for candidate in _candidates(name, proceeding, user):
            _, new = propose(proceeding, user, candidate, origin="rule", rule=name, destination="ui")
            if new:
                created += 1
            else:
                existing += 1
        out.append({"name": name, "label": label, "created": created, "existing": existing})
    return {"rules": out}
