"""Struck-out and underlined text of register paragraphs, for showing an amended pleading as printed.

The PDF's marks are kept per page (core `extraction.pdf_marks`), in page-text offsets. A paragraph's
text is its page lines with the printed number dropped and spacing tidied, so each line is found
again in the page text and the marks are moved onto it. The result is kept on the paragraph
(`ParagraphAnchor.marks`) and worked out again whenever the paragraphs are edited, so readers of a
paragraph never need the PDF. Marks a person set by hand (`manual`) are never worked out again:
they follow the text through a split or a merge instead. Text typed or corrected by hand that is
not in the page text simply has no marks.
"""

import re

from django.db.models import Q

from caseorg_core.extraction import pdf_marks
from caseorg_core.extraction.models import SourceBlock

from .models import ParagraphAnchor
from .paragraph_pages import page_at

_WORD = re.compile(r"\S+")
_NUMBER = re.compile(r"\d+")
NEAR = 200  # characters a paragraph's first words may sit past its recorded start
Reading = tuple[list[tuple[int, str]], dict[int, dict]]


def stored(run) -> Reading:
    """([(page, text)], {page: marks}) of a reading, or ([], {}) when none of its pages has marks."""
    rows = list(
        SourceBlock.objects.filter(run=run, page__isnull=False, block_type="page")
        .order_by("page", "order").values_list("page", "geometry")
    )
    marks = {page: geometry["marks"] for page, geometry in rows if any((geometry or {}).get("marks", {}).values())}
    if not marks:
        return [], {}
    texts = SourceBlock.objects.filter(run=run, page__isnull=False, block_type="page").order_by("page", "order")
    return list(texts.values_list("page", "text")), marks


def _moved(ranges: list[list[int]], pairs: list[tuple[int, int, int]]) -> list[list[int]]:
    """Page ranges moved onto paragraph text; `pairs` is [(offset in page, offset in paragraph, length)] per word."""
    out = []
    for start, end in ranges:
        for on_page, in_text, size in pairs:
            a, b = max(start, on_page), min(end, on_page + size)
            if a < b:
                out.append([in_text + a - on_page, in_text + b - on_page])
    return out


def _review_start(p: ParagraphAnchor, pages: list[tuple[int, str]]) -> tuple[int, int] | None:
    """Older or hand-entered rows can lack a position. Use only a unique start on the known page.

    The rows being projected are a subset, so their order cannot disambiguate repeated wording.
    Leave the stored anchor (also used to check outstanding suggestions) untouched.
    """
    page = p.page or page_at(p.page_spans, 0, None)
    if page is not None and p.source_offset is not None:
        return page, p.source_offset
    words = _WORD.findall(next((line for line in p.text.splitlines() if line.strip()), ""))
    if not words:
        return None
    pattern = re.compile(r"(?<!\w)" + r"\s+".join(map(re.escape, words)) + r"(?!\w)")
    found = None
    for number, text in pages:
        if page is not None and number != page:
            continue
        for match in pattern.finditer(text):
            if found is not None:
                return None
            found = number, match.start()
    return found


def _positions(p: ParagraphAnchor, pages: list[tuple[int, str]], index: dict[int, int],
               start: tuple[int, int] | None = None):
    """Locate printed words once, for moving marks from the page or back onto it."""
    page, pos = start or (p.page, p.source_offset)
    if page not in index or pos is None or not p.text:
        return {}, None
    at_page = index[page]
    pairs: dict[int, list[tuple[int, int, int]]] = {}
    first_hit = None
    offset = 0
    for line in p.text.split("\n"):
        words = list(_WORD.finditer(line))
        if words:
            pattern = re.compile(r"\s+".join(re.escape(w.group()) for w in words))
            hit = None
            recorded = None if p.page_manual else page_at(p.page_spans, offset, None)
            candidates = (index.get(recorded, -1),) if recorded is not None else (at_page, at_page + 1)
            for k in candidates:
                if at_page <= k < len(pages):
                    hit = pattern.search(pages[k][1], pos if k == at_page else 0)
                    if hit:
                        at_page = k
                        break
            if hit and first_hit is None and (at_page != index[page] or hit.start() - pos > NEAR):
                break  # the paragraph is not where it was recorded: no marks rather than wrong ones
            if hit:
                if first_hit is None:
                    first_hit = (at_page, hit.start())
                found = _WORD.finditer(hit.group())
                pairs.setdefault(pages[at_page][0], []).extend(
                    (hit.start() + f.start(), offset + w.start(), len(w.group())) for w, f in zip(words, found)
                )
                pos = hit.end()
        offset += len(line) + 1
    return pairs, first_hit


def for_paragraphs(paras: list[ParagraphAnchor], pages: list[tuple[int, str]], marks: dict[int, dict]) -> dict[int, dict]:
    """{paragraph id: {"struck": […], "underlined": […], "old_label": "6", "label_added": True}} for
    paragraphs with any marks. Ranges are code-point offsets into the paragraph's `text`."""
    index = {page: i for i, (page, _text) in enumerate(pages)}
    out: dict[int, dict] = {}
    for p in paras:
        pairs, first_hit = _positions(p, pages, index)
        row = {
            kind: pdf_marks.merge_ranges(
                [r for page, moved in pairs.items() for r in _moved(marks.get(page, {}).get(kind, []), moved)], p.text,
            )
            for kind in pdf_marks.KINDS
        }
        if first_hit and first_hit[0] == index[p.page] and p.kind == ParagraphAnchor.Kind.PARAGRAPH:
            row.update(_number_marks(pages[first_hit[0]][1], marks.get(p.page, {}), p.source_offset, first_hit[1]))
        if any(row.values()):
            out[p.id] = row
    return out


