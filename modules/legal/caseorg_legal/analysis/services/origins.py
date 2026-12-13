"""Source origins: occurrences, items and origins of cited sources.

A review aid for counting independent sources, never evidentiary weight:

- an *occurrence* is one evidence use or one cited passage (every copy counted);
- an *item* is one documents.EvidenceItem;
- an *origin* is a set of items treated as one source: items whose cited versions share the same
  bytes (one Blob) are one origin without any review, and items in a REVIEWED
  ``SourceOriginGroup`` of this proceeding are one origin. Both rules join transitively (the
  memo, its attachment copy with the same bytes and a printed copy in a reviewed group are one
  origin). PROPOSED groups merge nothing (they raise ``unreviewed_candidates``) and
  INDEPENDENT groups record that the items do not share an origin.

Grouping never merges, hides or deduplicates items, occurrences, acquisitions, grants or uses.

Candidates (``candidates``) are computed from items visible in the proceeding only, from
recorded facts, never from similar titles or names:

- ``identical_bytes``: two or more items whose permitted copies share a Blob (already counted
  once; informational). This includes an attachment occurrence whose bytes equal a standalone
  item;
- ``repeated_attachment``: one child item occurring under several visible parents (FamilyLink);
  whether those parents share an origin needs review;
- ``quoted_message``: a reply or forward recorded between two visible messages (message headers
  or provider thread ids, or a heuristic link a person confirmed); a reply may quote the
  earlier message, so it needs review.

Callers pass only rows the proceeding may see; nothing here widens visibility.
"""

from __future__ import annotations

from collections import defaultdict

from django.db.models import F, Q

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope

from ..models import GraphSuggestion, SourceOriginGroup, SourceOriginMember

REVIEWED = SourceOriginGroup.ReviewStatus.REVIEWED
PROPOSED = SourceOriginGroup.ReviewStatus.PROPOSED
INDEPENDENT = SourceOriginGroup.ReviewStatus.INDEPENDENT
MAX_CANDIDATES = 500
REASON_ORDER = {"identical_bytes": 0, "repeated_attachment": 1, "quoted_message": 2}
RULE_PREFIX = "rule:origin_candidates:"
_CACHE_ATTR = "_origin_index"


def origin_key(item_id: int, blob_id: int | None, groups: dict[int, int]) -> str:
    """One item's own origin key: ``group:<id>`` when it is in a reviewed group of this proceeding
    (``groups`` maps item id -> reviewed group id), otherwise ``blob:<id>`` of the cited version.
    ``count_sources`` joins these keys transitively (same bytes or same reviewed group)."""
    group = groups.get(item_id)
    if group is not None:
        return f"group:{group}"
    return f"blob:{blob_id}"


def item_ref(item) -> dict:
    return {"id": item.id, "label": item.label, "title": item.title}


class _UnionFind:
    def __init__(self):
        self.parent: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)


