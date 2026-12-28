"""Say plainly, where a passage or its item is shown, that the passage still needs checking."""

from __future__ import annotations

from django.db.models import Exists, OuterRef

from caseorg_core.documents import scope
from caseorg_core.extraction.models import ExtractionRun

from . import ocr_review, review_usage
from .models import Anchor, AnchorCarry
from .services import current_ready_runs, current_run

FLAG = "passages_to_check"


def waiting(proceeding, anchor: Anchor) -> dict | None:
    """Where an undecided passage is checked, or None. The passage itself always opens as it was cited."""
    version = anchor.version
    run = current_run(version)
    if run is not None and ocr_review.stale_anchors(version, run).filter(pk=anchor.pk).exists():
        if ocr_review.affected(proceeding, version, run, anchors=[anchor]).pending:
            return {"why": "new_reading", "version": version.number}
        return None
    carry = (AnchorCarry.objects.filter(old_anchor=anchor).select_related("version__evidence_item")
             .order_by("-version__number").first())
    if carry is None or not scope.all_visible_versions(proceeding).filter(pk=carry.version_id).exists():
        return None
    run = current_run(carry.version)
    if run is not None and ocr_review.affected(proceeding, carry.version, run, anchors=[anchor]).pending:
        return {"why": "new_version", "version": carry.version.number}
    return None


def read_again(proceeding, anchors) -> set[int]:
    """Of these passages, those ``waiting`` would call "new_reading": the same answer for a whole list, with the same
    number of queries however long it is. The caller has checked that their versions may be read here."""
    wanted = {a.pk: a for a in anchors if a.run_id and a.version.kind not in ocr_review.UNCHECKED_KINDS}
    if not wanted:
        return set()
    runs = {r.version_id: r for r in current_ready_runs({a.version_id for a in wanted.values()})}
    stale = {pk: a for pk, a in wanted.items() if a.version_id in runs and runs[a.version_id].pk != a.run_id}
    if not stale:
        return set()
    used = set(review_usage.mutable_by_anchor(proceeding, set(stale)))
    used |= set(review_usage.readonly_by_anchor(proceeding, set(stale)))
    asked = {pk: stale[pk] for pk in used}
    return used - set(review_usage.decisions(proceeding, asked, {pk: runs[a.version_id] for pk, a in asked.items()}))


def item_flags(proceeding, items) -> dict[int, list[dict]]:
    """For ``documents.item_flags``: how many passages of each item wait for a person, for a whole list at once."""
    visible = scope.all_visible_versions(proceeding).filter(evidence_item__in=items)
    newer = ExtractionRun.readings().filter(
        version_id=OuterRef("version_id"), status=ExtractionRun.Status.READY, generation__gt=OuterRef("run__generation"),
    )
    # The same exclusions as the review list; areas on a page are left to it, because they rarely change.
    stale = {a.pk: a for a in Anchor.objects.filter(Exists(newer), version__in=visible)
             .exclude(version__kind__in=ocr_review.UNCHECKED_KINDS).select_related("version")}
    later = AnchorCarry.objects.filter(old_anchor_id=OuterRef("old_anchor_id"),
                                       version__number__gt=OuterRef("version__number"))
    left = {}
    for row in (AnchorCarry.objects.filter(~Exists(later), version__in=visible, old_anchor__version__in=visible)
                .exclude(old_anchor_id__in=list(stale)).select_related("old_anchor__version")):
        left[row.old_anchor_id] = (row.old_anchor, row.version_id)
    if not stale and not left:
        return {}
    anchors = {**stale, **{pk: anchor for pk, (anchor, _) in left.items()}}
    used = set(review_usage.mutable_by_anchor(proceeding, set(anchors)))
    used |= set(review_usage.readonly_by_anchor(proceeding, set(stale)))
    if not used:
        return {}
    target = {pk: left[pk][1] if pk in left else anchors[pk].version_id for pk in used}
    runs = {r.version_id: r for r in current_ready_runs(set(target.values()))}
    asked = {pk: anchors[pk] for pk in used if target[pk] in runs}
    decided = review_usage.decisions(proceeding, asked, {pk: runs[target[pk]] for pk in asked})
    counts: dict[int, int] = {}
    for pk, anchor in asked.items():
        if pk not in decided:
            item = anchor.version.evidence_item_id
            counts[item] = counts.get(item, 0) + 1
    return {item: [{"code": FLAG, "label": f"{n} passage{'' if n == 1 else 's'} to check: the text was read again"}]
            for item, n in counts.items()}
