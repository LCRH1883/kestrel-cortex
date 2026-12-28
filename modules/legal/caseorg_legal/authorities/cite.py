"""Cite a paragraph, or a page of the law report, from the decision's own text: passage, pinpoint and use in one go.

The browser says which paragraph it means and which reading it was looking at. The server reads the paragraphs again
and takes the passage from there, so the number and the saved words always belong together. A number the app is not
sure of is taken only when the person typed it.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations import quote_compare
from caseorg_core.citations.services import (
    AnchorError, Segment, create_text_anchor, current_run, utf16_to_codepoints,
)
from caseorg_core.documents.models import DocumentVersion

from . import services
from .decision_text import PIN_NUMBER, key_of, open_copy, pieces_of, reading_of
from .models import Authority, AuthorityPinpoint, PinpointUse
from .paragraphs import READ, Paragraph, Span
from .services import AuthorityError

READ_AGAIN = "This copy was read again. Reload and choose the paragraph again."
NOT_SURE = "The app is not sure of this paragraph number. Look at the copy and type the number."


@dataclass(frozen=True)
class Passage:
    version: DocumentVersion
    run: object
    segments: list[Segment]
    text: str


def passage(authority: Authority, proceeding: Proceeding, user, data: dict, *, by_place: bool = False) -> Passage:
    """The words a request points at. ``by_place``: go by the paragraph pressed, whatever number is in the form."""
    item, versions = open_copy(authority, proceeding, user, data["version"])
    if item is None:
        raise AuthorityError(f"The copy is not available in {proceeding.code}.", 404)
    run = current_run(versions[0])
    if run is None or run.id != data["run_id"]:
        raise AuthorityError(READ_AGAIN, 409)
    reading, _, blocks = reading_of(run)
    pieces = pieces_of(reading, blocks)
    if data["kind"] == AuthorityPinpoint.Kind.PARA and not by_place:
        chosen = _by_number(pieces, data)
    else:
        chosen = _by_key(pieces, data)
    spans = [list(p.parts) for p in chosen]
    if data.get("words"):
        spans = _clip(spans, data["words"], blocks)
    text = "\n\n".join("\n".join(blocks[s.block].text[s.start:s.end] for s in part) for part in spans)
    segments = segments_of([s for part in spans for s in part], blocks)
    if not segments:
        raise AuthorityError("There are no words there to cite.")
    return Passage(versions[0], run, segments, text)


def _index(pieces: list[Paragraph], key: str) -> int | None:
    return next((i for i, p in enumerate(pieces) if key_of(p) == key), None)


def _by_key(pieces: list[Paragraph], data: dict) -> list[Paragraph]:
    first, last = _index(pieces, data["from_key"]), _index(pieces, data["to_key"] or data["from_key"])
    if first is None or last is None:
        raise AuthorityError(READ_AGAIN, 409)
    return pieces[min(first, last):max(first, last) + 1]


def _by_number(pieces: list[Paragraph], data: dict) -> list[Paragraph]:
    first = _numbered(pieces, data["start"], data["from_key"], data["typed"])
    last = _numbered(pieces, data["end"], data["to_key"], data["typed"]) if data["end"] else first
    if last < first:
        raise AuthorityError("The last number comes before the first one.")
    return pieces[first:last + 1]


def _numbered(pieces: list[Paragraph], number: str, key: str, typed: bool) -> int:
    """Where this number is. A sure number is found by itself; a typed one is good for the unsure paragraph pressed."""
    sure = next((i for i, p in enumerate(pieces) if p.state == READ and p.number == number), None)
    pressed = _index(pieces, key) if key else None
    unsure = pressed is not None and pieces[pressed].state not in (READ, "text")
    if sure is not None:
        if unsure:
            raise AuthorityError(f"Paragraph {number} is printed at another place in this copy. Look at the page again.", 409)
        return sure
    if typed and unsure:
        return pressed
    raise AuthorityError(NOT_SURE, 409)


def _clip(spans: list[list[Span]], words: dict, blocks) -> list[list[Span]]:
    """Only the selected words: offsets are the browser's (UTF-16), counted inside the first and the last part."""
    try:
        head, tail = spans[0][words["from_part"]], spans[-1][words["to_part"]]
        start = head.start + utf16_to_codepoints(blocks[head.block].text[head.start:head.end], words["from_offset"])
        end = tail.start + utf16_to_codepoints(blocks[tail.block].text[tail.start:tail.end], words["to_offset"])
    except (IndexError, AnchorError) as exc:
        raise AuthorityError(READ_AGAIN, 409) from exc
    low, high = (head.block, start), (tail.block, end)
    out = []
    for part in spans:
        kept = []
        for s in part:
            a = max(s.start, start) if s.block == low[0] else s.start
            b = min(s.end, end) if s.block == high[0] else s.end
            if low[0] <= s.block <= high[0] and a < b:
                kept.append(Span(s.block, a, b, s.page))
        if kept:
            out.append(kept)
    return out


