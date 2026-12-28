"""How each paragraph of a pleading moved from version to version, worked out from the records and never stored.

A comparison someone confirmed is used as it stands. Where nobody has compared two versions, the same text rules the
comparison screen proposes with are used, and those steps are marked ``checked: False``.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from .models import DocumentFamily, DocumentFamilyVersion, ParagraphAnchor, ParagraphMapping
from .services import _normalize_para_text, _text_similarity, match_paragraphs

Kind = ParagraphMapping.Kind
SAME_WORDING = frozenset({Kind.UNCHANGED, Kind.RENUMBERED})
PUT_BACK = "put_back"
PUT_BACK_SIMILAR = 0.75  # a removed paragraph put back with small changes

STATE_LABELS = {
    "unchanged": "Unchanged", "renumbered": "Renumbered", "changed": "Reworded", "split": "Split",
    "merged": "Joined with another paragraph", "removed": "Taken out", PUT_BACK: "Taken out, then put back",
    "uncertain": "Unclear", "not_available": "Can't be shown in this case", "added": "Added",
}


@dataclass(frozen=True)
class Step:
    hop: int
    kind: str
    old: ParagraphAnchor
    new: ParagraphAnchor | None
    from_version: DocumentFamilyVersion
    to_version: DocumentFamilyVersion
    checked: bool


class Lineage:
    """The steps between consecutive versions of one document, walked forwards or backwards from a paragraph."""

    def __init__(self, family: DocumentFamily, versions, paragraphs: dict[int, list], stops=()):
        """``versions`` in the order they took effect; ``stops`` are IDs of versions that must not be skipped."""
        self.out, self.into = defaultdict(list), defaultdict(list)
        self._known = {p.id: p for v in versions for p in paragraphs.get(v.id, ())}
        self._lost: dict[int, ParagraphAnchor] = {}
        self._confirmed = defaultdict(list)
        ids = [v.id for v in versions]
        for row in ParagraphMapping.objects.filter(
            family=family, status=ParagraphMapping.Status.CONFIRMED, from_version_id__in=ids, to_version_id__in=ids,
        ).order_by("id"):
            self._confirmed[(row.from_version_id, row.to_version_id)].append(row)
        for hop, (old, new) in enumerate(self._hops(versions, set(stops))):
            self._step(hop, family, old, new, paragraphs.get(old.id, []), paragraphs.get(new.id, []))

    def _hops(self, versions, stops):
        """Neighbouring versions, except where people compared only versions further apart."""
        i, last = 0, len(versions) - 1
        while i < last:
            end = next((k for k in range(i + 1, last) if versions[k].id in stops), last)
            j = next((k for k in range(i + 1, end + 1) if (versions[i].id, versions[k].id) in self._confirmed), i + 1)
            yield versions[i], versions[j]
            i = j

    def _step(self, hop, family, old_version, new_version, olds, news) -> None:
        confirmed = self._confirmed[(old_version.id, new_version.id)]
        done_old, done_new = {r.old_paragraph_id for r in confirmed}, {r.new_paragraph_id for r in confirmed}
        worked_out = match_paragraphs(
            family, old_version, new_version,
            [p for p in olds if p.id not in done_old], [p for p in news if p.id not in done_new],
        )
        added, taken_out = [], []
        for rows, checked in ((confirmed, True), (worked_out, False)):
            for row in rows:
                old, new = self._known.get(row.old_paragraph_id), self._known.get(row.new_paragraph_id)
                if row.old_paragraph_id is None:
                    if new is not None:
                        added.append(new)
                    continue
                if old is None:
                    continue
                kind = row.kind if new is not None or row.new_paragraph_id is None else "not_available"
                self._add(Step(hop, kind, old, new, old_version, new_version, checked))
                if row.new_paragraph_id is None:
                    taken_out.append(old)
        for new in added:
            self._put_back(hop, new, new_version)
        for old in taken_out:
            self._lost[old.id] = old

    def _add(self, step: Step) -> None:
        self.out[step.old.id].append(step)
        if step.new is not None:
            self.into[step.new.id].append(step)

    def _put_back(self, hop, new, new_version) -> None:
        """Link an added paragraph to the one taken out of an earlier version that it repeats, if there is one."""
        norm = _normalize_para_text(new)
        if not norm or new.kind != ParagraphAnchor.Kind.PARAGRAPH:
            return
        best, best_score = None, PUT_BACK_SIMILAR
        for old in self._lost.values():
            if old.kind != new.kind:
                continue
            theirs = _normalize_para_text(old)
            score = 2.0 if theirs == norm else _text_similarity(theirs, norm)
            if score >= best_score:  # the most recently removed wins a tie
                best, best_score = old, score
        if best is not None:
            del self._lost[best.id]
            self._add(Step(hop, PUT_BACK, best, new, best.family_version, new_version, False))

    def forward(self, paragraph: ParagraphAnchor, target_id: int) -> tuple[list[Step], list[ParagraphAnchor]]:
        """(every step after this paragraph, the paragraphs it is now in the target version)."""
        steps, now, queue, seen = [], {}, [paragraph], {paragraph.id}
        while queue:
            at = queue.pop(0)
            if at.family_version_id == target_id:
                now[at.id] = at
                continue
            for step in self.out[at.id]:
                steps.append(step)
                if step.new is not None and step.new.id not in seen:
                    seen.add(step.new.id)
                    queue.append(step.new)
        return sorted(steps, key=lambda s: s.hop), sorted(now.values(), key=lambda p: (p.order, p.id))

    def backward(self, paragraph: ParagraphAnchor) -> list[Step]:
        """Every step that led to this paragraph, oldest first."""
        steps, queue, seen = [], [paragraph], {paragraph.id}
        while queue:
            for step in self.into[queue.pop(0).id]:
                steps.append(step)
                if step.old.id not in seen:
                    seen.add(step.old.id)
                    queue.append(step.old)
        return sorted(steps, key=lambda s: s.hop)


def state_of(paragraph: ParagraphAnchor, steps: list[Step], now: list[ParagraphAnchor]) -> str:
    """One word for what became of a paragraph; the steps say how."""
    kinds = {s.kind for s in steps}
    if not now:
        return "not_available" if "not_available" in kinds else "removed"
    for kind in (PUT_BACK, Kind.SPLIT, Kind.MERGED, Kind.UNCERTAIN):
        if kind in kinds:
            return str(kind)
    if len(now) > 1:
        return "split"
    if _normalize_para_text(paragraph) != _normalize_para_text(now[0]):
        return "changed"
    return "unchanged" if (paragraph.part, paragraph.label) == (now[0].part, now[0].label) else "renumbered"


def follow_confirmed(paragraph_ids, operative_ids) -> dict[int, tuple[str, list[int]]]:
    """{paragraph id: (state, its paragraphs in the version in force)} using confirmed comparisons only.

    The state is "same" when the wording never changed on the way, "not_compared" when nobody has confirmed a
    comparison that reaches the version in force, and otherwise what happened to the paragraph.
    """
    operative_ids = set(operative_ids)
    edges, wanted, fetched = defaultdict(list), set(paragraph_ids), set()
    while wanted - fetched:
        batch = wanted - fetched
        fetched |= batch
        for old, new, kind, to_version in ParagraphMapping.objects.filter(
            old_paragraph_id__in=batch, status=ParagraphMapping.Status.CONFIRMED,
        ).order_by("id").values_list("old_paragraph_id", "new_paragraph_id", "kind", "to_version_id"):
            edges[old].append((new, kind, to_version))
            if new is not None and to_version not in operative_ids:
                wanted.add(new)
    out = {}
    for start in set(paragraph_ids):
        now, same, kinds, removed = {}, set(), set(), False
        queue, seen = [(start, True)], set()
        while queue:
            at, kept = queue.pop(0)
            if (at, kept) in seen:
                continue
            seen.add((at, kept))
            for new, kind, to_version in edges[at]:
                kinds.add(kind)
                if new is None:
                    removed = True
                    continue
                still = kept and kind in SAME_WORDING
                if to_version in operative_ids:
                    now[new] = True
                    if still:
                        same.add(new)
                else:
                    queue.append((new, still))
        if len(now) == 1 and same:
            state = "same"
        elif now:
            state = next((str(k) for k in (Kind.SPLIT, Kind.MERGED, Kind.UNCERTAIN) if k in kinds), "changed")
        else:
            state = "removed" if removed else "not_compared"
        out[start] = (state, list(now))
    return out
