"""Carry passages forward when an item's file is replaced.

A replaced file is a new ``DocumentVersion`` whose ``parent`` is the version it replaces. When the new version's text
is ready, every passage on an earlier version that something still uses (a note, a tag, an evidence link…) is looked up in the new
text:

- **found once** (and it stood once in the earlier text): a new Anchor pins the same words in the new version, and the
  records that used the old passage are moved onto it, in each case that may use the new file. The old Anchor itself
  never changes, so the earlier version still opens and shows what was cited.
- **anything else** (the words changed, stand in several places, or it is a picture area): nothing moves; the passage
  stays on the earlier version and is listed for a person to check (``citations.ocr_review``).

Each outcome is one ``AnchorCarry`` row; running again for the same version does nothing new. ``anchor_match`` decides
what counts as the same words; nothing is ever matched approximately. Passages are taken in batches, and a long list
goes on in the background (``citations.recheck``).

Other apps register the records they keep on passages (from AppConfig.ready())::

    from caseorg_core.citations import carry
    carry.register("my_kind", in_use=fn(anchor_ids) -> set[int], move=fn(old, new, version) -> int)
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass

from django.db import transaction

from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion, EvidenceFlag

from .anchor_match import Reading, compare, occurrences  # noqa: F401 - occurrences is part of this module's API
from .models import Anchor, AnchorCarry, AnchorTag, SourceComment
from .services import AnchorError, create_text_anchor, current_run

log = logging.getLogger(__name__)
BATCH = 200


@dataclass(frozen=True)
class Mover:
    in_use: Callable[[set[int]], set[int]]
    move: Callable[[Anchor, Anchor, DocumentVersion], int]


_REGISTRY: dict[str, Mover] = {}


def register(name: str, *, in_use, move) -> None:
    """Register (or replace) the records called ``name`` that point at passages."""
    _REGISTRY[name] = Mover(in_use=in_use, move=move)


def unregister(name: str) -> None:
    _REGISTRY.pop(name, None)


# ------------------------------------------------------------------ carrying


def _used(anchor_ids: set[int]) -> set[int]:
    used: set[int] = set()
    for name, mover in list(_REGISTRY.items()):
        try:
            used |= set(mover.in_use(set(anchor_ids)))
        except Exception:  # noqa: BLE001 - one app's records must not stop the others moving
            log.exception("carry: %s could not say which passages it uses", name)
    return used


def _used_only_by_review(version: DocumentVersion, anchor_ids: set[int]) -> set[int]:
    """Passages used by records no mover takes along (timeline accounts…): they stay, and a person is asked."""
    from . import review_usage

    used: set[int] = set()
    for proceeding in review_usage.cases_seeing(version):
        used |= set(review_usage.mutable_by_anchor(proceeding, anchor_ids))
    return used


def forward(version: DocumentVersion, user=None) -> dict:
    """Carry the parent version's passages onto ``version``. Returns {"moved": n, "flagged": n} for the first batch;
    the rest are queued. Does nothing until ``version`` has finished text, or when it has no parent."""
    counts, last = forward_batch(version, user)
    if last is not None:
        from . import recheck

        recheck.enqueue(version.pk, current_run(version).pk, last, recheck.REPLACED)
    return counts


def forward_batch(version: DocumentVersion, user=None, *, after: int = 0) -> tuple[dict, int | None]:
    """One batch of ``forward``: its counts, and the last passage looked at when there are more."""
    counts = {"moved": 0, "flagged": 0}
    run = current_run(version) if version.parent_id else None
    if run is None:
        return counts, None
    # Passages still in use on any earlier version: one left behind by an earlier replacement gets another try.
    rows = list(
        Anchor.objects.filter(version__evidence_item_id=version.evidence_item_id, version__number__lt=version.number,
                              id__gt=after)
        .exclude(carries__version=version).select_related("version", "run", "created_by").order_by("id")[:BATCH + 1]
    )
    more, rows = len(rows) > BATCH, rows[:BATCH]
    ids = {a.id for a in rows}
    movable = _used(ids) if ids else set()
    wanted = movable | (_used_only_by_review(version, ids) if ids else set())
    new = Reading(run) if wanted else None
    old_readings: dict[int, Reading] = {}
    for anchor in rows:
        if anchor.id not in wanted:
            continue
        try:
            with transaction.atomic():
                if AnchorCarry.objects.select_for_update().filter(old_anchor=anchor, version=version).exists():
                    continue
                done = _carry_one(anchor, version, new, old_readings, user or anchor.created_by, anchor.id in movable)
        except Exception:  # noqa: BLE001 - leave this passage where it is; the next run tries again
            log.exception("carry: anchor %s onto %s failed", anchor.id, version)
            continue
        counts["moved" if done.status == AnchorCarry.Status.MOVED else "flagged"] += 1
    if any(counts.values()):
        from caseorg_core import audit
        from caseorg_core.audit import actions

        audit.record(user, actions.EVIDENCE_PASSAGES_CARRIED, target=version.evidence_item,
                     detail={"version": version.number, **counts}, actor_label="" if user else "System")
    return counts, rows[-1].id if more else None


def _reading_of(anchor: Anchor, cache: dict[int, Reading]) -> Reading:
    if anchor.run_id not in cache:
        if len(cache) >= 3:
            cache.clear()  # a long document's text is large: keep only a few readings at a time
        cache[anchor.run_id] = Reading(anchor.run)
    return cache[anchor.run_id]


def _carry_one(anchor: Anchor, version: DocumentVersion, new: Reading, old_readings: dict, user,
               movable: bool) -> AnchorCarry:
    status = AnchorCarry.Status

    def left(why):
        return AnchorCarry.objects.create(old_anchor=anchor, version=version, status=why)

    if anchor.kind != Anchor.Kind.TEXT:
        return left(status.REGION)
    match = compare(anchor, new, lambda: _reading_of(anchor, old_readings))
    if not match.follows:
        return left(status.SEVERAL if match.candidates else status.NOT_FOUND)
    if not movable:
        return left(status.FOUND)
    counts = {}
    with transaction.atomic():
        try:
            pinned = create_text_anchor(version=version, segments=match.segments, user=user, run=new.run)
        except AnchorError:
            return left(status.NOT_FOUND)
        for name, mover in list(_REGISTRY.items()):
            n = mover.move(anchor, pinned, version)
            if n:
                counts[name] = n
        if not counts:  # no case that uses the passage may use the new file: leave no empty copy behind
            transaction.set_rollback(True)
    if not counts:
        return left(status.FOUND)
    return AnchorCarry.objects.create(
        old_anchor=anchor, version=version, new_anchor=pinned, status=status.MOVED, moved=counts,
    )


def summaries(proceeding, versions) -> dict[int, dict]:
    """Count and quote only carries whose source and replacement are both visible here."""
    targets = [v.pk for v in versions if v.parent_id]
    if not targets or proceeding is None:
        return {}
    visible = scope.all_visible_versions(proceeding)
    carries = AnchorCarry.objects.filter(
        version_id__in=targets, version__in=visible, old_anchor__version__in=visible,
    ).select_related("old_anchor__version").order_by("id")
    from . import review_usage

    settled = review_usage.settled_on(proceeding, {row.old_anchor_id for row in carries})
    grouped = defaultdict(list)
    for row in carries:
        if row.status == AnchorCarry.Status.MOVED or (row.old_anchor_id, row.version_id) not in settled:
            grouped[row.version_id].append(row)
    from caseorg_core.transcripts import places

    places.prime([row.old_anchor for rows in grouped.values() for row in rows])
    return {pk: _summary(rows) for pk, rows in grouped.items()}


def summary(proceeding, version: DocumentVersion) -> dict | None:
    return summaries(proceeding, [version]).get(version.pk)


def _left_words(anchor: Anchor) -> dict:
    from .services import transcript_words

    return {key: text[:160] for key, text in transcript_words(anchor).items()}


def _summary(rows) -> dict:
    return {
        "moved": sum(1 for r in rows if r.status == AnchorCarry.Status.MOVED),
        "left": [
            {
                "anchor_id": r.old_anchor_id,
                "version": r.old_anchor.version.number,
                "page": r.old_anchor.page_start,
                "status": r.status,
                "quote": (r.old_anchor.quote or r.old_anchor.description)[:160],
                **_left_words(r.old_anchor),
            }
            for r in rows
            if r.status != AnchorCarry.Status.MOVED
        ],
    }


# ------------------------------------------------------------------ this app's own records


def cases_with(version: DocumentVersion):
    """Ids of the cases that may use ``version``. A record is only moved where its case can still open it."""
    from . import review_usage

    return [p.pk for p in review_usage.cases_seeing(version)]


def _comments_in_use(ids: set[int]) -> set[int]:
    return set(SourceComment.objects.filter(anchor_id__in=ids).values_list("anchor_id", flat=True))


def _move_comments(old: Anchor, new: Anchor, version) -> int:
    return SourceComment.objects.filter(anchor=old, proceeding__in=cases_with(version)).update(anchor=new)


def _tags_in_use(ids: set[int]) -> set[int]:
    return set(AnchorTag.objects.filter(anchor_id__in=ids).values_list("anchor_id", flat=True))


def _move_tags(old: Anchor, new: Anchor, version) -> int:
    return AnchorTag.objects.filter(anchor=old, proceeding__in=cases_with(version)).update(anchor=new)


def _flags_in_use(ids: set[int]) -> set[int]:
    return set(EvidenceFlag.objects.filter(anchor_id__in=ids, importance__isnull=False)
               .values_list("anchor_id", flat=True))


def _move_flags(old: Anchor, new: Anchor, version) -> int:
    return EvidenceFlag.objects.filter(
        anchor=old, importance__isnull=False, proceeding__in=cases_with(version)).update(anchor=new)


register("comments", in_use=_comments_in_use, move=_move_comments)
register("tags", in_use=_tags_in_use, move=_move_tags)
register("passage_flags", in_use=_flags_in_use, move=_move_flags)
