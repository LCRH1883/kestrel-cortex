"""Coverage notes for analysis read-outs: what is not processed or reviewed yet.

``coverage(proceeding)`` says when a derived count may be incomplete because a relevant job or review has not
finished. Every number is taken from rows the proceeding may see (documents.scope through
``arguments.sources.SourceScope``; reasoning through ``reasoning_flags.load``), so a hidden document, use,
relation or step never changes a note. A note is a workflow prompt, never a finding.

Notes (``code``):

- ``unprocessed_documents``: visible evidence items whose current visible version has no READY extraction run
  (text-based counts may miss them);
- ``draft_uses``: visible evidence uses of this proceeding still in draft;
- ``proposed_relations``: visible event relationships still proposed;
- ``proposed_steps``: shown reasoning steps still proposed;
- ``no_binders``: informational only (does not make coverage incomplete): the proceeding has no binders yet, so
  paper locations cannot be listed.
"""

from __future__ import annotations

from django.db.models import Q

from caseorg_core.cases.models import Proceeding

INFORMATIONAL = {"no_binders"}


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def current_versions(proceeding: Proceeding) -> dict[int, object]:
    """item id -> its current visible version (highest number among versions whose bytes are permitted here)."""
    from caseorg_core.documents import scope
    from caseorg_core.documents.models import DocumentVersion

    pairs = set(scope.visible_acquisitions(proceeding).values_list("evidence_item_id", "blob_id"))
    if not pairs:
        return {}
    item_ids = {i for i, _ in pairs}
    out: dict[int, object] = {}
    for v in (
        DocumentVersion.objects.filter(evidence_item_id__in=item_ids)
        .select_related("evidence_item")
        .order_by("evidence_item_id", "number")
    ):
        if (v.evidence_item_id, v.blob_id) in pairs:
            out[v.evidence_item_id] = v  # ascending: the last one wins
    return out


def unprocessed_items(proceeding: Proceeding) -> list:
    """Visible evidence items (sorted by label) whose current visible version has no READY extraction run."""
    from caseorg_core.extraction.models import ExtractionRun

    versions = current_versions(proceeding)
    if not versions:
        return []
    ready = set(
        ExtractionRun.objects.filter(
            version_id__in=[v.id for v in versions.values()], status=ExtractionRun.Status.READY
        ).values_list("version_id", flat=True)
    )
    items = [v.evidence_item for v in versions.values() if v.id not in ready]
    return sorted(items, key=lambda i: (i.label, i.id))


def _proposed_relations(proceeding: Proceeding) -> int:
    from caseorg_core.chronology.models import EventRelation
    from caseorg_core.chronology.services import View

    view = View(proceeding)
    rels = (
        EventRelation.objects.filter(
            review_status=EventRelation.ReviewStatus.PROPOSED,
            from_event__links__proceeding=proceeding, to_event__links__proceeding=proceeding,
        )
        .filter(Q(proceeding__isnull=True) | Q(proceeding=proceeding))
        .distinct()
        .select_related("to_event")
        .prefetch_related("to_event__links", "sources__anchor__version", "sources__evidence_use__anchor__version")
    )
    return sum(1 for rel in rels if view.relation_visible(rel, rel.to_event))


def coverage(proceeding: Proceeding, *, reasoning=None) -> dict:
    """``{"complete": bool, "notes": [{code, message}]}`` for this proceeding (visible rows only)."""
    from .reasoning_flags import load

    r = reasoning if reasoning is not None else load(proceeding)
    notes: list[dict] = []

    n = len(unprocessed_items(proceeding))
    if n:
        notes.append({
            "code": "unprocessed_documents",
            "message": f"{_plural(n, 'document is', 'documents are')} not processed yet; "
                       "text-based counts may be incomplete.",
        })
    drafts = sum(1 for u in r.uses.values() if u.review_status == "draft")
    if drafts:
        notes.append({
            "code": "draft_uses",
            "message": f"{_plural(drafts, 'linked passage is', 'linked passages are')} still a draft; "
                       "counts include them until they are reviewed.",
        })
    rels = _proposed_relations(proceeding)
    if rels:
        notes.append({
            "code": "proposed_relations",
            "message": f"{_plural(rels, 'event relationship is', 'event relationships are')} proposed and not yet reviewed.",
        })
    steps = sum(1 for s in r.steps.values() if s.review_status == "proposed")
    if steps:
        notes.append({
            "code": "proposed_steps",
            "message": f"{_plural(steps, 'reasoning step is', 'reasoning steps are')} proposed and not yet reviewed.",
        })
    if not proceeding.binders.exists():
        notes.append({
            "code": "no_binders",
            "message": "No binders yet in this proceeding, so paper locations cannot be listed.",
        })
    return {"complete": not any(n["code"] not in INFORMATIONAL for n in notes), "notes": notes}
