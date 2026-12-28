"""The text of a decision's saved copy, cut into the court's own paragraphs, for one proceeding.

Reads the stored blocks of the newest finished reading; nothing is fetched and nothing is saved. Every call
checks the copy against documents.scope and review.policy before a cached result is used, and the cache
holds only where the paragraphs begin and end (by reading id), never their words.
"""

from __future__ import annotations

import re
from collections import OrderedDict
from threading import Lock

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.services import current_run
from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion, EvidenceItem
from caseorg_core.extraction.models import SourceBlock
from caseorg_core.review import policy

from .models import Authority, AuthorityPinpoint
from .paragraphs import NONE, READ, RULES_VERSION, Paragraph, Reading, Span, TextBlock, find_paragraphs

PAGE_SIZE = 400  # paragraphs in one answer
PAGE_CHARS = 400_000
CACHE_SIZE = 32
TEXT = "text"  # the state of a piece that is not a numbered paragraph

# A paragraph or page number as a person may type it: 15, 15.1, 15A, iv.
PIN_NUMBER = re.compile(r"\d{1,5}(?:\.\d{1,3}|[A-Za-z])?|[ivxlc]{1,8}", re.IGNORECASE)
A2AJ_COPY = "A2AJ (api.a2aj.ca), unofficial copy"  # Acquisition.received_from of a text the app got from A2AJ

# What the reader can be told when there is no text to show.
NO_COPY, HIDDEN, NOT_READY = "no_copy", "hidden", "not_ready"

_cache: OrderedDict[tuple[int, int], tuple[Reading, bool]] = OrderedDict()
_lock = Lock()


def open_copy(authority: Authority, proceeding: Proceeding, user, number: int | None = None
              ) -> tuple[EvidenceItem | None, list[DocumentVersion]]:
    """The copy and its versions this person may read here, newest first; nothing of one that is hidden."""
    item = authority.evidence_item
    if item is None or not scope.visible_items(proceeding).filter(pk=item.pk).exists():
        return None, []
    versions = list(scope.visible_versions(proceeding, item).select_related("blob").order_by("-number"))
    wanted = [v for v in versions if number is None or v.number == number][:1]
    if not wanted or not policy.decide(user, proceeding, version=wanted[0], destination=policy.UI).allowed:
        return None, []
    return item, [wanted[0], *(v for v in versions if v != wanted[0])]


def from_a2aj(authority: Authority, proceeding: Proceeding, version: DocumentVersion) -> bool:
    """Whether to say that this version is an unofficial text from A2AJ."""
    return version.kind == DocumentVersion.Kind.MARKDOWN and (
        authority.source == Authority.Source.A2AJ or got_by_app(proceeding, version))


def got_by_app(proceeding: Proceeding, version: DocumentVersion) -> bool:
    """Whether the app itself fetched this version from A2AJ, so that a newer text may take its place."""
    return version.kind == DocumentVersion.Kind.MARKDOWN and scope.visible_acquisitions(proceeding).filter(
        evidence_item_id=version.evidence_item_id, blob_id=version.blob_id, received_from=A2AJ_COPY).exists()


def _blocks(run, *fields) -> list[SourceBlock]:
    """Pages when the reading has them (a Word file has both: passages cite its pages), else sections."""
    return _pages_or_sections(list(SourceBlock.objects.filter(run=run).order_by("order").only(
        "run_id", "order", "page", "text", "block_type", "block_key", *fields)))


def _pages_or_sections(blocks: list[SourceBlock]) -> list[SourceBlock]:
    return [b for b in blocks if b.page is not None] or blocks


def readings_of(run_ids) -> dict[int, tuple[Reading, bool, dict[int, SourceBlock]]]:
    """``reading_of`` for several readings by id, in one query. The caller has checked that they may be read."""
    blocks: dict[int, list[SourceBlock]] = {i: [] for i in run_ids}
    if blocks:
        for b in SourceBlock.objects.filter(run_id__in=blocks).order_by("run_id", "order").defer("geometry"):
            blocks[b.run_id].append(b)
    return {i: _read(i, _pages_or_sections(found)) for i, found in blocks.items()}


def places_of(run) -> tuple[Reading, dict[int | str, int]]:
    """(paragraphs, block order by page number or section key), without the words when the paragraphs are known."""
    with _lock:
        known = _cache.get((run.id, RULES_VERSION))
    if known:
        rows = list(SourceBlock.objects.filter(run=run).order_by("order").values_list("order", "page", "block_key"))
        rows = [r for r in rows if r[1] is not None] or rows
        reading = known[0]
    else:
        reading, _, blocks = reading_of(run)
        rows = [(b.order, b.page, b.block_key) for b in blocks.values()]
    places: dict[int | str, int] = {}
    for order, page, key in rows:
        places.setdefault(page if page is not None else key, order)
    return reading, places


def reading_of(run) -> tuple[Reading, bool, dict[int, SourceBlock]]:
    """(paragraphs, read by OCR, blocks by order). Worked out once for each reading and rule version."""
    known = _known(run.id)
    return _read(run.id, _blocks(run) if known else _blocks(run, "words", "origin"), known)


def _known(run_id: int) -> tuple[Reading, bool] | None:
    key = (run_id, RULES_VERSION)
    with _lock:
        known = _cache.get(key)
        if known:
            _cache.move_to_end(key)
    return known