def segments_of(spans: list[Span], blocks) -> list[Segment]:
    """One stretch for each page or section, which is how passages are stored. Empty ones are left out."""
    held: dict[int, tuple[int, int]] = {}
    for s in spans:
        if blocks[s.block].text[s.start:s.end].strip():
            a, b = held.get(s.block, (s.start, s.end))
            held[s.block] = (min(a, s.start), max(b, s.end))
    return [Segment(page=blocks[o].page, start=a, end=b) if blocks[o].page is not None
            else Segment(start=a, end=b, block=blocks[o].block_key) for o, (a, b) in sorted(held.items())]


# ------------------------------------------------------------------ the quotation


def quote_state(quote: str, text: str) -> dict:
    """Whether the quotation has the same words as the passage. It says so and changes nothing."""
    found = quote_compare.compare(quote, text)
    return {"result": found.result, "source_words": found.source_words, "hides_negation": found.hides_negation,
            "parts": [{"kind": p.kind, "text": p.text} for p in found.parts]}


def check_quote(authority: Authority, proceeding: Proceeding, user, data: dict) -> dict:
    return quote_state(data["quote"], passage(authority, proceeding, user, data, by_place=True).text)


# ------------------------------------------------------------------ saving


def cite(*, authority: Authority, proceeding: Proceeding, user, data: dict, claim=None, argument=None
         ) -> tuple[AuthorityPinpoint, PinpointUse | None]:
    """Save the passage, the pinpoint and (with an allegation or argument) its use. All or nothing."""
    start, end = data["start"].strip(), data["end"].strip()
    data = {**data, "start": start, "end": "" if end == start else end}
    if not all(PIN_NUMBER.fullmatch(n) for n in (start, end) if n):
        raise AuthorityError("Type one paragraph or page number, such as 15.")
    if start.isdigit() and end.isdigit() and int(end) < int(start):
        raise AuthorityError("The last number comes before the first one.")
    if data["kind"] == AuthorityPinpoint.Kind.PAGE and not data["typed"]:
        raise AuthorityError("Type the page printed in the law report.", 409)
    found = passage(authority, proceeding, user, data)
    try:
        with transaction.atomic():
            anchor = create_text_anchor(version=found.version, segments=found.segments, user=user, run=found.run, reuse=True)
            pin = services.create_pinpoint(proceeding=proceeding, authority=authority, user=user, data={
                "kind": data["kind"], "start": data["start"], "end": data["end"], "proposition": data["proposition"].strip(),
                "quote": data["quote"].strip(), "anchor_id": anchor.id,
                "verified_on": timezone.localdate() if data["checked"] else None,
            })
            use = None
            if claim is not None or argument is not None:
                use = services.attach_pinpoint(proceeding=proceeding, pinpoint=pin, user=user, claim=claim,
                                               argument=argument, role=data["role"], note=data["note"])
    except AnchorError as exc:
        raise AuthorityError(str(exc), exc.status) from exc
    return pin, use
