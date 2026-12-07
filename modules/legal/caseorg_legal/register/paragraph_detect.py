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
from django.db.models import Max
from django.http import Http404

from caseorg_core.documents import scope
from caseorg_core.extraction.models import ExtractionRun, SourceBlock

from .models import DocumentFamilyVersion, ParagraphAnchor

PART_RE = re.compile(r"^\s*part\s+(\d{1,2})\s*[:.\-–—]?\s*(.*?)\s*$", re.IGNORECASE)
PARA_RE = re.compile(r"^\s*(\d{1,3})\s?\.(?:\s+|$)(.*)$")  # "71 . The" happens in extracted text
PAGE_MARK_RE = re.compile(r"^\s*[-–—]?\s*\d{1,3}\s*[-–—]?\s*$")
MAX_PART = 80


@dataclass
class DetectedParagraph:
    part: str
    label: str
    page: int
    lines: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return re.sub(r"[ \t]+", " ", "\n".join(line.strip() for line in self.lines)).strip()


def _part_label(number: str, title: str) -> str:
    title = title.strip()
    if title and title.isupper():
        title = title.capitalize()
    return (f"Part {number}: {title}" if title else f"Part {number}")[:MAX_PART]


def detect_paragraphs(pages: list[tuple[int, str]]) -> list[DetectedParagraph]:
    """`pages` is [(page_number, page_text)] in order. Returns paragraphs in reading order."""
    found: list[DetectedParagraph] = []
    part = ""
    last = 0
    current: DetectedParagraph | None = None
    for page_no, text in pages:
        for raw in (text or "").splitlines():
            line = raw.rstrip()
            if not line.strip() or PAGE_MARK_RE.match(line):
                continue
            m_part = PART_RE.match(line)
            if m_part:
                part = _part_label(m_part.group(1), m_part.group(2))
                current = None  # headings end the running paragraph
                continue
            m_para = PARA_RE.match(line)
            if m_para:
                n = int(m_para.group(1))
                if n == last + 1 or (n == 1 and last != 0):
                    current = DetectedParagraph(part=part, label=str(n), page=page_no, lines=[m_para.group(2)])
                    found.append(current)
                    last = n
                    continue
            if current is not None:
                current.lines.append(line)
    # A bare heading line ("CLAIM OF PLAINTIFFS") can trail the last paragraph before a Part; keep it,
    # the user can trim. Drop paragraphs that ended up empty.
    return [p for p in found if p.text]


def detect_and_store(proceeding, family_id: int, version_id: int, actor) -> dict:
    """Detect paragraphs in a register version's stored text and add the ones not recorded yet.

    The text is read through the proceeding's evidence scope. Existing paragraphs (same Part and
    label) are left as they are, so running it again only fills gaps.
    """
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
    pages = [
        (b.page, b.text)
        for b in SourceBlock.objects.filter(run=run, page__isnull=False).order_by("page", "order")
    ]
    detected = detect_paragraphs(pages)
    if not detected:
        raise ValueError(
            "No numbered paragraphs were found in the text. If the text can't be selected or reads "
            "garbled, use Run OCR, or add paragraphs from a selection."
        )
    with transaction.atomic():
        existing = set(dfv.paragraphs.values_list("part", "label"))
        order = (dfv.paragraphs.aggregate(m=Max("order"))["m"] or 0)
        new = []
        for p in detected:
            if (p.part, p.label) in existing:
                continue
            existing.add((p.part, p.label))
            order += 1
            new.append(
                ParagraphAnchor(
                    family_version=dfv, part=p.part, label=p.label, order=order, text=p.text,
                    page=p.page, created_by=actor,
                )
            )
        ParagraphAnchor.objects.bulk_create(new)
    parts = sorted({p.part for p in detected if p.part})
    return {"detected": len(detected), "created": len(new), "skipped": len(detected) - len(new), "parts": parts}
