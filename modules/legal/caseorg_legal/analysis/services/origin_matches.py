"""Suggested common origins from shared text: what may be shown now, the passages side by side, and the answer.

A suggestion counts nothing. "Same source" puts the items in a reviewed ``SourceOriginGroup`` (the only thing the
source counts, the map and the path finder read); "separate sources" records an independent group, so the pair is not
suggested again on any copy of the case. Deleting that group brings the suggestion back.
"""

from __future__ import annotations

import re
from collections import defaultdict

from django.db import transaction

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope
from caseorg_core.extraction.models import SourceBlock

from ..models import OriginMatch, SourceOriginGroup, SourceOriginMember
from . import origins
from .common import AnalysisError, bump, next_local_id

MAX_ROWS = 1000
MAX_SIDE = 3000  # characters of one passage shown on each side
STATUS = SourceOriginGroup.ReviewStatus
_MARKS = re.compile(r"(?m)^[ \t]*(?:[>|][ \t]?)+")


# ------------------------------------------------------------------ what may be shown


def visible(proceeding, sc) -> list[OriginMatch]:
    """Matches whose two versions are both visible here now and still each item's newest visible version."""
    rows = [
        m for m in OriginMatch.objects.filter(proceeding=proceeding).select_related(
            "version__evidence_item", "other__evidence_item",
        ).order_by("id")
        if sc.version_visible(m.version) and sc.version_visible(m.other) and m.version.blob_id != m.other.blob_id
    ]
    if not rows:
        return []
    items = {v.evidence_item_id for m in rows for v in (m.version, m.other)}
    newest = dict(scope.all_visible_versions(proceeding).filter(evidence_item_id__in=items)
                  .order_by("evidence_item_id", "number").values_list("evidence_item_id", "pk"))
    out, seen = [], set()
    for m in sorted(rows, key=lambda m: (bool(m.version.evidence_item.area) + bool(m.other.evidence_item.area), m.id)):
        if any(newest[v.evidence_item_id] != v.pk for v in (m.version, m.other)):
            continue
        blobs = frozenset((m.version.blob_id, m.other.blob_id))
        if blobs not in seen:  # identical copies raise one question, not several
            seen.add(blobs)
            out.append(m)
    return out[:MAX_ROWS]


def add_to(raw: list[tuple], proceeding, sc) -> list[tuple]:
    """``OriginIndex`` rows with the text matches: a recorded reply or forward keeps its key and gains its passages."""
    out = {row[1]: row for row in raw}
    for m in visible(proceeding, sc):
        a, b = m.version.evidence_item_id, m.other.evidence_item_id
        pair = f"{min(a, b)}-{max(a, b)}"
        linked = out.get(f"quote:{pair}")
        if m.kind == OriginMatch.Kind.QUOTED or linked:
            out[f"quote:{pair}"] = ("quoted_message", f"quote:{pair}", [a, b],
                                    {**(linked[3] if linked else {}), "match": m})
        else:
            out[f"similar:{pair}"] = ("similar_text", f"similar:{pair}", [a, b], {"match": m})
    return list(out.values())


def message(match: OriginMatch, refs) -> str:
    first, second = refs[0].label, refs[1].label
    if match.kind == OriginMatch.Kind.QUOTED:
        return (f"{first} appears to quote {second}: {match.share:.0%} of the quoted text is in that email. "
                "Review whether they are one source before counting them as independent.")
    return (f"{first} and {second} share most of their text ({match.share:.0%} of {first}, "
            f"{match.other_share:.0%} of {second}). Review whether one is a copy of the other before counting them "
            "as independent.")


def passage_links(proceeding, anchors):
    """(group, anchor id, hub anchor id) joining the given visible passages of each reviewed group's items.

    One link per passage, to a passage of another item, so a large group stays small on the map."""
    by_item: dict[int, list[int]] = defaultdict(list)
    for a in sorted(anchors, key=lambda a: a.id):
        by_item[a.version.evidence_item_id].append(a.id)
    if len(by_item) < 2:
        return
    groups = SourceOriginGroup.objects.filter(
        proceeding=proceeding, review_status=STATUS.REVIEWED, members__evidence_item__in=list(by_item),
    ).distinct().order_by("id").prefetch_related("members")
    for group in groups:
        items = sorted(m.evidence_item_id for m in group.members.all() if m.evidence_item_id in by_item)
        if len(items) < 2:
            continue
        first, second = by_item[items[0]], by_item[items[1]]
        for aid in (aid for item in items[1:] for aid in by_item[item]):
            yield group, aid, first[0]
        for aid in first[1:]:
            yield group, aid, second[0]


# ------------------------------------------------------------------ side by side


def _slice(blocks: dict[int, str], spans) -> tuple[str, bool]:
    """The recorded words with line breaks and ``>`` marks taken out, so only different wording shows."""
    text = "\n".join(_MARKS.sub("", blocks.get(b, "")[s:e]) for b, s, e in spans)
    text = " ".join(text.split())
    return text[:MAX_SIDE], len(text) > MAX_SIDE


def _href(code: str, version, page) -> str:
    from urllib.parse import quote

    href = f"/c/{code}/read/{quote(version.evidence_item.label, safe='')}?v={version.number}"
    return f"{href}&page={page}" if page else href