class OriginIndex:
    """Groups and candidates of one proceeding, loaded once per request."""

    def __init__(self, proceeding: Proceeding, sc=None):
        from caseorg_legal.arguments.sources import SourceScope

        self.proceeding = proceeding
        self.sc = sc or SourceScope(proceeding)
        self.groups = list(
            SourceOriginGroup.objects.filter(proceeding=proceeding).prefetch_related("members__evidence_item")
        )
        visible = self.sc.item_ids
        # Visible members only: a hidden member is never counted, listed or named.
        self.visible_members: dict[int, list[SourceOriginMember]] = {
            g.id: [m for m in g.members.all() if m.evidence_item_id in visible] for g in self.groups
        }
        self.reviewed_of: dict[int, int] = {}
        for g in sorted(self.groups, key=lambda g: g.id):
            if g.review_status == REVIEWED:
                for m in g.members.all():
                    self.reviewed_of.setdefault(m.evidence_item_id, g.id)
        self._candidates: list[dict] | None = None
        self.truncated = False

    @classmethod
    def for_request(cls, proceeding: Proceeding) -> "OriginIndex":
        """Cached on the proceeding instance (one request); writes call ``forget``."""
        index = getattr(proceeding, _CACHE_ATTR, None)
        if index is None:
            index = cls(proceeding)
            setattr(proceeding, _CACHE_ATTR, index)
        return index

    # ---------------------------------------------------------------- candidates

    def _cover(self, item_ids: set[int]) -> SourceOriginGroup | None:
        """The group covering a candidate: one with at least two of its visible items;
        a reviewed or independent group wins over a proposed one."""
        best = None
        for g in self.groups:
            members = {m.evidence_item_id for m in self.visible_members[g.id]}
            if len(members & item_ids) < 2:
                continue
            rank = 1 if g.review_status == PROPOSED else 0
            if best is None or (rank, g.id) < best[0]:
                best = ((rank, g.id), g)
        return best[1] if best else None

    def candidates(self) -> list[dict]:
        if self._candidates is None:
            self._candidates = self._build_candidates()
        return self._candidates

    def has_rule_candidate(self, key: str, refs: list[str]) -> bool:
        """Stored rule proposals carry item refs; verify the current relationship behind them."""
        expected = set(refs)
        return any(
            c["key"] == key and {f"item:{i['label']}" for i in c["items"]} == expected
            for c in self.candidates()
        )

    def _build_candidates(self) -> list[dict]:
        from caseorg_core.correspondence.models import ConversationLink
        from caseorg_core.correspondence.services.visibility import child_links
        from caseorg_core.documents.models import EvidenceItem

        pairs = self.sc.pairs
        versions = scope.all_visible_versions(self.proceeding)
        raw: list[tuple[str, str, list[int], dict]] = []  # (reason, key, item ids in order, extra)

        by_blob: dict[int, set[int]] = defaultdict(set)
        for item_id, blob_id in pairs:
            by_blob[blob_id].add(item_id)
        for blob_id, items in by_blob.items():
            if len(items) >= 2:
                raw.append(("identical_bytes", f"bytes:{blob_id}", sorted(items), {}))

        links = (
            child_links(self.proceeding).filter(parent_version__in=versions)
            .filter(Q(child_acquisition__isnull=True) | Q(
                child_acquisition__in=scope.visible_acquisitions(self.proceeding),
                child_acquisition__evidence_item_id=F("child_item_id"),
                child_acquisition__blob_id=F("child_version__blob_id"),
            ))
            .values_list("child_item_id", "parent_version__evidence_item_id")
            .order_by("child_item_id", "id")
        )
        parents: dict[int, set[int]] = defaultdict(set)
        for child, parent in links.iterator():
            if child != parent:
                parents[child].add(parent)
        for child, ps in parents.items():
            if len(ps) >= 2:
                raw.append(("repeated_attachment", f"family:{child}", [child, *sorted(ps)], {"child": child}))

        qs = (
            ConversationLink.objects.filter(
                type__in=[ConversationLink.Type.REPLY, ConversationLink.Type.FORWARD],
                source__native_version__in=versions,
                target__native_version__in=versions,
                source__native_version__evidence_item_id=F("source__correspondence__evidence_item_id"),
                target__native_version__evidence_item_id=F("target__correspondence__evidence_item_id"),
            )
            .exclude(basis=ConversationLink.Basis.HEURISTIC, confirmed=False)
            .values_list("source__native_version__evidence_item_id", "target__native_version__evidence_item_id",
                         "type")
            .order_by("id")
        )
        seen = set()
        for src, tgt, kind in qs.iterator():
            if src == tgt:
                continue
            key = (min(src, tgt), max(src, tgt))
            if key in seen:
                continue
            seen.add(key)
            raw.append(("quoted_message", f"quote:{key[0]}-{key[1]}", [src, tgt], {"kind": kind}))

        raw.sort(key=lambda r: (REASON_ORDER[r[0]], r[1]))
        if len(raw) > MAX_CANDIDATES:
            raw = raw[:MAX_CANDIDATES]
            self.truncated = True
        ids = {i for r in raw for i in r[2]}
        items = {i.id: i for i in EvidenceItem.objects.filter(id__in=ids)}
        out = []
        for reason, key, item_ids, extra in raw:
            refs = [items[i] for i in item_ids if i in items]
            if len(refs) < 2:
                continue
            group = self._cover(set(item_ids))
            labels = ", ".join(i.label for i in refs)
            if reason == "identical_bytes":
                message = (f"{labels} have identical bytes: counted as one origin. Every copy and use is kept "
                           "as it is.")
            elif reason == "repeated_attachment":
                child, others = refs[0], ", ".join(i.label for i in refs[1:])
                message = (f"{child.label} occurs as an attachment to {len(refs) - 1} messages ({others}). "
                           "Review whether those messages share an origin before counting them separately.")
            else:
                verb = "is a reply to" if extra.get("kind") == "reply" else "forwards"
                message = (f"{refs[0].label} {verb} {refs[1].label} (recorded message link); it may "
                           "quote it. Review whether they share an origin before counting them as independent.")
            out.append({
                "key": key,
                "reason": reason,
                "message": message,
                "counted_once": reason == "identical_bytes",
                "items": [item_ref(i) for i in refs],
                "group": group.local_id if group else None,
                "group_status": group.review_status if group else None,
            })
        return out

    # ---------------------------------------------------------------- unreviewed

    def unreviewed_units(self) -> list[tuple[str, set[int]]]:
        """(unit key, item ids) for each possible common origin still to review: candidates
        needing review that no reviewed/independent group covers, and proposed groups."""
        units: dict[str, set[int]] = {}
        for c in self.candidates():
            if c["counted_once"] or c["group_status"] in (REVIEWED, INDEPENDENT):
                continue
            unit = f"group:{c['group']}" if c["group"] else c["key"]
            units.setdefault(unit, set()).update(i["id"] for i in c["items"])
        for g in self.groups:
            if g.review_status == PROPOSED:
                units.setdefault(f"group:{g.local_id}", set()).update(
                    m.evidence_item_id for m in self.visible_members[g.id]
                )
        return sorted(units.items())


