"""Durable snippets: server-resolved verbatim quotes, idempotent proposals, optimistic review, and search."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from typing import Any

from django.db import transaction
from django.utils import timezone

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.citations.models import Anchor
from caseorg_core.documents import scope as doc_scope
from caseorg_core.extraction.pdf import normalize_for_search
from caseorg_core.review import policy

from caseorg_core.ai.models import Snippet, SnippetAnchor, SnippetReview
from caseorg_core.ai.services import embeddings as embedding_service
from caseorg_core.ai.services import scope as ai_scope


class SnippetError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _clean_tags(tags: list[str] | None) -> list[str]:
    if not tags:
        return []
    seen: set[str] = set()
    out: list[str] = []
    for raw in tags:
        t = str(raw).strip()
        if t and t.casefold() not in seen:
            seen.add(t.casefold())
            out.append(t[:64])
    return out[:25]


def _source_order_key(anchor: Anchor) -> tuple[int, int, int, int]:
    first_start = 0
    if anchor.segments and isinstance(anchor.segments, list) and isinstance(anchor.segments[0], dict):
        first_start = int(anchor.segments[0].get("start") or 0)
    return (anchor.version_id, anchor.page_start or 0, first_start, anchor.id)


def propose_snippet(
    user,
    proceeding: Proceeding,
    *,
    anchor_ids: list[int],
    kind: str = Snippet.Kind.QUOTE,
    explanation: str = "",
    topic_tags: list[str] | None = None,
    claim_local_id: str | None = None,
    idempotency_key: str = "",
    run_id: str = "",
    provider_name: str = "",
    model_id: str = "",
    destination: str = policy.UI,
    privilege_override=None,
) -> tuple[Snippet, bool]:
    """Durably persist a candidate snippet backed by authoritative source anchors.

    Returns ``(snippet, created)``. When ``(proceeding, run_id, idempotency_key)``
    already exists, returns ``(existing, False)`` without duplicating.
    """
    if not anchor_ids:
        raise SnippetError("At least one anchor_id is required.", 400)

    valid_kinds = {choice[0] for choice in Snippet.Kind.choices}
    if kind not in valid_kinds:
        raise SnippetError(f"Invalid snippet kind: {kind!r}.", 400)

    idempotency_key = (idempotency_key or "").strip()[:160]
    run_id = (run_id or "").strip()[:160]

    # Check idempotency first
    if idempotency_key:
        existing = (
            Snippet.objects.filter(
                proceeding=proceeding,
                run_id=run_id,
                idempotency_key=idempotency_key,
            )
            .prefetch_related("snippet_anchors__anchor__version__evidence_item", "reviews__reviewer")
            .first()
        )
        if existing is not None:
            if not ai_scope.is_snippet_allowed(
                user, existing, proceeding, destination=destination, privilege_override=privilege_override
            ):
                raise SnippetError("Underlying source is not permitted in this scope.", 403)
            return existing, False

    unique_ids = list(dict.fromkeys(int(aid) for aid in anchor_ids))
    anchors_by_id = {
        a.id: a
        for a in Anchor.objects.filter(id__in=unique_ids).select_related("version__evidence_item")
    }
    if len(anchors_by_id) != len(unique_ids):
        raise SnippetError("One or more anchor_ids were not found.", 404)

    ordered_anchors = sorted(anchors_by_id.values(), key=_source_order_key)
    for anchor in ordered_anchors:
        decision = ai_scope.decide_version(
            user, anchor.version, proceeding, destination=destination, privilege_override=privilege_override
        )
        if not decision.allowed or ai_scope.anchor_withheld(anchor, proceeding, destination):
            reason = decision.reason_code if not decision.allowed else policy.MESSAGE_MARKED
            raise SnippetError(
                f"Source anchor {anchor.id} is not permitted for destination {destination!r} ({reason}).",
                403,
            )

    claim = None
    if claim_local_id:
        claim = ClaimIssue.objects.filter(proceeding=proceeding, local_id=claim_local_id.strip()).first()
        if claim is None:
            raise SnippetError(f"Claim {claim_local_id!r} not found in proceeding {proceeding.code}.", 404)

    verbatim_text = ai_scope.authoritative_quote(ordered_anchors)
    quote_sha256 = hashlib.sha256(verbatim_text.encode("utf-8")).hexdigest()
    version_ids = {a.version_id for a in ordered_anchors}
    single_version = ordered_anchors[0].version if len(version_ids) == 1 else None

    with transaction.atomic():
        snippet = Snippet.objects.create(
            proceeding=proceeding,
            status=Snippet.Status.CANDIDATE,
            kind=kind,
            verbatim_text=verbatim_text,
            quote_sha256=quote_sha256,
            explanation=(explanation or "").strip(),
            topic_tags=_clean_tags(topic_tags),
            claim=claim,
            source_version=single_version,
            idempotency_key=idempotency_key,
            run_id=run_id,
            provider_name=(provider_name or "").strip()[:120],
            model_id=(model_id or "").strip()[:200],
            created_by=user if getattr(user, "is_authenticated", False) else None,
        )
        for idx, anchor in enumerate(ordered_anchors):
            SnippetAnchor.objects.create(snippet=snippet, anchor=anchor, order=idx)

    embedding_service.upsert_snippet_embedding(snippet)
    return snippet, True


@transaction.atomic
def review_snippet(
    user,
    proceeding: Proceeding,
    snippet_id: int,
    *,
    status: str | None = None,
    explanation: str | None = None,
    topic_tags: list[str] | None = None,
    note: str = "",
    expected_revision: int | None = None,
    checks: Iterable[str] = (),
) -> Snippet:
    """Approve, reject, mark stale, or edit explanation/tags with optimistic concurrency.

    ``verbatim_text`` and ``quote_sha256`` are NEVER modified.
    ``checks``: codes of what the person was told to look at first (``suggestion_checks``), kept in the review record.
    """
    snippet = (
        Snippet.objects.select_for_update(of=("self",)).filter(id=snippet_id, proceeding=proceeding)
        .select_related("claim", "source_version__evidence_item", "created_by", "reviewed_by")
        .prefetch_related("snippet_anchors__anchor__version__evidence_item", "reviews__reviewer")
        .first()
    )
    if snippet is None or not ai_scope.is_snippet_allowed(user, snippet, proceeding, destination=policy.UI):
        raise SnippetError("Snippet not found in this proceeding.", 404)

    if expected_revision is not None and int(expected_revision) != snippet.revision:
        raise SnippetError(
            f"Revision conflict: expected {expected_revision}, current is {snippet.revision}.",
            409,
        )

    valid_statuses = {choice[0] for choice in Snippet.Status.choices}
    new_status = status if status is not None else snippet.status
    if new_status not in valid_statuses:
        raise SnippetError(f"Invalid snippet status: {new_status!r}.", 400)

    previous_status = snippet.status
    snippet.status = new_status
    if explanation is not None:
        snippet.explanation = explanation.strip()
    if topic_tags is not None:
        snippet.topic_tags = _clean_tags(topic_tags)
    snippet.reviewed_by = user
    snippet.reviewed_at = timezone.now()
    snippet.revision = snippet.revision + 1
    # Explicitly exclude verbatim_text and quote_sha256 from update_fields.
    snippet.save(
        update_fields=[
            "status",
            "explanation",
            "topic_tags",
            "reviewed_by",
            "reviewed_at",
            "revision",
            "updated_at",
        ]
    )
    SnippetReview.objects.create(
        snippet=snippet,
        reviewer=user,
        previous_status=previous_status,
        new_status=new_status,
        note="\n".join(filter(None, [(note or "").strip(), f"Checks shown: {', '.join(checks)}" if checks else ""])),
    )

    embedding_service.upsert_snippet_embedding(snippet)
    snippet._prefetched_objects_cache.pop("reviews", None)
    return snippet


def serialize_snippet(snippet: Snippet, *, include_reviews: bool = True) -> dict[str, Any]:
    anchors = []
    for link in snippet.snippet_anchors.all():
        a = link.anchor
        v = a.version
        anchors.append({
            "anchor_id": a.id,
            "order": link.order,
            "label": v.evidence_item.label,
            "title": v.evidence_item.title,
            "version": v.number,
            "page_start": a.page_start,
            "page_end": a.page_end,
            "quote": a.quote,
        })
    data: dict[str, Any] = {
        "id": snippet.id,
        "proceeding": snippet.proceeding.code,
        "status": snippet.status,
        "kind": snippet.kind,
        "verbatim_text": snippet.verbatim_text,
        "quote_sha256": snippet.quote_sha256,
        "explanation": snippet.explanation,
        "topic_tags": snippet.topic_tags or [],
        "claim_local_id": snippet.claim.local_id if snippet.claim_id else None,
        "anchors": anchors,
        "idempotency_key": snippet.idempotency_key,
        "run_id": snippet.run_id,
        "provider_name": snippet.provider_name,
        "model_id": snippet.model_id,
        "created_by": snippet.created_by.username if snippet.created_by_id else None,
        "reviewed_by": snippet.reviewed_by.username if snippet.reviewed_by_id else None,
        "reviewed_at": snippet.reviewed_at.isoformat() if snippet.reviewed_at else None,
        "revision": snippet.revision,
        "created_at": snippet.created_at.isoformat(),
        "updated_at": snippet.updated_at.isoformat(),
    }
    if include_reviews:
        data["reviews"] = [
            {
                "id": r.id,
                "reviewer": r.reviewer.username,
                "previous_status": r.previous_status,
                "new_status": r.new_status,
                "note": r.note,
                "created_at": r.created_at.isoformat(),
            }
            for r in snippet.reviews.all()
        ]
    return data


def _visible_ui_snippets(user, proceeding, qs):
    rows = list(qs)
    links = {s.pk: list(s.snippet_anchors.all()) for s in rows}
    ids = {link.anchor.version_id for group in links.values() for link in group}
    versions = doc_scope.all_visible_versions(proceeding).filter(pk__in=ids)
    allowed = set(policy.readable_versions(user, proceeding, versions, policy.UI).values_list("pk", flat=True))
    for snippet in rows:
        group = links[snippet.pk]
        if not group or any(link.order != i or link.anchor.version_id not in allowed for i, link in enumerate(group)):
            continue
        if ai_scope.authoritative_quote([link.anchor for link in group]) == snippet.verbatim_text:
            yield snippet


def candidate_count(user, proceeding):
    qs = Snippet.objects.filter(proceeding=proceeding, status=Snippet.Status.CANDIDATE).only(
        "pk", "verbatim_text"
    ).prefetch_related("snippet_anchors__anchor")
    return sum(1 for _ in _visible_ui_snippets(user, proceeding, qs))


def list_snippets(
    user,
    proceeding: Proceeding,
    *,
    status: str | None = None,
    destination: str = policy.UI,
    claim_local_id: str | None = None,
    run_id: str | None = None,
    snippet_ids=None,
) -> list[dict[str, Any]]:
    qs = (
        Snippet.objects.filter(proceeding=proceeding)
        .select_related("proceeding", "claim", "source_version__evidence_item", "created_by", "reviewed_by")
        .prefetch_related("snippet_anchors__anchor__version__evidence_item", "reviews__reviewer")
    )
    if run_id:
        qs = qs.filter(run_id=run_id)
    if snippet_ids is not None:
        qs = qs.filter(pk__in=snippet_ids)
    if status:
        qs = qs.filter(status=status)
    if claim_local_id:
        qs = qs.filter(claim__local_id=claim_local_id)

    if destination == policy.UI:
        return [serialize_snippet(s) for s in _visible_ui_snippets(user, proceeding, qs)]
    out: list[dict[str, Any]] = []
    for snippet in qs:
        if not ai_scope.is_snippet_allowed(user, snippet, proceeding, destination=destination):
            continue
        out.append(serialize_snippet(snippet, include_reviews=True))
    return out


def search_provider(*, user, proceeding: Proceeding, query: str, normalized: str, limit: int) -> list[dict[str, Any]]:
    """Search provider for ``search.providers``: surfaces approved snippets within scope."""
    tokens = [t for t in normalized.split() if t]
    if not tokens:
        return []

    qs = (
        Snippet.objects.filter(proceeding=proceeding, status=Snippet.Status.APPROVED)
        .select_related("proceeding", "claim")
        .prefetch_related("snippet_anchors__anchor__version__evidence_item")
    )
    hits: list[dict[str, Any]] = []
    for snippet in qs:
        if not ai_scope.is_snippet_allowed(user, snippet, proceeding, destination=policy.UI):
            continue
        haystack = normalize_for_search(
            " ".join([snippet.explanation or "", snippet.verbatim_text or "", " ".join(snippet.topic_tags or [])])
        )
        if not all(t in haystack for t in tokens):
            continue
        first_link = snippet.snippet_anchors.first()
        first_anchor = first_link.anchor if first_link else None
        if first_anchor is not None:
            label = first_anchor.version.evidence_item.label
            ver = first_anchor.version.number
            page = first_anchor.page_start or 1
            url = f"/c/{proceeding.code}/read/{label}?v={ver}&page={page}&anchor={first_anchor.id}"
        else:
            label = ""
            url = f"/c/{proceeding.code}/ai?snippet={snippet.id}"

        title = snippet.explanation[:120] if snippet.explanation else f"Approved snippet #{snippet.id}"
        excerpt = snippet.verbatim_text[:240]
        score = sum(haystack.count(t) for t in tokens)
        hits.append({
            "kind": "approved_snippet",
            "id": snippet.id,
            "title": title,
            "label": label,
            "snippet": excerpt,
            "url": url,
            "score": score,
            "match": ["approved_snippet"],
        })
        if len(hits) >= limit:
            break
    return hits
