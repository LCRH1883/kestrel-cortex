"""Task serialization, source-link inference, and global search provider."""

from __future__ import annotations

from urllib.parse import quote

from django.utils import timezone

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.models import Anchor
from caseorg_core.extraction.pdf import normalize_for_search

from .models import Task


def infer_source_fields(proceeding: Proceeding, data: dict) -> dict:
    """Fill missing source_url / source_label / source_kind from structured IDs."""
    out = dict(data)
    code = proceeding.code
    source_url = (out.get("source_url") or "").strip()
    source_label = (out.get("source_label") or "").strip()
    source_kind = (out.get("source_kind") or "").strip()

    correspondence_label = (out.get("correspondence_label") or "").strip()
    evidence_label = (out.get("evidence_label") or "").strip()
    claim_local_id = (out.get("claim_local_id") or "").strip()
    draft_id = out.get("draft_id")
    anchor_id = out.get("anchor_id")
    comment_id = out.get("comment_id")

    if correspondence_label:
        if not source_url:
            source_url = f"/c/{code}/correspondence/{quote(correspondence_label, safe='')}"
        if not source_label:
            source_label = correspondence_label
        if not source_kind:
            source_kind = "correspondence"
    elif evidence_label:
        page = None
        version_num = None
        if anchor_id:
            anchor = Anchor.objects.select_related("version").filter(pk=anchor_id).first()
            if anchor is not None:
                version_num = anchor.version.number
                page = anchor.page_start
        if not source_url:
            base = f"/c/{code}/read/{quote(evidence_label, safe='')}"
            params = []
            if version_num is not None:
                params.append(f"v={version_num}")
            if page is not None:
                params.append(f"page={page}")
            if anchor_id:
                params.append(f"anchor={anchor_id}")
            source_url = f"{base}?{'&'.join(params)}" if params else base
        if not source_label:
            source_label = f"{evidence_label} p.{page}" if page is not None else evidence_label
        if not source_kind:
            source_kind = "evidence"
    elif claim_local_id:
        if not source_url:
            source_url = f"/c/{code}/claims/{quote(claim_local_id, safe='')}"
        if not source_label:
            source_label = claim_local_id
        if not source_kind:
            source_kind = "claim"
    elif draft_id:
        if not source_url:
            source_url = f"/c/{code}/drafts/{draft_id}"
        if not source_label:
            source_label = f"Note #{draft_id}"
        if not source_kind:
            source_kind = "draft"
    elif comment_id:
        if not source_label:
            source_label = f"Comment #{comment_id}"
        if not source_kind:
            source_kind = "comment"

    out["source_url"] = source_url
    out["source_label"] = source_label
    out["source_kind"] = source_kind
    return out


def serialize_task(task: Task) -> dict:
    return {
        "id": task.id,
        "proceeding": task.proceeding.code,
        "title": task.title,
        "description": task.description,
        "status": task.status,
        "status_label": task.get_status_display(),
        "priority": task.priority,
        "priority_label": task.get_priority_display(),
        "due_date": task.due_date.isoformat() if task.due_date else None,
        "is_overdue": task.is_overdue,
        "assignee": task.assignee,
        "source_kind": task.source_kind,
        "source_label": task.source_label,
        "source_url": task.source_url,
        "claim_local_id": task.claim_local_id,
        "evidence_label": task.evidence_label,
        "anchor_id": task.anchor_id,
        "draft_id": task.draft_id,
        "comment_id": task.comment_id,
        "correspondence_label": task.correspondence_label,
        "gap_type": task.gap_type,
        "gap_type_label": task.get_gap_type_display() if task.gap_type else "",
        "gap_key": task.gap_key,
        "target_kind": task.target_kind,
        "target_id": task.target_id,
        "rationale": task.rationale,
        "completed_at": task.completed_at.isoformat() if task.completed_at else None,
        "created_by": task.created_by.username,
        "created_at": task.created_at.isoformat(),
        "updated_at": task.updated_at.isoformat(),
    }


def gap_task_ref(task: Task) -> dict:
    """The short task summary an analysis gap row carries (GapTaskRef)."""
    return {
        "id": task.id,
        "status": task.status,
        "status_label": task.get_status_display(),
        "priority": task.priority,
        "rationale": task.rationale,
        "title": task.title,
    }


def summary_counts(proceeding: Proceeding) -> dict:
    today = timezone.localdate()
    qs = Task.objects.filter(proceeding=proceeding)
    open_qs = qs.filter(status__in=Task.OPEN_STATUSES)
    return {
        "open": open_qs.count(),
        "done": qs.filter(status=Task.Status.DONE).count(),
        "overdue": open_qs.filter(due_date__lt=today).count(),
        "total": qs.count(),
    }


def search_provider(*, user, proceeding: Proceeding, query: str, normalized: str, limit: int) -> list[dict]:
    """Global search provider for proceeding-scoped tasks."""
    tokens = normalized.split()
    if not tokens:
        return []

    hits: list[dict] = []
    for task in Task.objects.filter(proceeding=proceeding).ordered():
        haystack = normalize_for_search(
            " ".join(filter(None, [task.title, task.description, task.source_label, task.assignee]))
        )
        if not all(tok in haystack for tok in tokens):
            continue
        snippet_parts = [task.get_status_display()]
        if task.source_label:
            snippet_parts.append(task.source_label)
        if task.description:
            snippet_parts.append(task.description.strip().splitlines()[0][:140])
        hits.append({
            "kind": "task",
            "id": task.id,
            "title": task.title,
            "label": task.source_label or task.get_priority_display(),
            "snippet": " · ".join(snippet_parts),
            "url": f"/c/{proceeding.code}/tasks?id={task.id}",
            "score": sum(haystack.count(tok) for tok in tokens),
        })
        if len(hits) >= limit:
            break
    return hits
