"""Create, verify and describe source anchors.

The client sends only coordinates: page + offsets (PDF, fixed DOCX rendering,
image OCR text), block key + offsets (HTML, Markdown, DOCX sections, email
parts) or a region. Offsets are code points unless `units="utf16"`, in which
case they are converted explicitly against the stored block text (a JS string
index counts an emoji as two). The server resolves the quote from the stored
SourceBlock text of the newest READY extraction run, so the citation never
depends on what the browser's text layer happened to show.

verify_anchor() re-checks a stored anchor against the exact block it pinned
and reports "unresolved" with a reason; it never substitutes a near match.
"""

import hashlib
import re
from dataclasses import dataclass

from django.db import transaction

from caseorg_core.documents.models import DocumentVersion
from caseorg_core.documents.reading import SECTION_READERS, is_spreadsheet, reader_kind
from caseorg_core.extraction.models import ExtractionRun, SourceBlock

from . import chat_blocks, media
from .models import Anchor
from .spreadsheets import pinned_ranges

CONTEXT_CHARS = 64
MAX_QUOTE_CHARS = 20_000
MAX_SEGMENTS = 50
# Files with no pages of their own; one read as a transcript gets a page block per transcript page.
TEXT_KINDS = (DocumentVersion.Kind.OTHER, DocumentVersion.Kind.MARKDOWN)
# Runs an explicitly pinned anchor may point at (a chat parse that needs review still has its messages).
PINNABLE = (ExtractionRun.Status.READY, ExtractionRun.Status.NEEDS_REVIEW)


