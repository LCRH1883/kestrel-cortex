"""Find the numbered paragraphs of a filed pleading in its stored (extracted or OCR) text.

BC Supreme Court pleadings (Forms 1, 2, 3 …) print "Part 1: STATEMENT OF FACTS" style headings
and number paragraphs "1.", "2." …, sometimes restarting at 1 in a later Part. Sub-items such as
"(a)" stay inside their paragraph. A number is only taken as a new paragraph when it continues
the sequence (or restarts it at 1), so stray numbers in addresses, dates and amounts are not
mistaken for paragraphs. When a number is missed, the numbering is picked up again from the next
numbers that follow on from each other, so one missed number never swallows the rest of the Part. The result is a proposal: callers store it as ParagraphAnchors that the
user can correct.
"""

import re
from collections import defaultdict
from dataclasses import dataclass, field

from django.db import transaction
from django.http import Http404

from caseorg_core.documents import scope
from caseorg_core.extraction import pdf_marks
from caseorg_core.extraction.models import ExtractionRun, SourceBlock

from .models import DocumentFamilyVersion
from .paragraph_lines import PAGE_MARK_RE as PAGE_MARK_RE, read_lines

MAX_OCR_GAP = 15


@dataclass
class DetectedParagraph:
    part: str
    label: str
    page: int
    lines: list[str] = field(default_factory=list)
    line_pages: list[int] = field(default_factory=list)
    offset: int | None = None  # where the paragraph's first line starts in its page's text

    kept: list[str] = field(default_factory=list)  # each line without its struck-out characters

    def add(self, line: str, page: int, kept: str | None = None) -> None:
        self.lines.append(line)
        self.line_pages.append(page)
        self.kept.append(line if kept is None else kept)

    @property
    def said(self) -> str:
        """What the paragraph says now: its text without what the PDF prints struck out."""
        lines = (re.sub(r"[ \t]+", " ", line.strip()) for line in self.kept)
        return "\n".join(line for line in lines if line)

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


def _first_at(nums: list[tuple[int, ...]], start: int, end: int, wanted: set[int]) -> int | None:
    return next((k for k in range(start, end) if wanted.intersection(nums[k])), None)


def _gap_is_real(nums: list[tuple[int, ...]], idx: int, end: int, last: int, n: int) -> bool:
    """A jump from `last` to `n` is taken when the numbering carries on from `n` before `last + 1` turns up."""
    confirm = _first_at(nums, idx + 1, end, {n + 1, n + 2})
    if confirm is None:
        return False
    missed = _first_at(nums, idx + 1, end, {last + 1})
    return missed is None or confirm < missed


def _restart_is_real(nums: list[tuple[int, ...]], idx: int, end: int, last: int) -> bool:
    """A "1." in the middle of a Part restarts the numbering unless the old numbering resumes after it.

    A numbered list inside paragraph 20 ("1.", "2.", "3.") is followed by "21."; a real restart
    (a Part whose heading was not read) counts on past where the old numbering stopped.
    """
    reached = 1
    for k in range(idx + 1, end):
        if reached + 1 in nums[k]:
            reached += 1
        elif last + 1 in nums[k]:
            return False
    return True


