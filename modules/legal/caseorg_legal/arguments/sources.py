"""Which sources one proceeding may see, for records that cite evidence indirectly.

Arguments, authority pinpoints and chronology accounts point at anchors and
evidence uses. Before any of their text, counts or relationships is returned for
a proceeding, the cited source must be visible there. This wraps
documents.scope (and through it review.policy) once per request so that many
rows can be checked without a query each.

A version is visible in P exactly when documents.scope.visible_versions(P, item)
would include it: some acquisition of that item with the same bytes is permitted
in P.
"""

from __future__ import annotations

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope


class SourceScope:
    def __init__(self, proceeding: Proceeding):
        self.proceeding = proceeding
        self._pairs: set[tuple[int, int]] | None = None
        self._items: set[int] | None = None
        self._uses: set[int] | None = None

    @property
    def pairs(self) -> set[tuple[int, int]]:
        if self._pairs is None:
            self._pairs = set(
                scope.visible_acquisitions(self.proceeding).values_list("evidence_item_id", "blob_id")
            )
        return self._pairs

    @property
    def item_ids(self) -> set[int]:
        if self._items is None:
            self._items = {item_id for item_id, _ in self.pairs}
        return self._items

    @property
    def use_ids(self) -> set[int]:
        if self._uses is None:
            from .services import visible_uses

            self._uses = {u.id for u in visible_uses(self.proceeding)}
        return self._uses

    def item_visible(self, item_id: int | None) -> bool:
        return item_id is not None and item_id in self.item_ids

    def version_visible(self, version) -> bool:
        return version is not None and (version.evidence_item_id, version.blob_id) in self.pairs

    def anchor_visible(self, anchor) -> bool:
        return anchor is not None and self.version_visible(anchor.version)

    def use_visible(self, use) -> bool:
        """A use of this proceeding must itself still be permitted; another
        proceeding's use is only usable here if its passage is visible here."""
        if use is None or use.review_status == use.ReviewStatus.CONFLICT:
            return False
        if use.proceeding_id == self.proceeding.id:
            return use.id in self.use_ids
        return self.anchor_visible(use.anchor)

    def sources_visible(self, *, use=None, anchor=None) -> bool:
        """True when every source given is visible (no source at all is True)."""
        if use is not None and not self.use_visible(use):
            return False
        if anchor is not None and not self.anchor_visible(anchor):
            return False
        return True