def _read(run_id: int, blocks: list[SourceBlock], known: tuple[Reading, bool] | None = None):
    known = known or _known(run_id)
    if known:
        return *known, {b.order: b for b in blocks}
    ocr = any(b.origin == SourceBlock.Origin.OCR for b in blocks)
    reading = find_paragraphs(
        TextBlock(b.order, b.text, page=b.page, ocr=b.origin == SourceBlock.Origin.OCR, kind=b.block_type,
                  words=b.words or ()) for b in blocks)
    with _lock:
        _cache[run_id, RULES_VERSION] = (reading, ocr)
        while len(_cache) > CACHE_SIZE:
            _cache.popitem(last=False)
    return reading, ocr, {b.order: b for b in blocks}


def decision_text(authority: Authority, proceeding: Proceeding, user, *, number: int | None = None,
                  after: str = "") -> dict:
    out = {"state": NO_COPY, "copy": None, "run_id": None, "counts": None, "last_number": None,
           "paragraphs": [], "pins": [], "has_more": False}
    if authority.evidence_item_id is None:
        return out
    item, versions = open_copy(authority, proceeding, user, number)
    if item is None:
        return {**out, "state": HIDDEN}
    version = versions[0]
    out["copy"] = {
        "label": item.label, "version": version.number, "latest_version": max(v.number for v in versions),
        "kind": version.kind, "ocr": False,
        "unofficial": from_a2aj(authority, proceeding, version),
    }
    run = current_run(version)
    if run is None:
        latest = version.extraction_runs.order_by("-generation").values_list("status", flat=True).first()
        waiting = latest in (None, "pending", "running")
        return {**out, "state": NOT_READY, "reading": "waiting" if waiting else "failed"}
    reading, ocr, blocks = reading_of(run)
    out["copy"]["ocr"] = ocr
    numbered = reading.paragraphs
    sure = [p for p in numbered if p.state == READ]
    pieces = pieces_of(reading, blocks)
    start = next((i + 1 for i, p in enumerate(pieces) if key_of(p) == after), 0) if after else 0
    page, size = [], 0
    for p in pieces[start:start + PAGE_SIZE]:
        page.append(_payload(p, blocks))
        size += sum(len(x["text"]) for x in page[-1]["parts"])
        if size > PAGE_CHARS:
            break
    return {
        **out, "state": reading.state, "run_id": run.id,
        "counts": {"read": len(sure), "check": len(numbered) - len(sure)},
        "last_number": max((int(p.number) for p in sure), default=None),
        "paragraphs": page, "pins": [] if reading.state == NONE else _pins(authority, sure),
        "has_more": start + len(page) < len(pieces),
    }


def sure_numbers(authority: Authority, proceeding: Proceeding, user) -> set[str]:
    """The paragraph numbers read with certainty in the copy this person may read here."""
    item, versions = open_copy(authority, proceeding, user)
    run = current_run(versions[0]) if item else None
    return {p.number for p in reading_of(run)[0].paragraphs if p.state == READ} if run else set()


# ------------------------------------------------------------------ pieces: paragraphs, and the text around them


def pieces_of(reading: Reading, blocks: dict[int, SourceBlock]) -> list[Paragraph]:
    """The whole text in order: what stands before the first number, then the paragraphs; or every block."""
    def text(spans: list[Span]) -> list[Paragraph]:
        return [Paragraph("", TEXT, "", "", spans[0].page, spans[0], tuple(spans), ())] if spans else []

    whole = [Span(b.order, 0, len(b.text), b.page) for b in blocks.values() if b.text.strip()]
    if not reading.paragraphs:
        return [p for s in whole for p in text([s])]
    first = reading.paragraphs[0].mark
    before = [s for s in whole if s.block < first.block]
    if blocks[first.block].text[:first.start].strip():
        before.append(Span(first.block, 0, first.start, first.page))
    return [*text(before), *reading.paragraphs]


def key_of(p: Paragraph) -> str:
    return f"{p.mark.block}-{p.mark.start}"


def _payload(p: Paragraph, blocks: dict[int, SourceBlock]) -> dict:
    quoted = {(q.block, q.start) for q in p.quoted}
    return {
        "key": key_of(p), "number": p.number, "state": p.state, "reason": p.reason, "read_as": p.read_as, "page": p.page,
        "parts": [{
            "block": blocks[s.block].block_key, "page": s.page, "start": s.start, "end": s.end,
            "text": blocks[s.block].text[s.start:s.end],
            "quoted": s.page is None and (blocks[s.block].block_type == "quote" or (s.block, s.start) in quoted),
            "heading": blocks[s.block].block_type == "heading",
        } for s in p.parts],
    }


def _pins(authority: Authority, sure: list[Paragraph]) -> list[dict]:
    """Saved pinpoints beside the paragraphs they name (only numbers read with certainty)."""
    out = []
    pins = authority.pinpoints.filter(kind=AuthorityPinpoint.Kind.PARA).order_by("id").values_list("id", "start", "end")
    for pin_id, start, end in pins:
        if not start.isdigit():
            continue
        low, high = int(start), int(end) if end.isdigit() else int(start)
        keys = [key_of(p) for p in sure if low <= int(p.number) <= max(low, high)]
        if keys:
            out.append({"id": pin_id, "keys": keys})
    return out