def detect_paragraphs(pages: list[tuple[int, str]], marks: dict[int, dict] | None = None) -> list[DetectedParagraph]:
    """`pages` is [(page_number, page_text)] in order. Returns paragraphs in reading order.

    `marks` is {page: {"struck": [[start, end], …], …}} when the PDF's struck-out text is known."""
    struck = {pg: (found or {}).get("struck") or [] for pg, found in (marks or {}).items()}
    entries = read_lines(pages, struck)
    nums = [() if entry.suffix else entry.numbers for entry in entries]
    # Look ahead within the current Part only when confirming a gap or a restart.
    seg_end_for_idx = [len(entries)] * len(entries)
    end = len(entries)
    for idx in range(len(entries) - 1, -1, -1):
        if entries[idx].part is not None:
            end = idx
        seg_end_for_idx[idx] = end

    found: list[DetectedParagraph] = []
    part = ""
    last = 0
    suffix = ""
    removed_through = 0
    current: DetectedParagraph | None = None
    after_heading = False
    for idx, entry in enumerate(entries):
        if entry.part is not None:
            part = entry.part
            current = None
            after_heading = True
            suffix, removed_through = "", 0
            continue
        if entry.removed == removed_through + 1:
            removed_through = entry.removed

        if entry.numbers:
            is_strict = entry.punctuation not in (":", ",")
            end = seg_end_for_idx[idx]
            accepted = None
            for n in entry.numbers:
                if entry.suffix:
                    # Inserted 4A, 4B leave the next main number at 5.
                    expected = chr(ord(suffix) + 1) if suffix else "A"
                    if current and n == last and entry.suffix.upper() == expected:
                        accepted = n
                elif n == last + 1 or (is_strict and removed_through > last and n == removed_through + 1):
                    accepted = n
                elif current is not None and entry.replaced == last + 1 and n == last + 2:
                    accepted = n  # The old number confirms a renumbering even at the end of a scan.
                elif current is None and is_strict and entry.sequence_start:
                    accepted = n  # an excerpt starting high, confirmed by consecutive labels
                elif n == 1 and last != 0 and is_strict:
                    if after_heading or _restart_is_real(nums, idx, end, last):
                        accepted = n
                elif is_strict and (last > 0 or part != "") and last < n <= last + MAX_OCR_GAP:
                    # A number was missed (dropped by OCR, struck out in an amended pleading, or a
                    # garbled "1." after a Part heading): carry on from here when the numbers that
                    # follow confirm it.
                    if _gap_is_real(nums, idx, end, last, n):
                        accepted = n
                if accepted is not None:
                    break
            if accepted is not None:
                current = DetectedParagraph(part=part, label=f"{accepted}{entry.suffix}", page=entry.page, offset=entry.offset)
                rest = entry.text[entry.cut:]
                live = pdf_marks.without_struck(rest, struck.get(entry.page, []), entry.offset + entry.cut)
                current.add(rest, entry.page, live)
                found.append(current)
                last = accepted
                suffix, removed_through = entry.suffix.upper(), last
                after_heading = False
                continue
        if current is not None:
            # Only leave a subheading out when the next line continues the numbering.
            if entry.heading_lines and last + 1 in nums[idx + entry.heading_lines]:
                continue
            current.add(entry.text, entry.page, entry.live)
    return [p for p in found if p.text]


def version_run(proceeding, family_id: int, version_id: int) -> tuple[DocumentFamilyVersion, ExtractionRun]:
    """A register version's current reading, reached through the proceeding's evidence scope."""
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
    scope.require_version(proceeding, dv)
    run = (
        dv.extraction_runs.filter(status__in=[ExtractionRun.Status.READY, ExtractionRun.Status.NEEDS_REVIEW])
        .order_by("-generation")
        .first()
    )
    if run is None:
        raise ValueError("The file's text is not ready yet. Wait for processing to finish, or use Run OCR.")
    return dfv, run


def version_pages(proceeding, family_id: int, version_id: int) -> tuple[DocumentFamilyVersion, list[tuple[int, str]]]:
    """A register version's stored text as [(page, text)], read through the proceeding's evidence scope."""
    dfv, run = version_run(proceeding, family_id, version_id)
    return dfv, reading_pages(run)


def version_marks(proceeding, family_id: int, version_id: int) -> dict[int, dict]:
    """Struck-out and underlined text of a register version's pages, read through the same scope.
    A reading made before these were recorded has its PDF read for them once, here."""
    try:
        return pdf_marks.for_run(version_run(proceeding, family_id, version_id)[1])
    except (ValueError, Http404):
        return {}


def reading_marks(run: ExtractionRun) -> dict[int, dict]:
    """Struck-out and underlined text of a permitted reading's pages (see `version_marks`)."""
    return pdf_marks.for_run(run)


def without_struck_pages(pages: list[tuple[int, str]], marks: dict[int, dict]) -> list[tuple[int, str]]:
    """The pages with struck-out characters blanked, so every offset stays where it was. For readers
    that must not take removed wording for the pleading's own, such as an AI model."""
    out = []
    for page, text in pages:
        chars = list(text)
        for start, end in (marks.get(page) or {}).get("struck") or []:
            for i in range(max(0, start), min(len(chars), end)):
                if not chars[i].isspace():
                    chars[i] = " "
        out.append((page, "".join(chars)))
    return out


