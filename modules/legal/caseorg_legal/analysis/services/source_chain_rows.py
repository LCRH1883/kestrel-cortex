"""Two source chains side by side: which events belong on one row, and what the records say about them.

Events are paired only by a record: the same event, an "alternative explanation" relation between the two, or a
passage both rest on. Never by similar words. An event without a partner stands alone ("Only here").
"""

from __future__ import annotations

from collections import defaultdict

from caseorg_core.chronology import date_compare
from caseorg_core.chronology.account_marks import source_marks
from caseorg_core.chronology.models import EventRelation

from .comparisons import accounts_in, permitted_sources
from .relations import _relations_qs

SAME_EVENT, ALTERNATIVE, SHARED = "same_event", "alternative", "shared_passage"


def _members(incident):
    return incident.memberships.filter(event__links__proceeding=incident.proceeding).select_related("event")


def _sources(event_ids, view, actor) -> dict[int, list[dict]]:
    """The passages of the accounts this reader may open, by event."""
    accounts = [a for a in accounts_in(view.proceeding).filter(event_id__in=event_ids) if view.account_visible(a)]
    allowed = permitted_sources(accounts, view, actor)
    out = defaultdict(list)
    for account in accounts:
        anchor = account.evidence_use.anchor if account.evidence_use else account.anchor
        if anchor is not None and account.pk in allowed:
            out[account.event_id].append({
                "anchor_id": anchor.pk, "item_id": anchor.version.evidence_item_id, "version": anchor.version.number,
                "page_start": anchor.page_start, "page_end": anchor.page_end,
            })
    return out


def _alternatives(left, right, view, actor) -> set[tuple[int, int]]:
    """Pairs a person recorded as alternative explanations, whichever way round, when every source may be opened."""
    relations = [
        r for r in _relations_qs().filter(
            kind=EventRelation.Kind.ALTERNATIVE_EXPLANATION, from_event_id__in={*left, *right},
            to_event_id__in={*left, *right},
        ).exclude(review_status=EventRelation.ReviewStatus.REJECTED)
        if view.relation_visible(r, r.to_event)
    ]
    sources = [s for r in relations for s in r.sources.all()]
    allowed = permitted_sources(sources, view, actor)
    pairs = set()
    for relation in relations:
        if all(s.pk in allowed for s in relation.sources.all()):
            for a, b in ((relation.from_event_id, relation.to_event_id), (relation.to_event_id, relation.from_event_id)):
                if a in left and b in right and a != b:
                    pairs.add((a, b))
    return pairs


def _by_passage(left, right, events, sources) -> set[tuple[int, int]]:
    """Each event once, with the event of the other side that shares a passage and whose date comes closest."""
    found = []
    for a in left:
        mine = {s["anchor_id"] for s in sources.get(a, ())}
        for b in right:
            if mine & {s["anchor_id"] for s in sources.get(b, ())}:
                mark = date_compare.compare(events[a], events[b])
                found.append((date_compare.CLOSENESS[mark["mark"]], mark["days_apart"] or 0, a, b))
    pairs, used_left, used_right = set(), set(), set()
    for *_, a, b in sorted(found):
        if a not in used_left and b not in used_right:
            pairs.add((a, b))
            used_left.add(a)
            used_right.add(b)
    return pairs


def rows(incident, against, view, actor) -> list[dict]:
    """The incident beside another one, or with no other its main events beside its competing ones."""
    members = list(_members(incident))
    if against is None:
        first = [m for m in members if m.role != "competing"]
        second = [m for m in members if m.role == "competing"]
    else:
        first, second = members, list(_members(against))
    left, right = {m.event_id for m in first}, {m.event_id for m in second}
    events = {m.event_id: m.event for m in (*first, *second)}
    sources = _sources(events, view, actor)

    pairs = {(e, e): SAME_EVENT for e in left & right}
    for pair in _alternatives(left, right, view, actor):
        pairs.setdefault(pair, ALTERNATIVE)
    paired_left, paired_right = {a for a, _ in pairs}, {b for _, b in pairs}
    for pair in _by_passage(left - paired_left, right - paired_right, events, sources):
        pairs[pair] = SHARED

    out = []
    for (a, b), because in pairs.items():
        date = date_compare.compare(events[a], events[b])
        out.append({"left": a, "right": b, "because": because, "date": date["mark"], "days_apart": date["days_apart"],
                    "hint": date["hint"], **source_marks(sources.get(a, []), sources.get(b, [])), "only": None})
    alone = {"because": None, "date": None, "days_apart": None, "hint": None, "file": None, "page": None}
    out += [{"left": a, "right": None, **alone, "only": "left"} for a in left - {a for a, _ in pairs}]
    out += [{"left": None, "right": b, **alone, "only": "right"} for b in right - {b for _, b in pairs}]

    def order(row):
        event = events[row["left"] or row["right"]]
        return (event.date_start is None, event.date_start or 0, event.pk, row["right"] or 0)

    return sorted(out, key=order)
