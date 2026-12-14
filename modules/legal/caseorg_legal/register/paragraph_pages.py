"""PDF pages for register paragraphs: a paragraph's page is the PDF page its text sits on.

Each paragraph keeps `page_spans`, [[offset in its text, PDF page], …], so splitting or merging
text can work out the page of every piece. `page` / `page_end` follow the spans unless the user
corrected the page by hand (`page_manual`). Paragraphs recorded before spans existed are found in
the stored page text (read through the evidence scope) to fill them in.
"""

import re

from .models import ParagraphAnchor

_WORD = re.compile(r"\S+")


def page_at(spans: list, offset: int, fallback: int | None) -> int | None:
    """The PDF page at a point in the paragraph text."""
    page = fallback
    for at, pg in spans or []:
        if at <= offset:
            page = pg
        else:
            break
    return page


def offset_on_page(spans: list, start: int, fallback: int | None, parent_offset: int | None) -> int | None:
    """Where text[start:] begins on its PDF page, counted like `source_offset` (characters into the page text).

    On the paragraph's first page that is the paragraph's own offset plus `start`. On a later page the
    text carries on from the top, so it is the distance from where the paragraph reached that page
    (a running header there is not counted, which only matters against other paragraphs on that page).
    It is approximate: a printed label dropped from the start of the text isn't counted either. That is
    fine for its one use, putting paragraphs in PDF order.
    """
    first = spans[0][1] if spans else fallback
    at_page, page = 0, first
    for at, pg in spans or []:
        if at <= start:
            at_page, page = at, pg
    if page == first:
        return None if parent_offset is None else parent_offset + start
    return start - at_page


def slice_spans(spans: list, start: int, end: int, fallback: int | None, shift: int = 0) -> list[list[int]]:
    """Spans for text[start:end], re-based to 0, after `shift` leading characters were dropped from it."""
    first = page_at(spans, start, fallback)
    out: list[list[int]] = [[0, first]] if first else []
    for at, pg in spans or []:
        if start < at < end:
            rel = max(0, at - start - shift)
            if out and out[-1][0] == rel:
                out[-1][1] = pg
            elif not out or out[-1][1] != pg:
                out.append([rel, pg])
    return out


def join_spans(first: ParagraphAnchor, second: ParagraphAnchor, gap: int = 1) -> list[list[int]]:
    """Spans of first.text + "\n" + second.text."""
    a = list(first.page_spans or ([[0, first.page]] if first.page else []))
    base = len(first.text) + gap
    for at, pg in second.page_spans or ([[0, second.page]] if second.page else []):
        if not a or a[-1][1] != pg:
            a.append([at + base, pg])
    return a


def apply_spans(p: ParagraphAnchor) -> None:
    """Set page / page_end from the spans, unless the page was set by hand."""
    if p.page_manual or not p.page_spans:
        return
    p.page = p.page_spans[0][1]
    last = p.page_spans[-1][1]
    p.page_end = last if last != p.page else None


def _words_pattern(words: list[str]) -> re.Pattern:
    return re.compile(r"\s+".join(re.escape(w) for w in words))


def locate(paras: list[ParagraphAnchor], pages: list[tuple[int, str]]) -> int:
    """Fill in spans (and page, offset) for paragraphs that have none, by finding their lines in the page text.

    Searches forward through the document, so repeated wording resolves to the next occurrence.
    Returns how many paragraphs were located. A paragraph whose first line can't be found is left alone.
    """
    located = 0
    cursor = (0, 0)  # (index into pages, offset) after the last match
    for p in paras:
        if p.page_spans or p.kind == ParagraphAnchor.Kind.HEADING or not p.text.strip():
            continue
        lines = [ln for ln in p.text.split("\n") if ln.strip()]
        spans: list[list[int]] = []
        offset_in_text = 0
        first_hit: tuple[int, int] | None = None
        pos = cursor
        for line in lines:
            words = _WORD.findall(line)[:8]
            hit = _find(pages, _words_pattern(words), pos) if words else None
            line_at = p.text.find(line, offset_in_text)
            offset_in_text = max(offset_in_text, line_at if line_at >= 0 else offset_in_text)
            if hit is None:
                if first_hit is None:
                    break
                continue
            page_idx, start, end = hit
            if first_hit is None:
                first_hit = (page_idx, start)
            page_no = pages[page_idx][0]
            if not spans or spans[-1][1] != page_no:
                spans.append([offset_in_text if spans else 0, page_no])
            pos = (page_idx, end)
        if first_hit is None:
            continue
        p.page_spans = spans
        p.source_offset = first_hit[1]
        apply_spans(p)
        cursor = pos
        located += 1
    return located


def fill_offsets(paras: list[ParagraphAnchor], pages: list[tuple[int, str]]) -> int:
    """Find where on its page each paragraph without an offset starts, from its first words.

    Searches forward from the paragraph before it on the same page, so repeated wording resolves in
    document order. Returns how many were found; the rest keep no offset.
    """
    by_page = dict(pages)
    found, last = 0, (None, 0)  # (page, offset) of the previous paragraph
    for p in paras:
        if p.source_offset is None and p.page and by_page.get(p.page):
            words = _WORD.findall(p.text)[:8]
            start = last[1] if last[0] == p.page else 0
            m = _words_pattern(words).search(by_page[p.page], start) if words else None
            if m:
                p.source_offset = m.start()
                found += 1
        if p.page and p.source_offset is not None:
            last = (p.page, p.source_offset)
    return found


def _find(pages: list[tuple[int, str]], pattern: re.Pattern, pos: tuple[int, int]) -> tuple[int, int, int] | None:
    page_idx, offset = pos
    for idx in range(page_idx, len(pages)):
        m = pattern.search(pages[idx][1] or "", offset if idx == page_idx else 0)
        if m:
            return idx, m.start(), m.end()
    return None


def page_count(pages: list[tuple[int, str]]) -> int:
    return max((pg for pg, _t in pages), default=0)
