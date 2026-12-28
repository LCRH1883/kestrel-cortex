"""Load one reading as the words the common-origin check compares: the item's own text and what it quotes."""

from __future__ import annotations

from dataclasses import dataclass, field

from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.models import ExtractionRun, SourceBlock

from . import origin_quotes, origin_text
from .origin_compare import Doc
from .origin_quotes import Quote

Kind = DocumentVersion.Kind
# Chats have their own comparison; spreadsheets and archives are tables or containers, not prose.
KINDS = (Kind.PDF, Kind.DOCX, Kind.HTML, Kind.MARKDOWN, Kind.IMAGE, Kind.EMAIL)
MAX_CHARS = 200_000


@dataclass
class Reading:
    version: DocumentVersion
    run: ExtractionRun
    own: Doc
    quotes: list[tuple[Quote, Doc]] = field(default_factory=list)
    ocr: bool = False
    bare: bool = False  # an email with no words of its own: only what it passes on

    @property
    def email(self) -> bool:
        return self.version.kind == Kind.EMAIL

    def prints(self) -> tuple[list[int], list[int]]:
        quoted = [h for _, doc in self.quotes for h in doc.hashes]
        return origin_text.sample(self.own.hashes), origin_text.sample(quoted)


def _lines(run: ExtractionRun):
    """(lines, any OCR): sections when the reading has them, otherwise pages. An email's header is left out."""
    blocks = run.blocks.exclude(text="")
    sections = blocks.filter(page__isnull=True)
    chosen = sections if sections.exists() else blocks.filter(page__isnull=False)
    lines, used, ocr = [], 0, False
    rows = chosen.order_by("order", "pk").values_list("pk", "text", "page", "origin", "geometry")
    for pk, text, page, origin, geometry in rows.iterator():
        if (geometry or {}).get("segment") == "header":
            continue
        ocr = ocr or origin == SourceBlock.Origin.OCR
        found = origin_text.lines_of(pk, text[:MAX_CHARS - used], page)
        lines += found
        if page is None and (geometry or {}).get("segment") is None:
            lines.append(origin_text.Line("", pk, len(text)))  # paragraphs of a document stay apart
        used += len(text)
        if used >= MAX_CHARS:
            break
    return lines, ocr


def load(version: DocumentVersion, run: ExtractionRun) -> Reading:
    lines, ocr = _lines(run)
    email = version.kind == Kind.EMAIL
    own, quotes = origin_quotes.split(lines)

    def doc(rows) -> Doc:
        return Doc(origin_text.tokens(origin_text.clean(rows)), email=email, ocr=ocr)

    parts = [(q, doc(q.lines)) for q in quotes]
    body = doc(own) if email else doc(lines)
    bare = email and body.weight < 6 and bool(parts)
    if bare:
        body = doc(lines)  # a bare forward: what it passes on is all it says
    return Reading(version, run, body, [(q, d) for q, d in parts if d.weight], ocr, bare)


def pieces(tokens, span: tuple[int, int]) -> list[list[int]]:
    """A token range as [block, start, end] slices of the reading."""
    out: list[list[int]] = []
    for token in tokens[slice(*span)]:
        if out and out[-1][0] == token.block:
            out[-1][2] = max(out[-1][2], token.end)
        else:
            out.append([token.block, token.start, token.end])
    return out