def forget(proceeding: Proceeding) -> None:
    """Drop the per-request index after a write."""
    if hasattr(proceeding, _CACHE_ATTR):
        delattr(proceeding, _CACHE_ATTR)


def candidates(proceeding: Proceeding) -> list[dict]:
    """``OriginCandidate`` rows for the proceeding (visible items only), stable keys, deterministic order."""
    return OriginIndex.for_request(proceeding).candidates()


def rule_candidate_key(suggestion: GraphSuggestion) -> str | None:
    if (suggestion.kind != GraphSuggestion.Kind.COMMON_ORIGIN or suggestion.origin != GraphSuggestion.Origin.RULE
            or suggestion.rule != "origin_candidates"):
        return None
    return suggestion.idempotency_key.removeprefix(RULE_PREFIX)


def _row(obj) -> tuple[int, int, str | None]:
    """(item id, blob id, direction) of an evidence use or a bare anchor."""
    if hasattr(obj, "direction"):  # an EvidenceUse
        anchor = obj.anchor if obj.anchor_id else None
        if anchor is not None:
            return anchor.version.evidence_item_id, anchor.version.blob_id, obj.direction
        return obj.evidence_item_id, obj.acquisition.blob_id, obj.direction
    return obj.version.evidence_item_id, obj.version.blob_id, None


def count_sources(proceeding: Proceeding, *, uses=(), anchors=(), index: OriginIndex | None = None) -> dict:
    """``SourceCounts`` for the given visible evidence uses and bare anchors (model objects).

    occurrences = uses + anchors (every copy); items = distinct evidence items; origins = distinct
    origins (same bytes / same reviewed group, joined transitively); supporting / challenging
    origins by use direction (anchors have none and count only in ``origins``);
    unreviewed_candidates = possible common origins touching these items not yet reviewed.
    """
    rows = [_row(u) for u in uses] + [_row(a) for a in anchors]
    if not rows:
        return {"occurrences": 0, "items": 0, "origins": 0, "supporting_origins": 0, "challenging_origins": 0,
                "unreviewed_candidates": 0}
    index = index or OriginIndex.for_request(proceeding)
    uf = _UnionFind()
    for item_id, blob_id, _ in rows:
        uf.union(f"item:{item_id}", origin_key(item_id, blob_id, {}))
        group = index.reviewed_of.get(item_id)
        if group is not None:
            uf.union(f"item:{item_id}", origin_key(item_id, blob_id, index.reviewed_of))

    def origins(selected) -> int:
        return len({uf.find(f"item:{item_id}") for item_id, _, _ in selected})

    item_ids = {r[0] for r in rows}
    return {
        "occurrences": len(rows),
        "items": len(item_ids),
        "origins": origins(rows),
        "supporting_origins": origins([r for r in rows if r[2] == "supports"]),
        "challenging_origins": origins([r for r in rows if r[2] == "contradicts"]),
        "unreviewed_candidates": sum(1 for _, ids in index.unreviewed_units() if ids & item_ids),
    }


def origins_count(uses) -> int:
    """Distinct origins of evidence uses of ONE proceeding (the matrix's per-direction count).

    Loads only the reviewed group memberships of the cited items (one query, and only when
    two or more items are cited)."""
    uses = list(uses)
    rows = [_row(u) for u in uses]
    item_ids = {r[0] for r in rows}
    reviewed: dict[int, int] = {}
    if len(item_ids) >= 2:
        pid = uses[0].proceeding_id
        for item_id, group_id in (
            SourceOriginMember.objects.filter(
                group__proceeding_id=pid, group__review_status=REVIEWED, evidence_item_id__in=item_ids
            ).order_by("group_id").values_list("evidence_item_id", "group_id")
        ):
            reviewed.setdefault(item_id, group_id)
    uf = _UnionFind()
    for item_id, blob_id, _ in rows:
        uf.union(f"item:{item_id}", f"blob:{blob_id}")
        if item_id in reviewed:
            uf.union(f"item:{item_id}", f"group:{reviewed[item_id]}")
    return len({uf.find(f"item:{r[0]}") for r in rows})
