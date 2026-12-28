"""What the review screen shows for each passage: the old words, where they may be now, and the marks on the page."""

from __future__ import annotations

from caseorg_core.extraction.models import ExtractionRun, SourceBlock

from . import anchor_match, anchor_proposals
from .anchor_match import Reading
from .models import Anchor
from .services import Segment, rects_for_range

MAX_EXCERPT_CHARS = 600

# anchor_match status -> the word the API has always used, plus the newer ones.
STATUS = {
    anchor_match.SAME: "exact_match",
    anchor_match.MOVED: "exact_match",
    anchor_match.SEVERAL: "several_matches",
    anchor_match.ELSEWHERE: "found_elsewhere",
    anchor_match.CHANGED: "text_changed",
}


def run_summary(run: ExtractionRun | None) -> dict | None:
    return {"id": run.id, "generation": run.generation, "profile": run.profile} if run else None


def _around(text: str, start: int, end: int) -> str:
    if len(text) <= MAX_EXCERPT_CHARS:
        return text
    if end - start >= MAX_EXCERPT_CHARS:
        return text[start:start + MAX_EXCERPT_CHARS]
    lo = max(0, start - (MAX_EXCERPT_CHARS - (end - start)) // 2)
    hi = min(len(text), lo + MAX_EXCERPT_CHARS)
    return text[max(0, hi - MAX_EXCERPT_CHARS):hi]


def _block(reading: Reading, seg: Segment) -> SourceBlock | None:
    return reading.pages.get(seg.page) if seg.page is not None else reading.by_key.get(seg.block or "")


def _here(reading: Reading, anchor: Anchor) -> SourceBlock | None:
    """The new text of the page or section the passage was taken from."""
    if anchor.page_start is not None:
        return reading.pages.get(anchor.page_start)
    return reading.by_key.get((anchor.segments or [{}])[0].get("block_key") or "")


def _candidate(reading: Reading, segments: list[Segment], words: dict[int, SourceBlock], *, near: bool) -> dict:
    text, marks = [], []
    for seg in segments:
        block = _block(reading, seg)
        text.append(block.text[seg.start:seg.end])
        if seg.page is not None:
            if block.pk not in words:  # word boxes are large: read them only for pages that are shown
                words[block.pk] = SourceBlock.objects.only("text", "words").get(pk=block.pk)
            marks.append({"page": seg.page, "rects": rects_for_range(words[block.pk], seg.start, seg.end)})
    return {
        "segments": [{"page": s.page, "block": s.block, "start": s.start, "end": s.end} for s in segments],
        "text": "\n".join(text),
        "marks": marks,
        "near": near,
    }


def describe(anchors: list[Anchor], run: ExtractionRun) -> list[dict]:
    if not anchors:
        return []
    new, old, words = Reading(run), {}, {}

    def old_reading(anchor):
        if anchor.run_id not in old:
            old[anchor.run_id] = Reading(anchor.run)
        return old[anchor.run_id]

    return [_describe(anchor, run, new, old_reading, words) for anchor in anchors]


def _describe(anchor: Anchor, run: ExtractionRun, new: Reading, old_reading, words) -> dict:
    status, suggested, candidates, first = "region_or_non_text", None, [], None
    same_area = False
    if anchor.kind == Anchor.Kind.TEXT:
        parts = anchor_match.parts_of(anchor)
        match = anchor_match.compare(anchor, new, lambda: old_reading(anchor), parts=parts)
        status, options, near = STATUS[match.status], match.candidates, False
        if match.status == anchor_match.CHANGED and (proposal := anchor_proposals.propose(anchor, parts, new)):
            options, near = [proposal], True
        candidates = [_candidate(new, segments, words, near=near) for segments in options]
        if match.follows:
            suggested = candidates[0]["segments"]
        first = options[0][0] if options else None
    elif anchor.kind == Anchor.Kind.REGION:
        same_area = anchor.page_start in new.pages
    block = _block(new, first) if first else _here(new, anchor)
    excerpt = "" if block is None else (
        _around(block.text, first.start, first.end) if first else block.text[:MAX_EXCERPT_CHARS])
    return {
        "anchor_id": anchor.id,
        "kind": anchor.kind,
        "status": status,
        "old_version": anchor.version.number,
        "old_run": run_summary(anchor.run),
        "old_quote": anchor.quote or anchor.description,
        "old_marks": [{"page": s["page"], "rects": s.get("rects") or []}
                      for s in anchor.segments or [] if s.get("page")],
        "page_start": anchor.page_start,
        "page_end": anchor.page_end,
        "suggested_segments": suggested,
        "candidates": candidates,
        "same_area": same_area,
        "new_page_text_excerpt": excerpt,
    }
