"""Review citations pinned to an earlier reading, or to an earlier version, after a document's text was read again.

Old ``Anchor`` rows are immutable and are never edited in place. A still-used passage is checked when

- a newer READY ``ExtractionRun`` exists on its version (or an area of a page was marked on another rendition); or
- its item's file was replaced and ``citations.carry`` could not move everything that uses it.

Where the same words stand in one certain place, ``citations.recheck`` follows them in the background and records it.
Everything else is listed here, and a person can:

- ``reanchor``: create a new immutable ``Anchor`` on the current reading (the certain match, or the segments the
  reviewer accepted or picked) and move the reviewing case's working records onto it, leaving the old anchor and any
  read-only or frozen records untouched; or
- ``keep_original``: keep the citation pinned to its original reading.

Decisions are recorded in the append-only audit log bound to the case, the anchor and the reading, so a decision
clears the review for that reading and the passage comes back if a later reading is published.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import Http404

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.review import policy

from . import review_items, review_usage, services
from .anchor_match import Reading, compare
from .models import Anchor, AnchorCarry
from .review_items import run_summary
from .review_usage import (  # noqa: F401 - other apps register through this module
    register_mutable_usage, register_readonly_usage, unregister_readonly_usage,
)
from .services import AnchorError, Segment, create_region_anchor, create_text_anchor, current_run

VALID_ACTIONS = ("reanchor", "keep_original")
MAX_ITEMS = 50
Kind = DocumentVersion.Kind
# Chats compare their own readings (chats.services.changes); email text has no stable sections; recordings have none.
UNCHECKED_KINDS = (Kind.CHAT, Kind.EMAIL, Kind.MAILBOX, Kind.AUDIO, Kind.VIDEO)


def _require_access(actor, proceeding, version: DocumentVersion) -> None:
    if (actor is None or not getattr(actor, "is_active", False)
            or not scope.all_visible_versions(proceeding).filter(pk=version.pk).exists()
            or not policy.decide(actor, proceeding, version=version, destination=policy.UI).allowed):
        raise Http404("No such version")


def stale_anchors(version: DocumentVersion, run: ExtractionRun):
    """Passages of ``version`` made on another reading than ``run``."""
    if version.kind in UNCHECKED_KINDS:
        return Anchor.objects.none()
    run_changed = Q(run_id__isnull=False) & ~Q(run_id=run.id)
    if run.rendition_id is None:
        rendition_changed = Q(kind=Anchor.Kind.REGION, rendition_id__isnull=False)
    elif version.kind == Kind.IMAGE:
        rendition_changed = Q(pk__in=[])  # areas of an image are drawn on the original, never on a reading copy
    else:
        rendition_changed = Q(kind=Anchor.Kind.REGION) & (
            Q(rendition_id__isnull=True) | ~Q(rendition_id=run.rendition_id)
        )
    return (Anchor.objects.filter(version=version).filter(run_changed | rendition_changed)
            .select_related("run", "version", "created_by").order_by("id"))


def left_anchors(proceeding, version: DocumentVersion):
    """Passages of earlier versions that were looked for in ``version``, and not looked for in a later one."""
    later = AnchorCarry.objects.filter(version__evidence_item_id=version.evidence_item_id,
                                       version__number__gt=version.number).values("old_anchor_id")
    rows = AnchorCarry.objects.filter(version=version).exclude(old_anchor_id__in=later)
    return (Anchor.objects.filter(pk__in=rows.values("old_anchor_id"),
                                  version__in=scope.all_visible_versions(proceeding))
            .select_related("run", "version", "created_by").order_by("id"))


@dataclass
class Affected:
    """The passages one case still uses that ``run`` puts in question."""

    anchors: list[Anchor]
    mutable: dict[int, dict[str, int]]
    readonly: dict[int, dict[str, int]]
    decisions: dict[int, dict]

    @property
    def pending(self) -> list[Anchor]:
        return [a for a in self.anchors if a.id not in self.decisions]


def affected(proceeding, version: DocumentVersion, run: ExtractionRun, *, anchors=None) -> Affected:
    if anchors is None:
        anchors = [*stale_anchors(version, run), *left_anchors(proceeding, version)]
    ids = {a.id for a in anchors}
    mutable = review_usage.mutable_by_anchor(proceeding, ids)
    # What a read-only record cites on an earlier version stays there for good; only this version's are listed.
    readonly = review_usage.readonly_by_anchor(proceeding, {a.id for a in anchors if a.version_id == version.pk})
    used = [a for a in anchors if a.id in mutable or a.id in readonly]
    decided = review_usage.decisions(proceeding, {a.id: a for a in used}, {a.id: run for a in used})
    return Affected(used, mutable, readonly, decided)


def pending_count(proceeding, version: DocumentVersion, *, actor) -> int:
    """Count still-in-use anchors that have not yet been reviewed for the current reading of ``version``."""
    _require_access(actor, proceeding, version)
    run = current_run(version)
    return len(affected(proceeding, version, run).pending) if run else 0


def list_affected_citations(proceeding, version: DocumentVersion, *, actor, include_reviewed: bool = False) -> dict:
    """List citations affected by the current reading of ``version``, at most ``MAX_ITEMS`` at a time."""
    _require_access(actor, proceeding, version)
    run = current_run(version)
    head = {"version": {"id": version.id, "label": version.evidence_item.label, "number": version.number,
                        "kind": version.kind},
            "current_run": run_summary(run)}
    if run is None:
        return {**head, "pending_count": 0, "total_count": 0, "items": []}
    found = affected(proceeding, version, run)
    shown = (found.anchors if include_reviewed else found.pending)[:MAX_ITEMS]
    items = []
    for item in review_items.describe(shown, run):
        pk = item["anchor_id"]
        items.append({
            **item,
            "current_run": head["current_run"],
            "usage_counts": dict(found.mutable.get(pk, {})),
            "immutable_usage_counts": dict(found.readonly.get(pk, {})),
            "reviewed": pk in found.decisions,
            "review_decision": found.decisions.get(pk),
        })
    return {**head, "pending_count": len(found.pending), "total_count": len(found.anchors), "items": items}


# ------------------------------------------------------------------ deciding


def _coerce_segments(segments: list[Segment | dict]) -> list[Segment]:
    out: list[Segment] = []
    for raw in segments:
        if isinstance(raw, Segment):
            out.append(raw)
        elif isinstance(raw, dict):
            out.append(Segment(page=raw.get("page"), start=raw["start"], end=raw["end"], block=raw.get("block") or None))
        else:
            raise AnchorError("Invalid segment specification.", 400)
    if not out:
        raise AnchorError("Provide at least one segment to re-anchor.", 400)
    return out


def _new_anchor(anchor: Anchor, version, run, *, segments, units, creator) -> Anchor:
    if anchor.kind == Anchor.Kind.REGION and segments is None:
        rects = (anchor.segments or [{}])[0].get("rects") or [[]]
        return create_region_anchor(version=version, page=anchor.page_start, rect=rects[0],
                                    description=anchor.description, user=creator, reuse=True)
    if anchor.kind != Anchor.Kind.TEXT:
        raise AnchorError("Only text citations can be re-anchored; choose keep_original for non-text passages.", 400)
    if segments is not None:
        chosen = _coerce_segments(segments)
    else:
        chosen = compare(anchor, Reading(run), lambda: Reading(anchor.run)).segments
        if chosen is None:
            raise AnchorError(
                "The quoted text changed, or fits more than one place, in the current reading. "
                "Supply adjusted segments or choose keep_original.", 400,
            )
    return create_text_anchor(version=version, segments=chosen, user=creator, units=units, run=run, reuse=True)


def resolve_citation(
    proceeding, version: DocumentVersion, anchor_id: int, *, actor, action: str, run_id: int,
    segments: list[Segment | dict] | None = None, units: str = "codepoint",
) -> dict:
    """A person's decision: move this case's working records to the current reading, or keep the original."""
    if action not in VALID_ACTIONS:
        raise AnchorError("Action must be 'reanchor' or 'keep_original'.", 400)
    _require_access(actor, proceeding, version)
    return _decide(proceeding, version, anchor_id, actor=actor, action=action, run_id=run_id, segments=segments,
                   units=units)


def follow(proceeding, version: DocumentVersion, anchor: Anchor, segments: list[Segment], *, run_id: int) -> dict:
    """The app's own decision for the same words in one certain place (``citations.recheck``). A passage used only by
    records that never move is noted as checked and stays."""
    movable = review_usage.mutable_by_anchor(proceeding, {anchor.id})
    return _decide(proceeding, version, anchor.id, actor=None, action="reanchor" if movable else "keep_original",
                   run_id=run_id, segments=segments if movable else None, units="codepoint")


@transaction.atomic
def _decide(proceeding, version, anchor_id, *, actor, action, run_id, segments, units) -> dict:
    locked = DocumentVersion.objects.select_for_update(no_key=True, of=("self",)).get(pk=version.pk)
    if actor is not None:
        _require_access(actor, proceeding, locked)
    elif not scope.all_visible_versions(proceeding).filter(pk=locked.pk).exists():
        raise Http404("No such version")
    run = current_run(locked)
    if run is None or run.pk != run_id:
        raise AnchorError("The current reading changed. Reload and review citations again.", 409)

    anchor = Anchor.objects.select_related("run", "version", "created_by").filter(
        pk=anchor_id, version__evidence_item_id=locked.evidence_item_id).first()
    if anchor is None:
        raise Http404("No such passage on this version")
    if anchor.version_id != locked.pk:
        if not left_anchors(proceeding, locked).filter(pk=anchor.pk).exists():
            raise Http404("No such passage on this version")
        if actor is not None:
            _require_access(actor, proceeding, anchor.version)
    elif not stale_anchors(locked, run).filter(pk=anchor.pk).exists():
        raise AnchorError("This citation already points to the current reading.", 400)

    # Asked before the uses: once its records have moved on, a decided passage has none left here.
    if review_usage.decisions(proceeding, {anchor.id: anchor}, {anchor.id: run}):
        raise AnchorError("This citation has already been reviewed. Reload to see the decision.", 409)
    found = affected(proceeding, locked, run, anchors=[anchor])
    if not found.anchors:
        raise Http404("No such citation in this case")
    if action == "reanchor" and not found.mutable:
        raise AnchorError("This citation is only used by immutable records. Choose keep_original.", 400)

    new_anchor, moved = None, {}
    detail = {"anchor_id": anchor.id, "old_run_id": anchor.run_id, "target_run_id": run.id, "action": action,
              **review_usage.stamps(anchor, run)}
    if anchor.version_id != locked.pk:
        detail["target_version_id"] = locked.pk
    if actor is None:
        detail["automatic"] = True
    if action == "reanchor":
        new_anchor = _new_anchor(anchor, locked, run, segments=segments, units=units,
                                 creator=actor or anchor.created_by)
        try:
            with transaction.atomic():
                moved = review_usage.move_mutable(proceeding, anchor, new_anchor)
        except IntegrityError as exc:
            if getattr(exc.__cause__, "sqlstate", None) != "23505":  # unique_violation
                raise
            raise AnchorError(
                "A citation already points to this passage. Choose another passage or keep the original.", 409,
            ) from exc
        detail.update(new_anchor_id=new_anchor.id, moved=moved)

    code = actions.CITATION_OCR_REVIEWED if actor is not None else actions.CITATION_FOLLOWED
    if audit.record(actor, code, target=anchor, proceeding=proceeding, detail=detail,
                    actor_label="" if actor is not None else "System") is None:
        raise AnchorError("The citation review decision could not be recorded.", 500)
    return {
        "anchor_id": anchor.id,
        "action": action,
        "old_run": run_summary(anchor.run),
        "current_run": run_summary(run),
        "new_anchor": services.anchor_payload(new_anchor) if new_anchor else None,
        "new_anchor_id": new_anchor.id if new_anchor else None,
        "moved": moved,
        "immutable_usage_counts": dict(found.readonly.get(anchor.id, {})),
        "reviewed": True,
    }