class AnchorError(Exception):
    """A request the server will not turn into an anchor. Message is safe to show."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@dataclass
class Segment:
    page: int | None = None
    start: int = 0
    end: int = 0
    block: str | None = None  # SourceBlock.block_key for section sources


def utf16_to_codepoints(text: str, offset: int) -> int:
    """Convert a UTF-16 code-unit offset into `text` to a code-point offset.

    Raises AnchorError if the offset is beyond the text or splits a surrogate pair."""
    units = 0
    for i, ch in enumerate(text):
        if units == offset:
            return i
        units += 2 if ord(ch) > 0xFFFF else 1
        if units > offset:
            raise AnchorError("Selection boundary falls inside a character (UTF-16 surrogate pair).")
    if units == offset:
        return len(text)
    raise AnchorError(f"Selection is outside the stored text (UTF-16 length {units}).")


def current_ready_runs(version_ids):
    """Newest ready reading per already permitted version, including when a retry is pending."""
    return (
        ExtractionRun.readings().filter(version_id__in=version_ids, status=ExtractionRun.Status.READY)
        .order_by("version_id", "-generation")
        .distinct("version_id")
    )


def current_run_ids(version_ids) -> dict[int, int]:
    return dict(current_ready_runs(version_ids).values_list("version_id", "pk"))


def current_run(version: DocumentVersion) -> ExtractionRun | None:
    return (
        ExtractionRun.readings().filter(version=version, status=ExtractionRun.Status.READY)
        .select_related("rendition")
        .order_by("-generation")
        .first()
    )


def _trim(text: str, start: int, end: int) -> tuple[int, int]:
    """Drop leading/trailing whitespace from a range so quotes are tidy."""
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def rects_for_range(block: SourceBlock, start: int, end: int) -> list[list[float]]:
    """One rectangle per text line touched by [start, end), from the stored word boxes.

    A partly selected word is clipped in proportion to the code points selected,
    which is exact for monospaced runs and close enough for highlighting otherwise.
    """
    text = block.text
    rects: list[list[float]] = []
    prev_end: int | None = None
    for word in block.words or []:
        ws, we, x0, top, x1, bottom = word
        ws, we = int(ws), int(we)
        if we <= start or ws >= end or we <= ws:
            continue
        cs, ce = max(start, ws), min(end, we)
        width = x1 - x0
        rx0 = x0 + width * (cs - ws) / (we - ws)
        rx1 = x0 + width * (ce - ws) / (we - ws)
        same_line = rects and prev_end is not None and "\n" not in text[prev_end:ws]
        if same_line:
            r = rects[-1]
            r[0], r[1], r[2], r[3] = min(r[0], rx0), min(r[1], top), max(r[2], rx1), max(r[3], bottom)
        else:
            rects.append([rx0, top, rx1, bottom])
        prev_end = we
    return [[round(v, 5) for v in r] for r in rects]


def _origin(origins: set[str]) -> str:
    if origins == {SourceBlock.Origin.OCR}:
        return Anchor.Origin.OCR
    if origins == {SourceBlock.Origin.EMBEDDED} or not origins:
        return Anchor.Origin.EMBEDDED
    return Anchor.Origin.MIXED


def _blocks_by_page(run: ExtractionRun, pages: list[int]) -> dict[int, SourceBlock]:
    blocks: dict[int, SourceBlock] = {}
    for block in run.blocks.filter(page__in=pages).order_by("order"):
        blocks.setdefault(block.page, block)  # PDF runs store one block per page
    return blocks


def _convert(block: SourceBlock, seg: Segment, units: str) -> tuple[int, int]:
    if units == "utf16":
        return utf16_to_codepoints(block.text, seg.start), utf16_to_codepoints(block.text, seg.end)
    return seg.start, seg.end


def _save_anchor(*, reuse: bool, **fields) -> Anchor:
    if not reuse:
        return Anchor.objects.create(**fields)
    with transaction.atomic():
        # Two viewers selecting the same exact passage must get the same anchor ID.
        DocumentVersion.objects.select_for_update(no_key=True).get(pk=fields["version"].pk)
        existing = Anchor.objects.filter(
            version=fields["version"], run=fields["run"], rendition=fields["rendition"],
            kind=fields["kind"], segments=fields["segments"],
            description=fields.get("description", ""), quote_sha256=fields.get("quote_sha256", ""),
        ).order_by("id").first()
        return existing if existing is not None else Anchor.objects.create(**fields)


@transaction.atomic
def create_text_anchor(
    *, version: DocumentVersion, segments: list[Segment], user, units: str = "codepoint",
    run: ExtractionRun | None = None, max_segments: int = MAX_SEGMENTS, reuse: bool = False,
) -> Anchor:
    """`run` pins an older finished generation of `version` (default: the newest READY one).
    `max_segments` lets a caller that builds segments itself (whole chat messages) allow more."""
    if not segments:
        raise AnchorError("Select some text first.")
    if len(segments) > max_segments:
        raise AnchorError(f"A passage can span at most {max_segments} pages or sections.")
    by_block = [s.block is not None for s in segments]
    if any(by_block) and not all(by_block):
        raise AnchorError("Segments must all name pages or all name sections, not a mix.")

    if run is None:
        run = current_run(version)
    elif run.version_id != version.id or run.status not in PINNABLE:
        raise AnchorError("That text generation is not a finished reading of this version.")
    if run is None:
        raise AnchorError("This version's text is not ready yet. Try again when processing finishes.", 409)

    if all(by_block):
        keys = [s.block for s in segments]
        if not all(keys):
            # Unkeyed mail sections are for search. A blank key could resolve
            # to an arbitrary header, body or fixed page of the same reading.
            raise AnchorError("Select text with a section key or a physical page.")
        found = {b.block_key: b for b in run.blocks.filter(block_key__in=keys)}
        missing = [k for k in keys if k not in found]
        if missing:
            raise AnchorError(f"Section {missing[0]!r} is not in this version's current text.")
        ordered = [found[k].order for k in keys]
        if any(b <= a for a, b in zip(ordered, ordered[1:])):
            raise AnchorError("Segments must be different sections, in reading order.")
        pairs = [(seg, found[seg.block]) for seg in segments]
        where = lambda seg: f"section {seg.block}"  # noqa: E731
    else:
        pages = [s.page for s in segments]
        if any(b <= a for a, b in zip(pages, pages[1:])):
            raise AnchorError("Segments must be on different pages, in page order.")
        blocks = _blocks_by_page(run, pages)
        pairs = []
        for seg in segments:
            if seg.page not in blocks:
                raise AnchorError(f"Page {seg.page} has no extracted text in this version.")
            pairs.append((seg, blocks[seg.page]))
        where = lambda seg: f"page {seg.page}"  # noqa: E731

    out, quotes, origins = [], [], set()
    for seg, block in pairs:
        start, end = _convert(block, seg, units)
        n = len(block.text)  # Python str length counts code points, not UTF-16 units
        if not (0 <= start < end <= n):
            raise AnchorError(f"Selection on {where(seg)} is outside its text (0–{n}).")
        start, end = _trim(block.text, start, end)
        if start == end:
            raise AnchorError(f"Selection on {where(seg)} contains no text.")
        quotes.append(block.text[start:end])
        origins.add(block.origin)
        out.append(
            {
                "block_id": block.id,
                "block_key": block.block_key or None,
                "page": block.page,
                "start": start,
                "end": end,
                "rects": rects_for_range(block, start, end) if block.page is not None else [],
            }
        )

    quote = "\n".join(quotes)
    if len(quote) > MAX_QUOTE_CHARS:
        raise AnchorError(f"Passage is too long ({len(quote)} characters; limit {MAX_QUOTE_CHARS}).")
    first, last = pairs[0][1], pairs[-1][1]
    return _save_anchor(
        reuse=reuse,
        version=version,
        run=run,
        rendition=run.rendition,
        kind=Anchor.Kind.TEXT,
        segments=out,
        page_start=out[0]["page"],
        page_end=out[-1]["page"],
        quote=quote,
        quote_sha256=hashlib.sha256(quote.encode("utf-8")).hexdigest(),
        prefix=first.text[max(0, out[0]["start"] - CONTEXT_CHARS): out[0]["start"]],
        suffix=last.text[out[-1]["end"]: out[-1]["end"] + CONTEXT_CHARS],
        origin=_origin(origins),
        created_by=user,
    )


def _page_count(version: DocumentVersion, run: ExtractionRun | None) -> int | None:
    if version.kind == DocumentVersion.Kind.IMAGE:
        return 1  # the captured image itself, whether or not OCR succeeded
    if run is not None and run.page_count:
        return run.page_count
    if version.kind != DocumentVersion.Kind.PDF:
        return None
    import pdfplumber

    try:
        with pdfplumber.open(version.blob.path) as pdf:
            return len(pdf.pages)
    except Exception:  # noqa: BLE001 - unreadable file: treat as unknown
        return None


@transaction.atomic
def create_region_anchor(
    *, version: DocumentVersion, page: int, rect: list[float], description: str, user, reuse: bool = False,
) -> Anchor:
    description = (description or "").strip()
    if not description:
        raise AnchorError("Describe what the region shows; it has no text to quote.")
    if len(rect) != 4:
        raise AnchorError("A region needs [x0, top, x1, bottom].")
    x0, top, x1, bottom = (float(v) for v in rect)
    if not (0 <= x0 < x1 <= 1 and 0 <= top < bottom <= 1):
        raise AnchorError("Region must be inside the page (normalized 0–1, x0 < x1, top < bottom).")
    run = current_run(version)
    pages = _page_count(version, run)
    if pages is None:
        raise AnchorError("This version has no pages to cite yet.", 409)
    if not 1 <= page <= pages:
        raise AnchorError(f"Page {page} is outside this version (1–{pages}).")
    block = run.blocks.filter(page=page).first() if run else None
    # Image regions are drawn on the captured original, not on the OCR copy.
    on_original = version.kind == DocumentVersion.Kind.IMAGE
    return _save_anchor(
        reuse=reuse,
        version=version,
        run=None,
        rendition=None if on_original or not run else run.rendition,
        kind=Anchor.Kind.REGION,
        segments=[{"block_id": None, "page": page, "start": None, "end": None,
                   "rects": [[round(v, 5) for v in (x0, top, x1, bottom)]]}],
        page_start=page,
        page_end=page,
        description=description,
        origin=_origin({block.origin}) if block else Anchor.Origin.EMBEDDED,
        created_by=user,
    )


def verify_anchor(anchor: Anchor, *, blocks=None, chat_by_key=None) -> dict:
    """Re-check a text anchor against the exact stored blocks it pinned.

    {"status": "resolved" | "unresolved" | "not_text", "reason": str}. Never
    searches for a near match: if the pinned text is gone or differs, the
    reader shows the original location with an unresolved indicator."""
    if anchor.kind != Anchor.Kind.TEXT:
        return {"status": "not_text", "reason": ""}
    segments = anchor.segments or []
    if anchor.version.kind == DocumentVersion.Kind.CHAT:
        by_key = chat_by_key if chat_by_key is not None else chat_blocks.blocks_by_key(anchor)
        segments = chat_blocks.local_segments(segments, by_key)
        blocks = {block.pk: block for block in by_key.values()}
    ids = [s.get("block_id") for s in segments]
    if not segments or None in ids:
        return {"status": "unresolved", "reason": "The passage has no stored text position."}
    if blocks is None:
        blocks = SourceBlock.objects.in_bulk(ids)
    parts = []
    for seg in segments:
        block = blocks.get(seg["block_id"])
        if block is None or block.run_id != anchor.run_id:
            return {"status": "unresolved", "reason": "The stored text this passage pointed to is no longer available."}
        if seg.get("block_key") and block.block_key != seg["block_key"]:
            return {"status": "unresolved", "reason": "The section this passage pointed to has changed."}
        if seg.get("page") is not None and block.page != seg["page"]:
            return {"status": "unresolved", "reason": "The page this passage pointed to has changed."}
        start, end = seg.get("start"), seg.get("end")
        if not isinstance(start, int) or not isinstance(end, int) or not 0 <= start < end <= len(block.text):
            return {"status": "unresolved", "reason": "The passage's offsets are outside the stored text."}
        parts.append(block.text[start:end])
    quote = "\n".join(parts)
    if quote != anchor.quote:
        return {"status": "unresolved", "reason": "The stored text no longer matches the quoted passage."}
    if anchor.quote_sha256 and hashlib.sha256(quote.encode("utf-8")).hexdigest() != anchor.quote_sha256:
        return {"status": "unresolved", "reason": "The quoted passage does not match its recorded checksum."}
    return {"status": "resolved", "reason": ""}


def _section_blocks(anchor: Anchor, *, spreadsheet: bool):
    fields = ["id", "heading_path", "line_start", "line_end", "block_type", "page_hint"]
    if spreadsheet:
        fields += ["block_key", "run_id", "geometry", "text"]
    elif anchor.version.kind == DocumentVersion.Kind.HTML:
        fields.append("geometry")
    ids = [s.get("block_id") for s in anchor.segments or []]
    return SourceBlock.objects.filter(run_id=anchor.run_id, pk__in=ids).only(*fields).in_bulk()


def spreadsheet_label(anchor: Anchor | None, *, blocks=None) -> str:
    """A1 ranges from pinned cells, optionally using preloaded blocks for a bulk export."""
    if not anchor or not is_spreadsheet(anchor.version):
        return ""
    if blocks is None:
        blocks = _section_blocks(anchor, spreadsheet=True)
    return ", ".join(location["label"] for location in pinned_ranges(anchor, blocks))


def _section_locator(anchor: Anchor, *, chat_by_key=None) -> dict:
    keys = [s.get("block_key") for s in anchor.segments or [] if s.get("block_key")]
    spreadsheet = is_spreadsheet(anchor.version)
    if anchor.version.kind == DocumentVersion.Kind.CHAT:
        by_key = chat_by_key if chat_by_key is not None else chat_blocks.blocks_by_key(anchor)
        first = by_key.get(keys[0]) if keys else None
        last = by_key.get(keys[-1]) if keys else None
    else:
        blocks = _section_blocks(anchor, spreadsheet=spreadsheet)
        first = blocks.get((anchor.segments or [{}])[0].get("block_id"))
        last = blocks.get((anchor.segments or [{}])[-1].get("block_id"))
    lines = None
    if first and first.line_start:
        lines = [first.line_start, (last or first).line_end or first.line_start]
    cell = None
    if first and len(keys) == 1 and anchor.version.kind == DocumentVersion.Kind.HTML:
        position = first.geometry.get("html_cell") if isinstance(first.geometry, dict) else None
        if isinstance(position, list) and len(position) == 4 and all(type(i) is int and i > 0 for i in position):
            cell = position[:3]
    return {
        "kind": "section",
        "block_key": keys[0] if keys else None,
        "block_keys": keys,
        "block_type": first.block_type if first else "",
        "heading_path": first.heading_path if first else [],
        "lines": lines,
        "page_hint": first.page_hint if first else None,
        **({"table_cell": cell} if cell else {}),
        **({"sheet_ranges": pinned_ranges(anchor, blocks)} if spreadsheet else {}),
    }


def chat_seqs(anchor: Anchor) -> tuple[int, int] | None:
    """First and last message of an anchor over chat messages (block keys ``m<seq>``), or None."""
    seqs = [int(k[1:]) for s in anchor.segments or [] if (k := s.get("block_key") or "")[:1] == "m" and k[1:].isdigit()]
    return (min(seqs), max(seqs)) if seqs else None


def _reading_place(keys: list[str]) -> str:
    """These are positions in the reading, not paragraph numbers printed in the original."""
    if len(keys) == 1 and re.fullmatch(r"t\d+\.r\d+\.c\d+(?:/t\d+\.r\d+\.c\d+)*", keys[0]):
        return " / ".join(_table_place(*match) for match in re.findall(r"t(\d+)\.r(\d+)\.c(\d+)", keys[0]))
    parts = {"p": "paragraph", "h": "heading", "t": "table"}
    if not keys or any(key[:1] not in parts or not key[1:].isdigit() for key in keys):
        return "section"
    start, end = keys[0], keys[-1]
    place = f"reading {parts[start[0]]} {start[1:]}"
    return place if start == end else f"{place} to {parts[end[0]]} {end[1:]}"


def _table_place(table, row, column):
    return f"table {table}, row {row}, column {column}"


def locator_label(version: DocumentVersion, anchor: Anchor, locator: dict) -> str:
    kind = version.kind
    if anchor.kind == Anchor.Kind.MEDIA:
        return media.label(anchor)
    if locator["kind"] == "transcript":
        return f"{locator['label']} {locator['range']}"
    if kind == DocumentVersion.Kind.CHAT and (span := chat_seqs(anchor)):
        return f"message {span[0]}" if span[0] == span[1] else f"messages {span[0]}–{span[1]}"
    if locator["kind"] == "section":
        if locator.get("sheet_ranges"):
            return ", ".join(location["label"] for location in locator["sheet_ranges"])
        if locator.get("lines"):
            a, b = locator["lines"]
            where = f"line {a}" if a == b else f"lines {a}–{b}"
        elif locator.get("table_cell"):
            where = _table_place(*locator["table_cell"])
        elif kind == DocumentVersion.Kind.DOCX or reader_kind(version) in SECTION_READERS:
            where = _reading_place(locator.get("block_keys") or [])
        else:
            where = "section"
        path = " › ".join(locator.get("heading_path") or [])
        return f"{where}{f' (§ {path})' if path else ''}"
    if kind == DocumentVersion.Kind.IMAGE:
        return "image region" if anchor.kind == Anchor.Kind.REGION else "image, OCR text"
    if kind in TEXT_KINDS:
        return text_pages(anchor.page_start, anchor.page_end)
    pages = f"p. {anchor.page_start}" if anchor.page_start == anchor.page_end else f"pp. {anchor.page_start}–{anchor.page_end}"
    return f"fixed PDF {pages}" if kind == DocumentVersion.Kind.DOCX else f"PDF {pages}"


def text_pages(start: int | None, end: int | None) -> str:
    """Pages of a plain-text file as it was cut up for reading: neither PDF pages nor its printed page numbers."""
    if start is None:
        return ""
    return f"page {start} of the text" if end in (None, start) else f"pages {start}–{end} of the text"


def passage_place(version: DocumentVersion, anchor: Anchor | None, start: int | None, end: int | None) -> str:
    """Where a quoted passage is when that is not a page of a PDF: a recording's time, an image, cells, or a
    transcript's page:line. Blank for sources read as PDF pages."""
    if anchor is not None and (anchor.kind == Anchor.Kind.MEDIA or version.kind in TEXT_KINDS):
        return locator_label(version, anchor, anchor_locator(anchor))
    if version.kind in TEXT_KINDS:
        return text_pages(start, end)
    if anchor is not None and version.kind == DocumentVersion.Kind.IMAGE:
        return "image region" if anchor.kind == Anchor.Kind.REGION else "image"
    return spreadsheet_label(anchor)


