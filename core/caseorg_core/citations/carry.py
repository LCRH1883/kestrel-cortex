"""Carry passages forward when an item's file is replaced.

A replaced file is a new ``DocumentVersion`` whose ``parent`` is the version it replaces. When the new version's text
is ready, every passage on an earlier version that something still uses (a note, a tag, an evidence link…) is looked up in the new
text:

- **found**: a new Anchor pins the same text in the new version, and the records that used the old passage are moved
  onto it. The old Anchor itself never changes, so the earlier version still opens and shows what was cited.
- **not found** (or a picture area, which has no text to match): nothing moves; the passage stays on the earlier
  version and is flagged, so a person can check it.

Each outcome is one ``AnchorCarry`` row; running again for the same version does nothing new. Matching is exact text,
falling back to the same text with runs of spaces and line breaks treated alike; ``prefix``/``suffix`` and the page
break ties. Nothing is ever matched approximately.

Other apps register the records they keep on passages (from AppConfig.ready())::

    from caseorg_core.citations import carry
    carry.register("my_kind", in_use=fn(anchor_ids) -> set[int], move=fn(old, new, version) -> int)
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass

from django.db import transaction

from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.models import ExtractionRun, SourceBlock

from .models import Anchor, AnchorCarry, AnchorTag, SourceComment
from .services import AnchorError, Segment, create_text_anchor, current_run

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Mover:
    in_use: Callable[[set[int]], set[int]]
    move: Callable[[Anchor, Anchor, DocumentVersion], int]


_REGISTRY: dict[str, Mover] = {}


def register(name: str, *, in_use, move) -> None:
    """Register (or replace) the records called ``name`` that point at passages."""
    _REGISTRY[name] = Mover(in_use=in_use, move=move)


def unregister(name: str) -> None:
    _REGISTRY.pop(name, None)


# ------------------------------------------------------------------ text matching


def _squash(text: str) -> tuple[str, list[int]]:
    """``text`` with each run of whitespace as one space, and where each kept character came from."""
    out, where, gap = [], [], False
    for i, ch in enumerate(text):
        if ch.isspace():
            if not gap:
                out.append(" ")
                where.append(i)
            gap = True
        else:
            out.append(ch)
            where.append(i)
            gap = False
    return "".join(out), where


def occurrences(text: str, needle: str) -> list[tuple[int, int]]:
    """Code-point ranges of ``needle`` in ``text``: exact matches, else whitespace-insensitive ones."""
    if not needle:
        return []
    found, i = [], text.find(needle)
    while i != -1:
        found.append((i, i + len(needle)))
        i = text.find(needle, i + 1)
    if found:
        return found
    squashed, where = _squash(text)
    want = _squash(needle.strip())[0]
    if not want.strip():
        return []
    i = squashed.find(want)
    while i != -1:
        found.append((where[i], where[i + len(want) - 1] + 1))
        i = squashed.find(want, i + 1)
    return found


def _ends_with(text: str, tail: str) -> bool:
    a, b = _squash(text)[0].rstrip(), _squash(tail)[0].rstrip()
    return bool(b) and a.endswith(b[-24:])


def _starts_with(text: str, head: str) -> bool:
    a, b = _squash(text)[0].lstrip(), _squash(head)[0].lstrip()
    return bool(b) and a.startswith(b[:24])


def _old_parts(anchor: Anchor) -> list[tuple[dict, str]] | None:
    """Each segment of ``anchor`` with the exact text it covers, or None when that text cannot be read back."""
    segs = anchor.segments or []
    blocks = SourceBlock.objects.in_bulk([s.get("block_id") for s in segs if s.get("block_id")])
    parts = []
    for seg in segs:
        block = blocks.get(seg.get("block_id"))
        start, end = seg.get("start"), seg.get("end")
        if block is None or not isinstance(start, int) or not isinstance(end, int):
            return None
        parts.append((seg, block.text[start:end]))
    if not parts:
        return None
    if "\n".join(t for _, t in parts) != anchor.quote:
        return None
    return parts


def find(anchor: Anchor, blocks: list[SourceBlock]) -> list[Segment] | None:
    """Where ``anchor``'s text is in ``blocks`` (one run, in reading order), as segments; None if it is not there."""
    parts = _old_parts(anchor)
    if parts is None:
        return None
    by_section = any(seg.get("block_key") and seg.get("page") is None for seg, _ in parts)
    pool = [b for b in blocks if (b.page is None) == by_section]
    chosen: list[Segment] = []
    after = -1  # block order the next segment must come after
    last_page = None
    for n, (seg, text) in enumerate(parts):
        best, best_score = None, None
        for block in pool:
            if block.order <= after or (not by_section and last_page is not None and block.page <= last_page):
                continue
            for start, end in occurrences(block.text, text):
                score = 0
                if n == 0 and anchor.prefix and _ends_with(block.text[:start], anchor.prefix):
                    score += 4
                if n == len(parts) - 1 and anchor.suffix and _starts_with(block.text[end:], anchor.suffix):
                    score += 4
                if not by_section and seg.get("page") is not None:
                    score -= min(abs(block.page - seg["page"]), 3)
                if best_score is None or score > best_score:
                    best, best_score = (block, start, end), score
        if best is None:
            return None
        block, start, end = best
        chosen.append(Segment(page=None, start=start, end=end, block=block.block_key) if by_section
                      else Segment(page=block.page, start=start, end=end))
        after, last_page = block.order, block.page
    return chosen


