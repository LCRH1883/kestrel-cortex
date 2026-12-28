"""Reads core screens, search and AI tools ask a product for, without importing the product.

Each name below is an extension point with an empty default, so core works with no product installed. A product
registers its implementation from ``AppConfig.ready()``:

    from caseorg_core.cases import extensions
    extensions.placements_for.register(services.placements_for)

and core calls it like a function: ``extensions.placements_for(proceeding, version)``. One implementation per point;
registering again replaces it. An implementation applies its own scope and policy for ``proceeding`` before it
returns anything, and its errors reach the caller: a point never hides a failed read. Defaults only ever show less.

Search kinds, AI tools, proposal handlers and search filters have their own registries (``search.providers``,
``ai.services.tools.register_tools``, ``ai.services.proposals``, ``search.record_filters``).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any


class ExtensionPoint:
    def __init__(self, name: str, default: Callable[..., Any]):
        self.name, self._default, self._fn = name, default, None

    def register(self, fn: Callable[..., Any]) -> None:
        if not callable(fn):
            raise TypeError(f"{self.name}: the implementation must be callable")
        self._fn = fn

    def unregister(self) -> None:
        """Go back to the empty default (mainly for tests)."""
        self._fn = None

    def __call__(self, *args, **kwargs):
        return (self._fn or self._default)(*args, **kwargs)


class NoSources:
    """The source check when no product provides one: a record that cites a source stays hidden."""

    def __init__(self, proceeding):
        self.proceeding = proceeding

    def sources_visible(self, *, use=None, anchor=None) -> bool:
        return use is None and anchor is None


def _empty_list(*args, **kwargs) -> list:
    return []


# ------------------------------------------------------------------ evidence links

# (proceeding, *conditions, **filters) -> list of the evidence uses this proceeding may see
visible_uses = ExtensionPoint("visible_uses", _empty_list)
# (proceeding) -> object with sources_visible(use=, anchor=) -> bool, reading its scope once per request
source_scope = ExtensionPoint("source_scope", NoSources)

# ------------------------------------------------------------------ claim list and worksheet

# (proceeding, claims) -> (visible pleading paragraph ids, visible register paragraph ids)
claim_source_ids = ExtensionPoint("claim_source_ids", lambda proceeding, claims: (set(), set()))
# (claim, paragraph ids already shown) -> list[dict]
claim_register_paragraphs = ExtensionPoint("claim_register_paragraphs", _empty_list)
# (proceeding) -> {claim id: {direction: count}}
evidence_counts = ExtensionPoint("evidence_counts", lambda proceeding: {})
# (claim, user) -> (targets, rows, uses, requires_fact)
worksheet_evidence = ExtensionPoint("worksheet_evidence", lambda claim, user: ([], [], [], False))
# (proceeding, user, claim=) -> list[dict]
arguments_for = ExtensionPoint("arguments_for", _empty_list)
# (proceeding, claim, source_scope) -> list[dict]
authorities_for_claim = ExtensionPoint("authorities_for_claim", _empty_list)

# ------------------------------------------------------------------ tasks

# (proceeding) -> ids of tasks made from a record this case may not read now, because they carry its words
hidden_task_ids = ExtensionPoint("hidden_task_ids", _empty_list)

# ------------------------------------------------------------------ authorities (AI tool)

# (proceeding, query, include_notes=) -> list[dict]
list_authorities = ExtensionPoint("list_authorities", _empty_list)
# (authority id, proceeding) -> dict
authority_detail = ExtensionPoint("authority_detail", lambda authority_id, proceeding: {})

# ------------------------------------------------------------------ paper locations

# (proceeding, version, page=None) -> list[dict]
placements_for = ExtensionPoint("placements_for", _empty_list)
# (proceeding, evidence item) -> list[dict]
aliases_for = ExtensionPoint("aliases_for", _empty_list)
# (proceeding, {(version_id, page or None)}) -> {key: (labels, placements)} for a page of search results.
# None leaves the individual lookups in use for products without a batch reader.
search_locations = ExtensionPoint("search_locations", lambda proceeding, keys: None)
# (proceeding, text) -> {kind: forward|reverse|ambiguous|none, candidates: [...], ...}
resolve_location = ExtensionPoint("resolve_location", lambda proceeding, text: {"kind": "none", "candidates": []})
