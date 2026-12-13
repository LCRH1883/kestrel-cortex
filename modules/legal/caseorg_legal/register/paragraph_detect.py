"""Find the numbered paragraphs of a filed pleading in its stored (extracted or OCR) text.

BC Supreme Court pleadings (Forms 1, 2, 3 …) print "Part 1: STATEMENT OF FACTS" style headings
and number paragraphs "1.", "2." …, sometimes restarting at 1 in a later Part. Sub-items such as
"(a)" stay inside their paragraph. A number is only taken as a new paragraph when it continues
the sequence (or restarts it at 1), so stray numbers in addresses, dates and amounts are not
mistaken for paragraphs. The result is a proposal: callers store it as ParagraphAnchors that the
user can correct.
"""

import re
from dataclasses import dataclass, field

from django.db import transaction
from django.http import Http404

from caseorg_core.documents import scope
from caseorg_core.extraction.models import ExtractionRun, SourceBlock

from .models import DocumentFamilyVersion

PART_RE = re.compile(r"^\s*part\s+(\d{1,2})\s*[:.\-–—]?\s*(.*?)\s*$", re.IGNORECASE)
PARA_RE = re.compile(r"^\s*(\d{1,3})\s?\.(?:\s+|$)(.*)$")  # "71 . The" happens in extracted text
# OCR on low-DPI scans sometimes reads a paragraph period ("2.") as a colon or comma ("2: The ...", "4, Under ...").
PARA_OCR_PUNCT_RE = re.compile(r"^\s*(\d{1,3})\s*[,:]\s+([A-Za-z(\"'\[].*)$")
PAGE_MARK_RE = re.compile(
    r"^\s*(?:[-–—]?\s*\d{1,3}\s*[-–—]?|page\s+\d{1,4}(?:\s+of\s+\d{1,4})?)\s*$",
    re.IGNORECASE,
)
MAX_PART = 80
MAX_OCR_GAP = 15


@dataclass
class DetectedParagraph:
    part: str
    label: str
    page: int
    lines: list[str] = field(default_factory=list)
    line_pages: list[int] = field(default_factory=list)
    offset: int | None = None  # where the paragraph's first line starts in its page's text

    def add(self, line: str, page: int) -> None:
        self.lines.append(line)
        self.line_pages.append(page)

    def _joined(self) -> tuple[str, list[int]]:
        parts = [re.sub(r"[ \t]+", " ", line.strip()) for line in self.lines]
        starts, pos = [], 0
        for part in parts:
            starts.append(pos)
            pos += len(part) + 1
        return "\n".join(parts), starts

    @property
    def text(self) -> str:
        return self._joined()[0].strip()

    @property
    def page_spans(self) -> list[list[int]]:
        """[[offset in text, PDF page], …]: where each page's part of the text begins."""
        joined, starts = self._joined()
        lead = len(joined) - len(joined.lstrip())
        size = len(joined.strip())
        spans: list[list[int]] = []
        for start, page in zip(starts, self.line_pages or [self.page] * len(starts)):
            at = min(max(0, start - lead), size)
            if not spans or spans[-1][1] != page:
                if spans and spans[-1][0] == at:
                    spans[-1][1] = page
                else:
                    spans.append([at, page])
        return spans or [[0, self.page]]

    @property
    def page_end(self) -> int:
        return self.page_spans[-1][1]


def _part_label(number: str, title: str) -> str:
    title = title.strip()
    if title and title.isupper():
        title = title.capitalize()
    return (f"Part {number}: {title}" if title else f"Part {number}")[:MAX_PART]


def _match_para_candidate(line: str, *, allow_ocr_punct: bool = False) -> tuple[int, str] | None:
    m = PARA_RE.match(line)
    if m:
        return int(m.group(1)), m.group(2)
    if allow_ocr_punct:
        m_punct = PARA_OCR_PUNCT_RE.match(line)
        if m_punct:
            return int(m_punct.group(1)), m_punct.group(2)
    return None