def origin_label(anchor: Anchor) -> str:
    if anchor.kind == Anchor.Kind.MEDIA:
        return media.words_label(anchor)
    return anchor.get_origin_display()


def anchor_locator(anchor: Anchor, *, chat_by_key=None) -> dict:
    version = anchor.version
    if anchor.kind == Anchor.Kind.MEDIA:
        return media.locator(anchor)
    if anchor.page_start is None and any(s.get("block_key") for s in anchor.segments or []):
        return _section_locator(anchor, chat_by_key=chat_by_key)
    if version.kind in TEXT_KINDS and anchor.page_start is not None:
        from caseorg_core.transcripts import places

        if place := places.place_of(anchor):
            return place.locator(anchor)
    if version.kind == DocumentVersion.Kind.IMAGE:
        return {"kind": "image", "page": 1, "page_end": 1, "copy": "original" if not anchor.rendition_id else "reading",
                "rendition": anchor.rendition_id}
    return {
        "kind": "pdf_page",
        "page": anchor.page_start,
        "page_end": anchor.page_end,
        "copy": "fixed" if version.kind == DocumentVersion.Kind.DOCX else
        "reading" if anchor.rendition_id else "original",
        "rendition": anchor.rendition_id,
    }


def transcript_words(anchor: Anchor) -> dict:
    """``{"words": …}`` for a transcript's lines: what a screen shows instead of ``quote`` (``transcripts.places``)."""
    from caseorg_core.transcripts import places

    return places.words_field(anchor)


