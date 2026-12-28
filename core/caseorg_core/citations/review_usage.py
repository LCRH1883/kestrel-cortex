"""Which records of a case use a passage, and what was already decided about it.

Two kinds of use are registered (from AppConfig.ready(), through ``ocr_review``):

- mutable: working records whose ``anchor`` may be moved to a new reading;
- read-only: records that keep the passage they were made with, such as a frozen binder edition. They are counted so a
  person sees them, and are never moved.

Records of filed pleadings and produced sets are in neither: nothing here can touch them.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable

from django.db.models import Count, QuerySet

from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion, EvidenceFlag
from caseorg_core.extraction.models import ExtractionRun

from .models import Anchor, AnchorTag, SourceComment
from .services import AnchorError

log = logging.getLogger(__name__)

DECIDED = (actions.CITATION_OCR_REVIEWED, actions.CITATION_FOLLOWED)

_READONLY: dict[str, Callable] = {}
_MUTABLE: dict[str, Callable[..., QuerySet]] = {}


def register_readonly_usage(name: str, fn: Callable) -> None:
    """Register a counter taking the proceeding and a set of anchor IDs."""
    _READONLY[name] = fn


def unregister_readonly_usage(name: str) -> None:
    _READONLY.pop(name, None)


def register_mutable_usage(name: str, queryset: Callable[..., QuerySet]) -> None:
    """Register a proceeding-scoped queryset of mutable records with an anchor FK."""
    _MUTABLE[name] = queryset


register_mutable_usage("comments", lambda proceeding: SourceComment.objects.filter(proceeding=proceeding))
register_mutable_usage("tags", lambda proceeding: AnchorTag.objects.filter(proceeding=proceeding))
register_mutable_usage(
    "passage_flags", lambda proceeding: EvidenceFlag.objects.filter(proceeding=proceeding, importance__isnull=False))


def cases_seeing(version: DocumentVersion) -> list[Proceeding]:
    """Cases that may use this version now."""
    cases = Proceeding.objects.filter(grants__acquisition__evidence_item_id=version.evidence_item_id).distinct()
    return [p for p in cases.order_by("pk") if scope.all_visible_versions(p).filter(pk=version.pk).exists()]


def _record(by_anchor, name: str, anchor_ids: set[int], counts: dict[int, int]) -> None:
    for anchor_id, count in counts.items():
        if anchor_id in anchor_ids and count > 0:
            by_anchor[anchor_id][name] = count


def mutable_by_anchor(proceeding, anchor_ids: set[int]) -> dict[int, dict[str, int]]:
    by_anchor: dict[int, dict[str, int]] = defaultdict(dict)
    for name, queryset in list(_MUTABLE.items()) if anchor_ids else []:
        try:
            rows = queryset(proceeding).filter(anchor_id__in=anchor_ids)
            counts = rows.order_by().values("anchor_id").annotate(n=Count("id"))
            _record(by_anchor, name, anchor_ids, {row["anchor_id"]: row["n"] for row in counts})
        except Exception:  # noqa: BLE001 - one app's counter must not break citation review
            log.exception("citation review: mutable usage check failed for %s", name)
    return by_anchor


def readonly_by_anchor(proceeding, anchor_ids: set[int]) -> dict[int, dict[str, int]]:
    by_anchor: dict[int, dict[str, int]] = defaultdict(dict)
    for name, fn in list(_READONLY.items()) if anchor_ids else []:
        try:
            _record(by_anchor, name, anchor_ids, fn(proceeding, set(anchor_ids)))
        except Exception:  # noqa: BLE001 - one app's readonly hook must not break citation review
            log.exception("citation review: readonly usage check failed for %s", name)
    return by_anchor


def move_mutable(proceeding, old: Anchor, new: Anchor) -> dict[str, int]:
    """Point this case's working records at ``new``. Records that name a copy of the file get the new file's copy."""
    counts: dict[str, int] = {}
    copy = None
    if old.version_id != new.version_id:
        copy = (scope.visible_acquisitions(proceeding)
                .filter(evidence_item_id=new.version.evidence_item_id, blob_id=new.version.blob_id)
                .order_by("created_at", "id").first())
        if copy is None:
            raise AnchorError("This case has no permitted copy of the new file.", 409)
    for name, queryset in list(_MUTABLE.items()):
        records = queryset(proceeding).filter(anchor=old)
        ids = list(records.values_list("pk", flat=True))
        if not ids:
            continue
        deduplicated = 0
        if name == "tags":
            duplicates = records.filter(tag_id__in=queryset(proceeding).filter(anchor=new).values("tag_id"))
            deduplicated, _ = duplicates.delete()
        changes = {"anchor": new}
        if copy is not None and any(f.name == "acquisition" for f in records.model._meta.concrete_fields):
            changes["acquisition"] = copy
        moved = records.model._base_manager.filter(pk__in=ids).update(**changes) + deduplicated
        if moved:
            counts[name] = moved
    return counts


# ------------------------------------------------------------------ decisions


def stamps(anchor: Anchor, run: ExtractionRun) -> dict:
    """What a decision is about, in terms another installation's row numbers cannot imitate."""
    return {"anchor_at": anchor.created_at.isoformat(), "reading_at": run.queued_at.isoformat()}


def decisions(proceeding, anchors: dict[int, Anchor], runs: dict[int, ExtractionRun]) -> dict[int, dict]:
    """The latest decision per anchor for the reading in ``runs[anchor id]``.

    A passage of an earlier version that was checked against a replaced file stays decided for that version, however
    often its text is read again."""
    if not anchors:
        return {}
    events = AuditEvent.objects.filter(
        proceeding=proceeding, action__in=DECIDED, target_type="citations.anchor",
        target_id__in=[str(pk) for pk in anchors],
    ).order_by("-at", "-id")
    found: dict[int, dict] = {}
    for event in events:
        detail = event.detail or {}
        try:
            pk = int(event.target_id)
        except (TypeError, ValueError):
            continue
        anchor, run = anchors.get(pk), runs.get(pk)
        if anchor is None or run is None or pk in found:
            continue
        if anchor.version_id == run.version_id:
            fits = (detail.get("target_run_id") == run.pk
                    and detail.get("reading_at", run.queued_at.isoformat()) == run.queued_at.isoformat())
        else:
            fits = detail.get("target_version_id") == run.version_id
        if not fits or detail.get("anchor_at", anchor.created_at.isoformat()) != anchor.created_at.isoformat():
            continue
        found[pk] = {"action": detail.get("action"), "new_anchor_id": detail.get("new_anchor_id"),
                     "automatic": bool(detail.get("automatic")), "actor": event.actor_label or None, "at": event.at}
    return found


def settled_on(proceeding, anchor_ids: set[int]) -> set[tuple[int, int]]:
    """(anchor id, version id) pairs a person already decided after a file was replaced."""
    if not anchor_ids:
        return set()
    details = AuditEvent.objects.filter(
        proceeding=proceeding, action__in=DECIDED, target_type="citations.anchor",
        target_id__in=[str(pk) for pk in anchor_ids],
    ).values_list("target_id", "detail")
    return {(int(pk), d["target_version_id"]) for pk, d in details if (d or {}).get("target_version_id")}
