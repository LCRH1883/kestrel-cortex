"""Find a passage's exact words in another reading of its document.

Only the same words count: the same characters, with each run of spaces and line breaks treated alike. The rest of a
word the passage starts or ends in has to be the same too, so "paid 100" is not found in "paid 1000", nor "1,000" in
"1,000,000". Nothing here is approximate; near matches are proposals for a person (``anchor_proposals``).

``compare`` says what became of a passage:

- SAME: the words stand where they stood;
- MOVED: the words are there once, and stood once in the old reading, so there is no doubt which they are;
- SEVERAL: the words are there, but more than one place fits;
- ELSEWHERE: the file is the same and its pages are fixed, but the words are now only on another page. That is
  another passage, however alike;
- CHANGED: the words are not there.

Only SAME and MOVED may be followed without asking.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import islice, product

from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.models import ExtractionRun, SourceBlock

from .models import Anchor
from .services import Segment

SAME, MOVED, SEVERAL, ELSEWHERE, CHANGED = "same", "moved", "several", "elsewhere", "changed"
FOLLOWS = (SAME, MOVED)
MAX_CANDIDATES = 5
# A page of these is the same sheet in every reading of the same bytes. A Word file's pages come from a rendering.
FIXED_PAGES = (DocumentVersion.Kind.PDF, DocumentVersion.Kind.IMAGE)

_SPACES = re.compile(r"\s+")
_QUOTES = "\"'“”‘’«»‹›「」『』《》〈〉"
_SOFT = _QUOTES + ".,;:!?…·、。，！？；："
_WORD_REACH = 60

Spot = tuple[SourceBlock, int, int]


def squash(text: str) -> tuple[str, list[int]]:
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
    """Code-point ranges of ``needle`` in ``text``, any run of whitespace matching any other."""
    return _occurrences(text, _SPACES.sub(" ", text), needle)


def _occurrences(text: str, flat: str, needle: str) -> list[tuple[int, int]]:
    want = _SPACES.sub(" ", needle).strip()
    if not want:
        return []
    i = flat.find(want)
    if i == -1:
        return []
    where = squash(text)[1]
    found = []
    while i != -1:
        found.append((where[i], where[i + len(want) - 1] + 1))
        i = flat.find(want, i + 1)
    return found


def word_edges(text: str, start: int, end: int) -> tuple[str, str]:
    """What the words at both ends of ``text[start:end]`` have outside it, without plain punctuation."""
    before = text[max(0, start - _WORD_REACH):start]
    after = text[end:end + _WORD_REACH]
    head = "" if not before or before[-1].isspace() else before.split()[-1]
    tail = "" if not after or after[0].isspace() else after.split()[0]
    # ".50" and "0.50" are different amounts: before a number only quotation marks are plain.
    head = head.lstrip(_QUOTES if text[start:start + 1].isdigit() else _SOFT)
    return head, tail.rstrip(_SOFT)


@dataclass(frozen=True)
class Part:
    """One stored segment of a passage, with the block it was taken from."""

    block: SourceBlock
    start: int
    end: int

    @property
    def text(self) -> str:
        return self.block.text[self.start:self.end]

    @property
    def edges(self) -> tuple[str, str]:
        return word_edges(self.block.text, self.start, self.end)


def place(block: SourceBlock) -> int:
    return block.page if block.page is not None else block.order


def parts_of(anchor: Anchor, blocks: dict[int, SourceBlock] | None = None) -> list[Part] | None:
    """The passage as stored, or None when its text cannot be read back exactly."""
    segments = anchor.segments or []
    if blocks is None:
        ids = [s.get("block_id") for s in segments if s.get("block_id")]
        blocks = SourceBlock.objects.defer("words", "search_text").in_bulk(ids)
    parts = []
    for seg in segments:
        block, start, end = blocks.get(seg.get("block_id")), seg.get("start"), seg.get("end")
        if block is None or not isinstance(start, int) or not isinstance(end, int):
            return None
        parts.append(Part(block, start, end))
    if not parts or "\n".join(p.text for p in parts) != anchor.quote:
        return None
    if len({p.block.page is None for p in parts}) != 1:
        return None
    return parts


class Reading:
    """The text of one run, prepared once for looking up many passages."""

    def __init__(self, run: ExtractionRun):
        self.run = run
        self.pages: dict[int, SourceBlock] = {}
        self.sections: dict[int, SourceBlock] = {}
        for block in run.blocks.defer("words", "search_text").order_by("order"):
            if block.page is not None:
                self.pages.setdefault(block.page, block)
            elif block.block_key:
                self.sections[block.order] = block
        self.by_key = {b.block_key: b for b in self.sections.values()}
        self._flat: dict[int, str] = {}

    def pool(self, by_section: bool) -> dict[int, SourceBlock]:
        return self.sections if by_section else self.pages

    def at(self, block: SourceBlock) -> SourceBlock | None:
        """This reading's block for the same page or section as ``block``."""
        return self.pages.get(block.page) if block.page is not None else self.by_key.get(block.block_key)

    def spots(self, block: SourceBlock | None, part: Part) -> list[Spot]:
        if block is None:
            return []
        flat = self._flat.get(block.pk)
        if flat is None:
            flat = self._flat[block.pk] = _SPACES.sub(" ", block.text)
        return [(block, a, b) for a, b in _occurrences(block.text, flat, part.text)
                if word_edges(block.text, a, b) == part.edges]

    def find(self, parts: list[Part], *, only: int | None = None, limit: int = 2) -> list[list[Spot]]:
        """Up to ``limit`` places holding every part, each as far from the first as it was."""
        pool = self.pool(parts[0].block.page is None)
        origin = place(parts[0].block)
        found: list[list[Spot]] = []
        for at, block in pool.items():
            if only is not None and at != only:
                continue
            choices = [self.spots(block, parts[0])]
            for part in parts[1:]:
                if not choices[-1]:
                    break
                choices.append(self.spots(pool.get(at + place(part.block) - origin), part))
            if all(choices):
                found += [list(c) for c in islice(product(*choices), limit - len(found))]
            if len(found) >= limit:
                break
        return found


