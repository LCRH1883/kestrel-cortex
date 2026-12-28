"""Check passages in the background when a document's text was read again.

A finished new reading queues ``run``. It goes through the passages made on earlier readings of that version, one
batch per task, and follows only those whose exact words stand in one certain place (``anchor_match``), case by case,
each with its own line in the activity log (``ocr_review.follow``). Every other passage stays where it is and waits in
**Review citations**. The passages of a replaced file go on in the same way through ``carry``.

Running it again changes nothing: a passage already followed or decided for the reading is skipped, and a run for a
reading that is no longer the current one stops at once.
"""

from __future__ import annotations

import logging

from django.db import transaction
from django.http import Http404
from django_q.tasks import async_task

from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.models import ExtractionRun

from . import ocr_review, review_usage
from .anchor_match import Reading, compare
from .models import Anchor
from .services import AnchorError, current_run

log = logging.getLogger(__name__)

TASK = "caseorg_core.citations.recheck.run"  # queued by name: keep an alias if this ever moves
BATCH = 100
READINGS, REPLACED = "readings", "replaced"


def enqueue(version_id: int, run_id: int, after: int = 0, stage: str = READINGS) -> None:
    transaction.on_commit(lambda: async_task(TASK, version_id, run_id, after, stage,
                                             task_name=f"recheck-{run_id}-{stage[:4]}-{after}"), robust=True)


def reading_saved(sender, instance: ExtractionRun, raw: bool = False, **_) -> None:
    """``post_save`` of a reading made on this computer. Readings received by sync are stored without signals: the
    computer that made them follows the passages, and sends the result."""
    if raw or instance.status != ExtractionRun.Status.READY:
        return
    version = instance.version
    if version.kind in ocr_review.UNCHECKED_KINDS:
        return
    if Anchor.objects.filter(version__evidence_item_id=version.evidence_item_id).exclude(run=instance).exists():
        enqueue(version.pk, instance.pk)


def run(version_id: int, run_id: int, after: int = 0, stage: str = READINGS) -> dict:
    """One batch. Returns what it did, for the task log."""
    version = DocumentVersion.objects.select_related("evidence_item", "blob").filter(pk=version_id).first()
    reading = current_run(version) if version else None
    if reading is None or reading.pk != run_id:
        return {"skipped": "not the current reading"}
    if stage == REPLACED:
        from . import carry

        counts, last = carry.forward_batch(version, after=after)
        if last is not None:
            enqueue(version_id, run_id, last, REPLACED)
        return counts
    counts, last = _follow_batch(version, reading, after)
    if last is not None:
        enqueue(version_id, run_id, last)
    elif version.parent_id:
        enqueue(version_id, run_id, 0, REPLACED)
    return counts


def _follow_batch(version: DocumentVersion, reading: ExtractionRun, after: int) -> tuple[dict, int | None]:
    counts = {"followed": 0, "to_check": 0}
    rows = list(ocr_review.stale_anchors(version, reading).filter(pk__gt=after)[:BATCH + 1])
    more, rows = len(rows) > BATCH, rows[:BATCH]
    matches, old = {}, {}
    new = None

    def old_reading(anchor):
        if anchor.run_id not in old:
            if len(old) >= 3:
                old.clear()
            old[anchor.run_id] = Reading(anchor.run)
        return old[anchor.run_id]

    for proceeding in review_usage.cases_seeing(version) if rows else []:
        for anchor in ocr_review.affected(proceeding, version, reading, anchors=rows).pending:
            try:
                if anchor.kind != Anchor.Kind.TEXT:
                    counts["to_check"] += 1
                    continue
                if anchor.pk not in matches:
                    new = new or Reading(reading)
                    matches[anchor.pk] = compare(anchor, new, lambda a=anchor: old_reading(a))
                match = matches[anchor.pk]
                if not match.follows:
                    counts["to_check"] += 1
                    continue
                ocr_review.follow(proceeding, version, anchor, match.segments, run_id=reading.pk)
                counts["followed"] += 1
            except (AnchorError, Http404):  # decided meanwhile, or another record is already there: a person's turn
                counts["to_check"] += 1
            except Exception:  # noqa: BLE001 - one passage must not stop the others; it stays listed
                log.exception("recheck: passage %s of %s failed", anchor.pk, version)
                counts["to_check"] += 1
    return counts, rows[-1].pk if more else None
