"""Struck-out and underlined text on a PDF page.

A PDF draws a strike-through or an underline as a thin horizontal rule over or under the letters,
separate from the text. This finds those rules and reports which characters of the page text they
cover, as {"struck": [[start, end], …], "underlined": [[start, end], …]} with the same code-point
offsets as the page's words. Amended pleadings mark removed words struck out and added words
underlined, so readers of the page text need this to tell the two apart.

Only a page with a drawn text layer has rules to find; a scanned page reports nothing.
"""

from bisect import bisect_left

MAX_RULE_HEIGHT = 2.0  # points; a taller box is a shape, not a rule
MIN_RULE_WIDTH = 1.5
EDGE = 0.6  # points a rule may stop short of, or run past, a letter's middle
KINDS = ("struck", "underlined")
MARKS_VERSION = 2  # earlier readings could bridge one unmarked letter or digit


def _rules(page) -> list[tuple[float, float, float]]:
    """Horizontal rules on the page as (y, x0, x1), sorted by y."""
    found = []
    for obj in [*getattr(page, "lines", ()), *getattr(page, "rects", ())]:
        x0, x1, top, bottom = float(obj["x0"]), float(obj["x1"]), float(obj["top"]), float(obj["bottom"])
        if bottom - top <= MAX_RULE_HEIGHT and x1 - x0 >= MIN_RULE_WIDTH:
            found.append((0.5 * (top + bottom), x0, x1))
    return sorted(found)


def _covered(word: dict, x0: float, x1: float) -> tuple[int, int] | None:
    """The run of the word's characters a rule from x0 to x1 covers, as [first, last + 1)."""
    text = word["text"]
    chars = word.get("chars") or []
    if len(chars) == len(text):
        middles = [0.5 * (float(c["x0"]) + float(c["x1"])) for c in chars]
    else:  # no letter boxes (OCR-aligned words): spread the letters evenly over the word
        left, width = float(word["x0"]), (float(word["x1"]) - float(word["x0"])) / max(1, len(text))
        middles = [left + (i + 0.5) * width for i in range(len(text))]
    hit = [i for i, x in enumerate(middles) if x0 - EDGE <= x <= x1 + EDGE]
    return (hit[0], hit[-1] + 1) if hit else None


def merge_ranges(ranges: list[list[int]], text: str) -> list[list[int]]:
    """Join overlapping runs, or adjacent words separated only by a space or line break."""
    out: list[list[int]] = []
    for start, end in sorted(ranges):
        if out and (start <= out[-1][1] or (start == out[-1][1] + 1 and text[start - 1:start].isspace())):
            out[-1][1] = max(out[-1][1], end)
        else:
            out.append([start, end])
    return out


def _bands(word: dict) -> dict[str, tuple[float, float]]:
    """Where a strike-through and an underline of this word would be drawn, as (top, bottom) ranges.

    Both are placed from the baseline: a strike-through crosses the small letters about a third of
    the font size above it, an underline sits just under it. The baseline comes from the letters'
    own text position. A word box cannot stand in for it, because some PDFs' boxes end at the
    baseline and others at the bottom of the descenders. Words without letter boxes (aligned to an
    OCR transcript) fall back to the box, with ranges wide enough for both kinds.
    """
    top, bottom = float(word["top"]), float(word["bottom"])
    chars = word.get("chars") or []
    first = chars[0] if chars else None
    matrix = first.get("matrix") if first else None
    if matrix and abs(matrix[1]) < 1e-6 and abs(matrix[2]) < 1e-6 and matrix[0] > 0 and matrix[3] > 0:
        size = float(first.get("size") or 0) or max(1.0, bottom - top)
        baseline = float(first["top"]) + (float(first["y1"]) - float(matrix[5]))
        if top - 0.5 * size <= baseline <= bottom + 0.5 * size:  # a sane reading; else use the box
            return {"struck": (baseline - 0.45 * size, baseline - 0.15 * size),
                    "underlined": (baseline - 0.02 * size, baseline + 0.28 * size)}
    height = max(1.0, bottom - top)
    return {"struck": (top + 0.35 * height, top + 0.78 * height),
            "underlined": (top + 0.80 * height, bottom + 0.22 * height)}


def page_marks(page, placed: list[tuple[int, dict]], text: str) -> dict:
    """`placed` is [(offset of the word in the page text, pdfplumber word)]."""
    rules = _rules(page)
    marks: dict[str, list[list[int]]] = {kind: [] for kind in KINDS}
    if not rules:
        return marks
    ys = [r[0] for r in rules]
    for offset, word in placed:
        for kind, (low, high) in _bands(word).items():
            for k in range(bisect_left(ys, low), len(rules)):
                y, x0, x1 = rules[k]
                if y > high:
                    break
                run = _covered(word, x0, x1)
                if run:
                    marks[kind].append([offset + run[0], offset + run[1]])
    return {kind: merge_ranges(found, text) for kind, found in marks.items()}


def for_run(run) -> dict[int, dict]:
    """{page: marks} for a reading. A reading made before marks were recorded is read once more
    from its PDF and the result kept on its page blocks; the page text itself is never changed."""
    from . import pdf
    from .models import SourceBlock

    blocks = list(SourceBlock.objects.filter(run=run, page__isnull=False, block_type="page").order_by("page"))
    missing = []
    for b in blocks:
        geometry = b.geometry or {}
        marks = geometry.get("marks")
        if marks is None or (any(marks.values()) and geometry.get("marks_version", 1) < MARKS_VERSION):
            missing.append(b)
    if missing and run.version.kind == "pdf":
        blob = run.rendition.blob if run.rendition_id else run.version.blob
        fresh = {}
        try:
            with pdf._open(blob.path) as doc:
                wanted = {b.page for b in missing}
                for number, page in enumerate(doc.pages, start=1):
                    if number in wanted:
                        fresh[number] = pdf.page_text(page, number, "embedded")
                    page.flush_cache()
        except Exception:  # an unreadable file only means no marks are shown
            fresh = {}
        updated = []
        for b in missing:
            read = fresh.get(b.page)
            # Offsets only mean anything when the text read now is the text that was stored.
            if read is not None and read.text == b.text:
                b.geometry = {**(b.geometry or {}), "marks": read.geometry["marks"], "marks_version": MARKS_VERSION}
                updated.append(b)
        if updated:
            SourceBlock.objects.bulk_update(updated, ["geometry"])
    return {b.page: (b.geometry or {}).get("marks") or _empty() for b in blocks}


def _empty() -> dict:
    return {kind: [] for kind in KINDS}


def without_struck(text: str, struck: list[list[int]], base: int = 0) -> str:
    """`text` (which starts at offset `base` of its page) with struck-out characters left out."""
    keep = [True] * len(text)
    for start, end in struck:
        for i in range(max(0, start - base), min(len(text), end - base)):
            keep[i] = False
    return "".join(ch for ch, kept in zip(text, keep) if kept)