@dataclass
class Match:
    status: str
    segments: list[Segment] | None = None  # set only when the words may be followed
    candidates: list[list[Segment]] = field(default_factory=list)

    @property
    def follows(self) -> bool:
        return self.status in FOLLOWS


def _segments(spots: list[Spot]) -> list[Segment]:
    return [Segment(page=b.page, start=s, end=e) if b.page is not None else Segment(start=s, end=e, block=b.block_key)
            for b, s, e in spots]


def compare(anchor: Anchor, new: Reading, old: Callable[[], Reading], *, parts: list[Part] | None = None) -> Match:
    """What became of ``anchor`` in ``new``. ``old`` gives the reading it was made on (read only when needed)."""
    parts = parts if parts is not None else parts_of(anchor)
    if not parts:
        return Match(CHANGED)
    same_file = anchor.version_id == new.run.version_id
    if same_file:
        there = [new.at(p.block) for p in parts]
        if all(b is not None and b.text == p.block.text for b, p in zip(there, parts)):
            segments = _segments([(b, p.start, p.end) for b, p in zip(there, parts)])
            return Match(SAME, segments, [segments])
    fixed = same_file and parts[0].block.page is not None and anchor.version.kind in FIXED_PAGES
    only = parts[0].block.page if fixed else None
    here = [_segments(s) for s in new.find(parts, only=only, limit=MAX_CANDIDATES)]
    if len(here) == 1 and len(old().find(parts, only=only)) == 1:
        stayed = same_file and all(
            (s.page, s.block, s.start, s.end)
            == (p.block.page, p.block.block_key if p.block.page is None else None, p.start, p.end)
            for s, p in zip(here[0], parts)
        )
        return Match(SAME if stayed else MOVED, here[0], here)
    if here:
        return Match(SEVERAL, None, here)
    if fixed:
        elsewhere = [_segments(s) for s in new.find(parts, limit=MAX_CANDIDATES)]
        if elsewhere:
            return Match(ELSEWHERE, None, elsewhere)
    return Match(CHANGED)


def same_passage(source: Anchor, target: Anchor) -> bool:
    """Does a working record still cite the authorized passage from its immutable review?

    Row IDs and review logs are local to a replica. For a new reading of the same
    version require the exact destination that the normal recheck would follow.
    The caller checks access to the original source before using this comparison.
    """
    if source.pk == target.pk:
        return True
    if (source.version_id != target.version_id or not source.run_id or not target.run_id
            or target.run_id == source.run_id or target.run.generation <= source.run.generation
            or target.run.status != ExtractionRun.Status.READY
            or target.run.version_id != source.version_id or source.run.version_id != source.version_id
            or source.kind != Anchor.Kind.TEXT or target.kind != Anchor.Kind.TEXT):
        return False
    from .services import verify_anchor

    if any(verify_anchor(a)["status"] != "resolved" for a in (source, target)):
        return False
    before, after = parts_of(source), parts_of(target)
    if not before or not after or len(before) != len(after):
        return False
    wanted = _segments([(p.block, p.start, p.end) for p in after])
    # Most re-reads keep the whole block unchanged. Avoid loading two full files for those.
    if (wanted == _segments([(p.block, p.start, p.end) for p in before])
            and all(a.block.text == b.block.text for a, b in zip(before, after))):
        return True
    match = compare(source, Reading(target.run), lambda: Reading(source.run), parts=before)
    return match.follows and match.segments == wanted