def compare(proceeding, key: str) -> dict:
    index = origins.OriginIndex.for_request(proceeding)
    candidate = next((c for c in index.candidates() if c["key"] == key), None)
    match = index.matches.get(key)
    if candidate is None or match is None:
        raise AnalysisError("No such record in this proceeding.", 404, "not_found")
    from ..api_comparisons import diff_passages

    wanted = {span[0] for p in match.passages for side in ("a", "b") for span in p[side]}
    rows = SourceBlock.objects.filter(pk__in=wanted, run_id__in=[match.run_id, match.other_run_id])
    blocks, pages = {}, {}
    for pk, text, page, hint in rows.values_list("pk", "text", "page", "page_hint"):
        blocks[pk], pages[pk] = text, page or hint
    passages = []
    for p in match.passages:
        (left, cut_a), (right, cut_b) = _slice(blocks, p["a"]), _slice(blocks, p["b"])
        if not left or not right:
            continue
        at = [pages.get(p[side][0][0]) for side in ("a", "b")]
        passages.append({
            "segments": diff_passages(left, right), "same": left == right, "shortened": cut_a or cut_b,
            "pages": at, "hrefs": [_href(proceeding.code, match.version, at[0]),
                                   _href(proceeding.code, match.other, at[1])],
        })
    return {
        "key": key, "kind": match.kind, "items": candidate["items"], "share": match.share,
        "other_share": match.other_share, "own_words": match.own_words, "passages": passages,
    }


# ------------------------------------------------------------------ the answer


def _members(groups) -> dict[int, set[int]]:
    out: dict[int, set[int]] = {g.id: set() for g in groups}
    for gid, item in SourceOriginMember.objects.filter(group__in=groups).values_list("group_id", "evidence_item_id"):
        out[gid].add(item)
    return out


@transaction.atomic
def decide(proceeding, user, key: str, same: bool, *, confirmed: bool = False) -> int:
    """Record the answer to one suggestion; returns the group's id."""
    Proceeding.objects.select_for_update(no_key=True).get(pk=proceeding.pk)
    origins.forget(proceeding)
    index = origins.OriginIndex.for_request(proceeding)
    candidate = next((c for c in index.candidates() if c["key"] == key), None)
    if candidate is None or candidate["counted_once"] or candidate["group_status"] in (
            STATUS.REVIEWED, STATUS.INDEPENDENT):
        raise AnalysisError("This suggestion changed or was already answered. The latest list is shown.",
                            409, "reference_changed")
    ids = {i["id"] for i in candidate["items"]}
    groups = list(SourceOriginGroup.objects.select_for_update().filter(proceeding=proceeding).order_by("id"))
    members = _members(groups)
    proposed = next((g for g in groups if g.review_status == STATUS.PROPOSED and members[g.id] == ids), None)
    if not same:
        return _save(proceeding, user, proposed, STATUS.INDEPENDENT, candidate, ids).id

    # Identical copies are the same source already; keep them together whichever copy a use cites.
    blobs = {blob for item, blob in index.sc.pairs if item in ids}
    ids |= {item for item, blob in index.sc.pairs if blob in blobs}
    joined = [g for g in groups if g.review_status == STATUS.REVIEWED and members[g.id] & ids]
    everyone = ids.union(*(members[g.id] for g in joined))
    against = [g for g in groups if g.review_status == STATUS.INDEPENDENT and len(members[g.id] & everyone) >= 2]
    fixed = [g for g in against if not members[g.id] <= everyone]
    if fixed:
        raise AnalysisError(f"{fixed[0].local_id} records some of these items as independent of each other. "
                            "Change that group first.", 409, "recorded_independent")
    if (len(joined) > 1 or against) and not confirmed:
        why = []
        if len(joined) > 1:
            why.append(f"This joins {' and '.join(g.local_id for g in joined)} into one source.")
        if against:
            why.append(f"It also replaces {', '.join(g.local_id for g in against)}, where you recorded items as "
                       "separate sources.")
        raise AnalysisError(" ".join(why), 409, "confirm_join")
    target = joined[0] if joined else None
    for g in joined[1:]:
        target.basis = "\n".join(filter(None, [target.basis, f"Joined {g.local_id} ({g.label}). {g.basis}".strip()]))
        g.delete()
    for g in against:
        g.delete()
    if target is None:
        return _save(proceeding, user, proposed, STATUS.REVIEWED, candidate, ids).id
    if proposed is not None:
        proposed.delete()
    return _save(proceeding, user, target, STATUS.REVIEWED, candidate, everyone).id


def _save(proceeding, user, group, status, candidate, ids) -> SourceOriginGroup:
    labels = ", ".join(i["label"] for i in candidate["items"])
    if group is None:
        existing = SourceOriginGroup.objects.filter(proceeding=proceeding).values_list("local_id", flat=True)
        words = "Same source" if status == STATUS.REVIEWED else "Separate sources"
        group = SourceOriginGroup.objects.create(
            proceeding=proceeding, local_id=next_local_id(list(existing), "SO", proceeding=proceeding),
            label=f"{words}: {labels}"[:300], basis=candidate["message"], review_status=status, created_by=user,
        )
    else:
        group.review_status = status
        group.basis = "\n".join(filter(None, [group.basis, candidate["message"]]))
        bump(group)
        group.save()
    have = set(group.members.values_list("evidence_item_id", flat=True))
    for item in sorted(ids - have):
        SourceOriginMember.objects.create(group=group, evidence_item_id=item)
    origins.forget(proceeding)
    return group