def _number_marks(text: str, marks: dict, start: int, end: int) -> dict:
    """What the printed number in text[start:end] (before the paragraph's words) says about itself."""
    if end <= start or end - start > 40 or "\n" in text[start:end]:
        return {}
    old, added = "", False
    for m in _NUMBER.finditer(text, start, end):
        if any(a <= m.start() and m.end() <= b for a, b in marks.get("struck", [])):
            old = old or m.group()
        elif any(a < m.end() and b > m.start() for a, b in marks.get("underlined", [])):
            added = True
    return {"old_label": old, "label_added": added}


def is_manual(p: ParagraphAnchor) -> bool:
    return bool((p.marks or {}).get("manual"))


def reviewed_rows(version) -> list[ParagraphAnchor]:
    return list(version.paragraphs.filter(Q(left_out=True) | Q(marks__manual=True) | ~Q(corrected_text="")))


def reviewed_marks(reviewed: list[ParagraphAnchor], pages: list[tuple[int, str]], marks: dict[int, dict]) -> dict[int, dict]:
    """Omit left-out rows and hand strikes from suggestion input. Do not change the PDF marks.

    Map words, not character counts across a run of spaces. Where a new reading no longer
    lines up with a marked passage, withhold its pages rather than guessing its location.
    """
    if not reviewed:
        return marks
    result = {page: {**row, "struck": list(row.get("struck") or [])} for page, row in marks.items()}
    index = {page: i for i, (page, _) in enumerate(pages)}
    for p in reviewed:
        hidden = [[0, len(p.text)]] if p.left_out else (p.marks or {}).get("struck", [])
        if not hidden:
            continue
        start = _review_start(p, pages)
        pairs = _positions(p, pages, index, start)[0] if start else {}
        covered = 0
        for page, moved in pairs.items():
            spans = _moved(hidden, [(b, a, size) for a, b, size in moved])
            result.setdefault(page, {"struck": []})["struck"].extend(spans)
            covered += sum(b - a for a, b in spans)
        if covered < sum(len("".join(p.text[a:b].split())) for a, b in hidden):
            for page, text in pages:
                if p.page not in index or p.page <= page <= (p.page_end or p.page):
                    result.setdefault(page, {})["struck"] = [[0, len(text)]]
    return result


def refresh(proceeding, dfv, paras: list[ParagraphAnchor], *, only_missing: bool = False,
            reading: Reading | None = None) -> None:
    """Set `marks` on every paragraph that a person has not marked by hand, from the PDF's marks.
    `only_missing` leaves alone the ones already worked out. Read through the proceeding's evidence
    scope, or reuse the permitted pages and marks already used to detect the paragraphs."""
    from django.http import Http404

    from .paragraph_detect import version_run

    if reading is None:
        try:
            reading = stored(version_run(proceeding, dfv.family_id, dfv.id)[1])
        except (ValueError, Http404):
            reading = [], {}
    pages, marks = reading
    auto = [p for p in paras if not is_manual(p) and (p.marks is None or not only_missing)]
    found = for_paragraphs(auto, pages, marks) if marks else {}
    for p in auto:
        p.marks = found.get(p.id) or {}


def strike(p: ParagraphAnchor, start: int, end: int, on: bool) -> None:
    """Strike out text[start:end] by hand, or take a strike-out off it."""
    size = len(p.text)
    start, end = max(0, start), min(size, end)
    if start >= end:
        raise ValueError("Select the words to strike out.")
    marks = dict(p.marks or {})
    struck = [list(r) for r in marks.get("struck") or []]
    if on:
        struck.append([start, end])
    else:
        struck = [piece for a, b in struck for piece in ([a, min(b, start)], [max(a, end), b]) if piece[0] < piece[1]]
    p.marks = {**marks, "struck": _joined_ranges(struck), "underlined": marks.get("underlined") or [], "manual": True}


def _joined_ranges(ranges: list[list[int]]) -> list[list[int]]:
    out: list[list[int]] = []
    for start, end in sorted(ranges):
        if out and start <= out[-1][1]:
            out[-1][1] = max(out[-1][1], end)
        else:
            out.append([start, end])
    return out


def sliced(marks: dict | None, start: int, end: int, shift: int, first: bool) -> dict | None:
    """Hand-set marks for text[start:end] after `shift` leading characters were dropped from it."""
    if not marks or not marks.get("manual"):
        return marks if first else None
    base = start + shift
    out = {
        kind: [[max(a, base) - base, min(b, end) - base] for a, b in marks.get(kind) or [] if max(a, base) < min(b, end)]
        for kind in pdf_marks.KINDS
    }
    if first:
        out.update({k: marks[k] for k in ("old_label", "label_added") if k in marks})
    return {**out, "manual": True}


def joined(first: ParagraphAnchor, second: ParagraphAnchor, base: int) -> dict | None:
    """Marks of first.text joined to second.text (which starts at `base`), when either was set by hand."""
    if not (is_manual(first) or is_manual(second)):
        return first.marks
    a, b = first.marks or {}, second.marks or {}
    out = {kind: (a.get(kind) or []) + [[s + base, e + base] for s, e in b.get(kind) or []] for kind in pdf_marks.KINDS}
    out.update({k: a[k] for k in ("old_label", "label_added") if k in a})
    return {**out, "manual": True}


def shown(p: ParagraphAnchor) -> dict | None:
    """The marks worth sending to the screen, or None when there are none."""
    marks = p.marks or {}
    if not any(marks.get(k) for k in (*pdf_marks.KINDS, "old_label", "label_added", "manual")):
        return None
    return {**marks, **{kind: marks.get(kind) or [] for kind in pdf_marks.KINDS}}