def reading_pages(run: ExtractionRun) -> list[tuple[int, str]]:
    """Assemble a permitted reading's pages without mixing extraction generations."""
    pages: list[tuple[int, str]] = []
    for b in SourceBlock.objects.filter(run=run, page__isnull=False).order_by("page", "order"):
        # One entry per page, so text offsets are offsets into that page's stored text.
        if pages and pages[-1][0] == b.page:
            pages[-1] = (b.page, f"{pages[-1][1]}\n{b.text}")
        else:
            pages.append((b.page, b.text))
    return pages


def insert_detected(edit, detected: DetectedParagraph, *, keep_label: bool):
    """Insert at the printed location, keeping the printed label when it is free."""
    d = detected
    new = edit.insert(
        {
            "part": d.part, "text": d.text, "source_label": d.label, "page": d.page,
            "page_end": d.page_end if d.page_end != d.page else None,
            "source_offset": d.offset, "page_spans": d.page_spans,
        },
        position=(d.page, d.offset),
    )
    if keep_label:
        new.label = d.label
        edit.starts.pop()
    return new


class RecordedParagraphs:
    """Find saved rows even when a clearer heading now precedes the same printed number.

    Keep the reviewer's heading, corrections and links. A number alone can be repeated
    in another Division, so a changed heading requires the original page and offset.
    """

    def __init__(self, rows):
        self.by_name = defaultdict(list)
        self.by_place = defaultdict(list)
        for row in rows:
            label = row.source_label or row.label
            self.by_name[row.part, label].append(row)
            page = row.page_spans[0][1] if row.page_spans else row.page
            if page and row.source_offset is not None:
                self.by_place[page, row.source_offset, label].append(row)

    def at(self, part, label, page, offset):
        named = self.by_name.get((part, label), [])
        positioned = self.by_place.get((page, offset, label), [])
        return [*named, *(row for row in positioned if row.part != part)]


def detect_and_store(proceeding, family_id: int, version_id: int, actor) -> dict:
    """Detect paragraphs in a register version's stored text and add the ones not recorded yet.

    The text is read through the proceeding's evidence scope. A paragraph already recorded with the
    same Part and printed number is kept, so running it again only fills gaps; one that an earlier
    run had run together with the paragraphs after it is cut back to its own text. New ones are
    placed by where they sit in the PDF and keep their printed number. Paragraphs recorded before
    pages were tracked get their PDF pages filled in.
    """
    from . import paragraph_marks, paragraph_pages
    from .paragraph_edit import Edit

    _, run = version_run(proceeding, family_id, version_id)
    pages, marks = reading_pages(run), reading_marks(run)
    detected = detect_paragraphs(pages, marks)
    if not detected:
        raise ValueError(
            "No numbered paragraphs were found in the text. If the text can't be selected or reads "
            "garbled, use Run OCR, or add paragraphs from a selection."
        )
    with transaction.atomic():
        edit = Edit(proceeding, family_id, version_id, actor)
        paragraph_pages.locate(edit.paras, pages)
        recorded = RecordedParagraphs(edit.paras)
        printed = set()
        in_use = {(p.part, p.label) for p in edit.paras}
        created = 0
        trimmed = 0
        for d in detected:
            key = (d.part, d.label)
            if key in printed:
                continue
            printed.add(key)
            matches = recorded.at(d.part, d.label, d.page, d.offset)
            if matches:
                # An earlier run may have swallowed the paragraphs after this one; cut it back to its own text.
                old = matches[0] if len(matches) == 1 else None
                if (old is not None and not old.corrected_text and not old.left_out
                        and not paragraph_marks.is_manual(old) and old.text.startswith(d.text + "\n")):
                    old.text, old.page_spans = d.text, d.page_spans
                    paragraph_pages.apply_spans(old)
                    trimmed += 1
                continue
            insert_detected(edit, d, keep_label=key not in in_use)
            in_use.add(key)
            created += 1
        edit.finish(reading=(pages, marks))
    parts = sorted({p.part for p in detected if p.part})
    return {"detected": len(detected), "created": created, "skipped": len(detected) - created, "trimmed": trimmed,
            "parts": parts}