def anchor_payload(anchor: Anchor) -> dict:
    version = anchor.version
    run = anchor.run
    chat_by_key = chat_blocks.blocks_by_key(anchor) if version.kind == DocumentVersion.Kind.CHAT else None
    locator = anchor_locator(anchor, chat_by_key=chat_by_key)
    return {
        "id": anchor.id,
        "kind": anchor.kind,
        "quote": anchor.quote,
        **transcript_words(anchor),
        "description": anchor.description,
        "label": version.evidence_item.label,
        "title": version.evidence_item.title,
        "version": version.number,
        "version_kind": version.kind,
        "page_start": anchor.page_start,
        "page_end": anchor.page_end,
        "segments": chat_blocks.local_segments(anchor.segments, chat_by_key)
        if chat_by_key is not None else anchor.segments,
        "origin": anchor.origin,
        "origin_label": origin_label(anchor),
        "transcript_change": media.transcript_change(anchor),
        "prefix": anchor.prefix,
        "suffix": anchor.suffix,
        "quote_sha256": anchor.quote_sha256,
        "run": {"id": run.id, "generation": run.generation} if run else None,
        "locator": locator,
        "locator_label": locator_label(version, anchor, locator),
        "alignment": verify_anchor(anchor, chat_by_key=chat_by_key),
        "created_at": anchor.created_at,
    }
