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
from dataclasses import dataclass

from django.db import transaction

from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.models import ExtractionRun, SourceBlock

from .models import Anchor
from .spreadsheets import pinned_ranges

CONTEXT_CHARS = 64
MAX_QUOTE_CHARS = 20_000
MAX_SEGMENTS = 50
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


def current_run_ids(version_ids) -> dict[int, int]:
    """Newest ready reading per already permitted version, including when a retry is pending."""
    return dict(
        ExtractionRun.objects.filter(version_id__in=version_ids, status=ExtractionRun.Status.READY)
        .order_by("version_id", "-generation")
        .distinct("version_id")
        .values_list("version_id", "pk")
    )


def current_run(version: DocumentVersion) -> ExtractionRun | None:
    return (
        version.extraction_runs.filter(status=ExtractionRun.Status.READY)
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


@transaction.atomic
def create_text_anchor(
    *, version: DocumentVersion, segments: list[Segment], user, units: str = "codepoint",
    run: ExtractionRun | None = None, max_segments: int = MAX_SEGMENTS,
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
    return Anchor.objects.create(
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
    *, version: DocumentVersion, page: int, rect: list[float], description: str, user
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
    return Anchor.objects.create(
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


def verify_anchor(anchor: Anchor, *, blocks=None) -> dict:
    """Re-check a text anchor against the exact stored blocks it pinned.

    {"status": "resolved" | "unresolved" | "not_text", "reason": str}. Never
    searches for a near match: if the pinned text is gone or differs, the
    reader shows the original location with an unresolved indicator."""
    if anchor.kind != Anchor.Kind.TEXT:
        return {"status": "not_text", "reason": ""}
    segments = anchor.segments or []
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
    ids = [s.get("block_id") for s in anchor.segments or []]
    return SourceBlock.objects.filter(run_id=anchor.run_id, pk__in=ids).only(*fields).in_bulk()


def spreadsheet_label(anchor: Anchor | None, *, blocks=None) -> str:
    """A1 ranges from pinned cells, optionally using preloaded blocks for a bulk export."""
    if not anchor or anchor.version.kind not in (DocumentVersion.Kind.XLSX, DocumentVersion.Kind.CSV):
        return ""
    if blocks is None:
        blocks = _section_blocks(anchor, spreadsheet=True)
    return ", ".join(location["label"] for location in pinned_ranges(anchor, blocks))


def _section_locator(anchor: Anchor) -> dict:
    keys = [s.get("block_key") for s in anchor.segments or [] if s.get("block_key")]
    spreadsheet = anchor.version.kind in (DocumentVersion.Kind.XLSX, DocumentVersion.Kind.CSV)
    blocks = _section_blocks(anchor, spreadsheet=spreadsheet)
    first = blocks.get((anchor.segments or [{}])[0].get("block_id"))
    last = blocks.get((anchor.segments or [{}])[-1].get("block_id"))
    lines = None
    if first and first.line_start:
        lines = [first.line_start, (last or first).line_end or first.line_start]
    return {
        "kind": "section",
        "block_key": keys[0] if keys else None,
        "block_keys": keys,
        "block_type": first.block_type if first else "",
        "heading_path": first.heading_path if first else [],
        "lines": lines,
        "page_hint": first.page_hint if first else None,
        **({"sheet_ranges": pinned_ranges(anchor, blocks)} if spreadsheet else {}),
    }


def chat_seqs(anchor: Anchor) -> tuple[int, int] | None:
    """First and last message of an anchor over chat messages (block keys ``m<seq>``), or None."""
    seqs = [int(k[1:]) for s in anchor.segments or [] if (k := s.get("block_key") or "")[:1] == "m" and k[1:].isdigit()]
    return (min(seqs), max(seqs)) if seqs else None


def locator_label(version: DocumentVersion, anchor: Anchor, locator: dict) -> str:
    kind = version.kind
    if kind == DocumentVersion.Kind.CHAT and (span := chat_seqs(anchor)):
        return f"message {span[0]}" if span[0] == span[1] else f"messages {span[0]}–{span[1]}"
    if locator["kind"] == "section":
        if locator.get("sheet_ranges"):
            return ", ".join(location["label"] for location in locator["sheet_ranges"])
        if locator.get("lines"):
            a, b = locator["lines"]
            where = f"line {a}" if a == b else f"lines {a}–{b}"
        else:
            where = "section"
        path = " › ".join(locator.get("heading_path") or [])
        return f"{where}{f' (§ {path})' if path else ''}"
    if kind == DocumentVersion.Kind.IMAGE:
        return "image region" if anchor.kind == Anchor.Kind.REGION else "image, OCR text"
    pages = f"p. {anchor.page_start}" if anchor.page_start == anchor.page_end else f"pp. {anchor.page_start}–{anchor.page_end}"
    return f"fixed PDF {pages}" if kind == DocumentVersion.Kind.DOCX else f"PDF {pages}"


def anchor_locator(anchor: Anchor) -> dict:
    version = anchor.version
    if anchor.page_start is None and any(s.get("block_key") for s in anchor.segments or []):
        return _section_locator(anchor)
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


def anchor_payload(anchor: Anchor) -> dict:
    version = anchor.version
    run = anchor.run
    locator = anchor_locator(anchor)
    return {
        "id": anchor.id,
        "kind": anchor.kind,
        "quote": anchor.quote,
        "description": anchor.description,
        "label": version.evidence_item.label,
        "title": version.evidence_item.title,
        "version": version.number,
        "version_kind": version.kind,
        "page_start": anchor.page_start,
        "page_end": anchor.page_end,
        "segments": anchor.segments,
        "origin": anchor.origin,
        "origin_label": anchor.get_origin_display(),
        "prefix": anchor.prefix,
        "suffix": anchor.suffix,
        "quote_sha256": anchor.quote_sha256,
        "run": {"id": run.id, "generation": run.generation} if run else None,
        "locator": locator,
        "locator_label": locator_label(version, anchor, locator),
        "alignment": verify_anchor(anchor),
        "created_at": anchor.created_at,
    }