def detect_paragraphs(pages: list[tuple[int, str]]) -> list[DetectedParagraph]:
    """`pages` is [(page_number, page_text)] in order. Returns paragraphs in reading order."""
    # Flatten non-empty, non-page-marker lines with their page number so we can look ahead
    # within the current Part to recover cleanly when OCR drops a paragraph number.
    entries: list[tuple[int, str, str | None]] = []
    offsets: list[int] = []
    for page_no, text in pages:
        pos = 0
        for raw_with_end in (text or "").splitlines(keepends=True):
            at, pos = pos, pos + len(raw_with_end)
            line = raw_with_end.rstrip("\r\n\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029").rstrip()
            if not line.strip() or PAGE_MARK_RE.match(line):
                continue
            offsets.append(at + (len(line) - len(line.lstrip())))
            m_part = PART_RE.match(line)
            if m_part:
                entries.append((page_no, line, _part_label(m_part.group(1), m_part.group(2))))
            else:
                entries.append((page_no, line, None))

    # Pre-index paragraph candidate numbers per Part segment for gap recovery.
    seg_end_for_idx: list[int] = [len(entries)] * len(entries)
    seg_start = 0
    for idx, (_pg, _ln, part_hdr) in enumerate(entries):
        if part_hdr is not None:
            for k in range(seg_start, idx):
                seg_end_for_idx[k] = idx
            seg_start = idx
    for k in range(seg_start, len(entries)):
        seg_end_for_idx[k] = len(entries)

    cand_nums: list[int | None] = []
    for _pg, ln, part_hdr in entries:
        if part_hdr is not None:
            cand_nums.append(None)
        else:
            cand = _match_para_candidate(ln, allow_ocr_punct=True)
            cand_nums.append(cand[0] if cand else None)

    found: list[DetectedParagraph] = []
    part = ""
    last = 0
    current: DetectedParagraph | None = None
    for idx, (page_no, line, part_hdr) in enumerate(entries):
        if part_hdr is not None:
            part = part_hdr
            current = None  # headings end the running paragraph
            continue

        cand = _match_para_candidate(line, allow_ocr_punct=True)
        if cand is not None:
            n, rest = cand
            is_strict_dot = PARA_RE.match(line) is not None
            accept = False
            if n == last + 1 or (n == 1 and last != 0 and is_strict_dot):
                accept = True
            elif is_strict_dot and (last > 0 or part != "") and last < n <= last + MAX_OCR_GAP:
                # Recover from OCR-dropped numbers (including a garbled "1." after an explicit Part
                # heading): require that the missed immediate next number does not appear later in
                # this Part and that n+1 or n+2 confirms the sequence.
                later = {c for c in cand_nums[idx + 1 : seg_end_for_idx[idx]] if c is not None}
                if (last + 1) not in later and ((n + 1) in later or (n + 2) in later):
                    accept = True
            if accept:
                current = DetectedParagraph(part=part, label=str(n), page=page_no, offset=offsets[idx])
                current.add(rest, page_no)
                found.append(current)
                last = n
                continue
        if current is not None:
            current.add(line, page_no)
    # A bare heading line ("CLAIM OF PLAINTIFFS") can trail the last paragraph before a Part; keep it,
    # the user can trim. Drop paragraphs that ended up empty.
    return [p for p in found if p.text]


def version_pages(proceeding, family_id: int, version_id: int) -> tuple[DocumentFamilyVersion, list[tuple[int, str]]]:
    """A register version's stored text as [(page, text)], read through the proceeding's evidence scope."""
    dfv = (
        DocumentFamilyVersion.objects.filter(family__proceeding=proceeding, family_id=family_id, id=version_id)
        .select_related("document_version__evidence_item")
        .first()
    )
    if dfv is None:
        raise Http404("Document version not found.")
    if dfv.document_version_id is None:
        raise ValueError("This version has no digital file (paper only), so there is no text to read.")
    dv = dfv.document_version
    scope.version_or_404(proceeding, dv.evidence_item.label, dv.number)
    run = (
        dv.extraction_runs.filter(status__in=[ExtractionRun.Status.READY, ExtractionRun.Status.NEEDS_REVIEW])
        .order_by("-generation")
        .first()
    )
    if run is None:
        raise ValueError("The file's text is not ready yet. Wait for processing to finish, or use Run OCR.")
    pages: list[tuple[int, str]] = []
    for b in SourceBlock.objects.filter(run=run, page__isnull=False).order_by("page", "order"):
        # One entry per page, so text offsets are offsets into that page's stored text.
        if pages and pages[-1][0] == b.page:
            pages[-1] = (b.page, f"{pages[-1][1]}\n{b.text}")
        else:
            pages.append((b.page, b.text))
    return dfv, pages


def detect_and_store(proceeding, family_id: int, version_id: int, actor) -> dict:
    """Detect paragraphs in a register version's stored text and add the ones not recorded yet.

    The text is read through the proceeding's evidence scope. A paragraph already recorded with the
    same Part and printed number is left as it is, so running it again only fills gaps. New ones are
    placed by where they sit in the PDF and keep their printed number. Paragraphs recorded before
    pages were tracked get their PDF pages filled in.
    """
    from . import paragraph_pages
    from .paragraph_edit import Edit

    dfv, pages = version_pages(proceeding, family_id, version_id)
    detected = detect_paragraphs(pages)
    if not detected:
        raise ValueError(
            "No numbered paragraphs were found in the text. If the text can't be selected or reads "
            "garbled, use Run OCR, or add paragraphs from a selection."
        )
    with transaction.atomic():
        edit = Edit(proceeding, family_id, version_id, actor)
        paragraph_pages.locate(edit.paras, pages)
        printed = {(p.part, p.source_label or p.label) for p in edit.paras}
        in_use = {(p.part, p.label) for p in edit.paras}
        created = 0
        for d in detected:
            if (d.part, d.label) in printed:
                continue
            printed.add((d.part, d.label))
            new = edit.insert(
                {
                    "part": d.part, "text": d.text, "source_label": d.label, "page": d.page,
                    "page_end": d.page_end if d.page_end != d.page else None,
                    "source_offset": d.offset, "page_spans": d.page_spans,
                },
                position=(d.page, d.offset),
            )
            if (d.part, d.label) not in in_use:
                # Keep the printed number; only renumber when it clashes with a label already in use.
                new.label = d.label
                edit.starts.pop()
                in_use.add((d.part, d.label))
            created += 1
        edit.finish()
    parts = sorted({p.part for p in detected if p.part})
    return {"detected": len(detected), "created": created, "skipped": len(detected) - created, "parts": parts}
