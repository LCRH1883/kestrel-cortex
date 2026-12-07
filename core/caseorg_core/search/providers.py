"""Search provider registry: other apps add their own record kinds to search.

Register from your AppConfig.ready():

    from caseorg_core.search import providers
    providers.register("authority", my_provider)

A provider is called once per search with keyword arguments only:

    fn(*, user, proceeding, query: str, normalized: str, limit: int) -> list[dict]

- ``query`` is the user's query (trimmed, quotes kept), ``normalized`` is the
  same query through extraction.pdf.normalize_for_search with quotes removed.
- Each hit is ``{kind, id, title, snippet, url, score?}``; ``url`` is a frontend
  route (e.g. ``/c/C1/authorities/12``). Optional extra keys (``label``,
  ``highlights``, ``match``) pass through to the UI unchanged.
- The provider must apply its own scope for ``proceeding`` (and policy for
  evidence-derived text) before returning anything. search.service never
  widens or filters what a provider returns; a provider that raises is skipped
  and reported in ``provider_errors`` without breaking the search.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

Provider = Callable[..., list[dict[str, Any]]]

_REGISTRY: dict[str, Provider] = {}


def register(kind: str, fn: Provider) -> None:
    """Register (or replace) the provider for ``kind``. Idempotent, safe to call from ready()."""
    if not kind or not isinstance(kind, str):
        raise ValueError("kind must be a non-empty string")
    if not callable(fn):
        raise TypeError("provider must be callable")
    _REGISTRY[kind] = fn


def unregister(kind: str) -> None:
    """Remove a provider (mainly for tests)."""
    _REGISTRY.pop(kind, None)


def providers() -> dict[str, Provider]:
    """A snapshot of the registered providers, keyed by kind."""
    return dict(_REGISTRY)


def normalize_hit(kind: str, hit: dict[str, Any], match: list[str]) -> dict[str, Any] | None:
    """Turn a provider hit into the shape the search UI renders (key, excerpt, highlights, match)."""
    if not isinstance(hit, dict) or hit.get("id") is None or not hit.get("url"):
        return None
    hit_kind = hit.get("kind") or kind
    snippet = hit.get("snippet") or ""
    out = {
        "label": hit.get("label") or "",
        "highlights": hit.get("highlights") or [],
        "match": hit.get("match") or match,
        **hit,
        "kind": hit_kind,
        "key": f"{hit_kind}:{hit['id']}",
        "title": hit.get("title") or "",
        "excerpt": hit.get("excerpt") or snippet,
        "snippet": snippet,
    }
    return out
