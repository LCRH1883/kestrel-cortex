"""Scoped search provider for Applications, Relief Requests, and Order Terms."""

from __future__ import annotations

from caseorg_core.cases.models import Proceeding
from caseorg_core.extraction.pdf import normalize_for_search

from . import pinpoints
from .models import Application, ApplicationRequest

_QUOTES = "\"'“”‘’「」『』"


def _is_quoted(q: str) -> bool:
    q = (q or "").strip()
    return len(q) >= 2 and q[0] in _QUOTES and q[-1] in _QUOTES


def _matches(haystack_norm: str, normalized: str, tokens: list[str], literal: bool) -> bool:
    if literal:
        return normalized in haystack_norm
    return all(t in haystack_norm for t in tokens)


def search_applications(
    *, user, proceeding: Proceeding, query: str, normalized: str, limit: int
) -> list[dict]:
    """Search applications, relief requests, and order terms strictly within ``proceeding``."""
    tokens = [t for t in (normalized or "").split() if t]
    if not tokens:
        return []
    literal = _is_quoted(query)
    hits: list[dict] = []

    for app in Application.objects.filter(proceeding=proceeding):
        parts = [app.title, app.notes, app.route, app.get_route_display()]
        hay = normalize_for_search(" ".join(p for p in parts if p))
        if not _matches(hay, normalized, tokens, literal):
            continue
        score = sum(hay.count(t) for t in tokens) + 3
        if normalized in normalize_for_search(app.title):
            score += 4
        hits.append(
            {
                "kind": "application",
                "id": f"app-{app.id}",
                "title": app.title,
                "label": f"{app.get_route_display()} · {app.get_status_display()}",
                "snippet": (app.notes or app.title)[:240],
                "url": f"/c/{proceeding.code}/applications/{app.id}",
                "score": score,
                "application_id": app.id,
            }
        )

    requests_qs = ApplicationRequest.objects.filter(
        application__proceeding=proceeding
    ).select_related("application")
    for req in requests_qs:
        parts = [req.summary, req.exact_text]
        hay = normalize_for_search(" ".join(p for p in parts if p))
        if not _matches(hay, normalized, tokens, literal):
            continue
        score = sum(hay.count(t) for t in tokens) + 2
        hits.append(
            {
                "kind": "application",
                "id": f"req-{req.id}",
                "title": f"{req.application.title} · Request #{req.order_index}",
                "label": f"Relief request #{req.order_index} · {req.get_disposition_display()}",
                "snippet": (req.exact_text or req.summary)[:240],
                "url": f"/c/{proceeding.code}/applications/{req.application_id}",
                "score": score,
                "application_id": req.application_id,
                "request_id": req.id,
            }
        )

    terms_qs = pinpoints.readable_terms(proceeding).select_related(
        "determination__application", "determination__order_family", "source_version__family")
    for term in terms_qs:
        app_id = term.determination.application_id
        hay = normalize_for_search(term.exact_text or "")
        if not _matches(hay, normalized, tokens, literal):
            continue
        score = sum(hay.count(t) for t in tokens) + 2
        hits.append(
            {
                "kind": "application",
                "id": f"term-{term.id}",
                "title": f"{pinpoints.belongs_to(term)} · Order term #{term.term_number}",
                "label": f"{term.get_kind_display()} #{term.term_number} · {term.get_status_display()}",
                "snippet": (term.exact_text or "")[:240],
                "url": f"/c/{proceeding.code}/applications/{app_id}" if app_id else pinpoints.term_url(proceeding.code, term),
                "score": score,
                "application_id": app_id,
                "order_term_id": term.id,
            }
        )

    hits.sort(key=lambda h: -(h.get("score") or 0))
    return hits[:limit]