# ------------------------------------------------------------------ carrying


def _used(anchor_ids: set[int]) -> set[int]:
    used: set[int] = set()
    for name, mover in list(_REGISTRY.items()):
        try:
            used |= set(mover.in_use(set(anchor_ids)))
        except Exception:  # noqa: BLE001 - one app's records must not stop the others moving
            log.exception("carry: %s could not say which passages it uses", name)
    return used


def forward(version: DocumentVersion, user=None) -> dict:
    """Carry the parent version's passages onto ``version``. Returns {"moved": n, "flagged": n}.
    Does nothing until ``version`` has finished text, or when it has no parent."""
    if not version.parent_id:
        return {"moved": 0, "flagged": 0}
    run = current_run(version)
    if run is None:
        return {"moved": 0, "flagged": 0}
    # Passages still in use on any earlier version: one left behind by an earlier replacement gets another try.
    old = (
        Anchor.objects.filter(version__evidence_item_id=version.evidence_item_id, version__number__lt=version.number)
        .exclude(carries__version=version)
        .order_by("id")
    )
    old_by_id = {a.id: a for a in old}
    wanted = _used(set(old_by_id))
    blocks = list(run.blocks.order_by("order"))
    moved = flagged = 0
    for anchor_id in sorted(wanted):
        anchor = old_by_id[anchor_id]
        try:
            with transaction.atomic():
                if AnchorCarry.objects.select_for_update().filter(old_anchor=anchor, version=version).exists():
                    continue
                done = _carry_one(anchor, version, run, blocks, user or anchor.created_by)
        except Exception:  # noqa: BLE001 - leave this passage where it is; the next run tries again
            log.exception("carry: anchor %s onto %s failed", anchor.id, version)
            continue
        if done.status == AnchorCarry.Status.MOVED:
            moved += 1
        else:
            flagged += 1
    if moved or flagged:
        from caseorg_core import audit
        from caseorg_core.audit import actions

        audit.record(user, actions.EVIDENCE_PASSAGES_CARRIED, target=version.evidence_item,
                     detail={"version": version.number, "moved": moved, "flagged": flagged},
                     actor_label="" if user else "System")
    return {"moved": moved, "flagged": flagged}


def _carry_one(anchor: Anchor, version: DocumentVersion, run: ExtractionRun, blocks, user) -> AnchorCarry:
    if anchor.kind != Anchor.Kind.TEXT:
        return AnchorCarry.objects.create(old_anchor=anchor, version=version, status=AnchorCarry.Status.REGION)
    segments = find(anchor, blocks)
    new = None
    if segments is not None:
        try:
            new = create_text_anchor(version=version, segments=segments, user=user, run=run)
        except AnchorError:
            new = None
    if new is None:
        return AnchorCarry.objects.create(old_anchor=anchor, version=version, status=AnchorCarry.Status.NOT_FOUND)
    counts = {}
    for name, mover in list(_REGISTRY.items()):
        n = mover.move(anchor, new, version)
        if n:
            counts[name] = n
    return AnchorCarry.objects.create(
        old_anchor=anchor, version=version, new_anchor=new, status=AnchorCarry.Status.MOVED, moved=counts,
    )


def summaries(proceeding, versions) -> dict[int, dict]:
    """Count and quote only carries whose source and replacement are both visible here."""
    targets = [v.pk for v in versions if v.parent_id]
    if not targets or proceeding is None:
        return {}
    visible = scope.all_visible_versions(proceeding)
    carries = AnchorCarry.objects.filter(
        version_id__in=targets, version__in=visible, old_anchor__version__in=visible,
    ).select_related("old_anchor__version").order_by("id")
    grouped = defaultdict(list)
    for row in carries:
        grouped[row.version_id].append(row)
    return {pk: _summary(rows) for pk, rows in grouped.items()}


def summary(proceeding, version: DocumentVersion) -> dict | None:
    return summaries(proceeding, [version]).get(version.pk)


def _summary(rows) -> dict:
    return {
        "moved": sum(1 for r in rows if r.status == AnchorCarry.Status.MOVED),
        "left": [
            {
                "anchor_id": r.old_anchor_id,
                "version": r.old_anchor.version.number,
                "page": r.old_anchor.page_start,
                "status": r.status,
                "quote": (r.old_anchor.quote or r.old_anchor.description)[:160],
            }
            for r in rows
            if r.status != AnchorCarry.Status.MOVED
        ],
    }


# ------------------------------------------------------------------ this app's own records


def _comments_in_use(ids: set[int]) -> set[int]:
    return set(SourceComment.objects.filter(anchor_id__in=ids).values_list("anchor_id", flat=True))


def _move_comments(old: Anchor, new: Anchor, version) -> int:
    return SourceComment.objects.filter(anchor=old).update(anchor=new)


def _tags_in_use(ids: set[int]) -> set[int]:
    return set(AnchorTag.objects.filter(anchor_id__in=ids).values_list("anchor_id", flat=True))


def _move_tags(old: Anchor, new: Anchor, version) -> int:
    return AnchorTag.objects.filter(anchor=old).update(anchor=new)


register("comments", in_use=_comments_in_use, move=_move_comments)
register("tags", in_use=_tags_in_use, move=_move_tags)
