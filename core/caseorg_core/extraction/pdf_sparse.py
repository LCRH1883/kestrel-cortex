"""Retry sparse, fully scanned PDFs that look like columns or missing form rows."""

import re
from collections import Counter


def _gaps(page, *, include_column_returns=False):
    return sum(1 for left, right in zip(page.words, page.words[1:])
               if right[2] - left[4] > .08 and (abs(right[3] - left[3]) < .015
                                                or include_column_returns and right[3] < left[3]))


def needs_layout(pages):
    # Automatic segmentation can lose dense text or misread Hangul as
    # vertical writing. Only retry short documents with a consistent signal.
    return 0 < len(pages) <= 20 and all(
        not re.search(r"[가-힣]{3}", p.text) and (len(p.text.split()) <= 5
                                              or _gaps(p, include_column_returns=True) >= 2)
        for p in pages
    )


def improves_layout(pages, retry):
    if len(pages) != len(retry):
        return False
    improved = False
    for old, new in zip(pages, retry, strict=True):
        if not new.words or (old.width, old.height, old.rotation) != (new.width, new.height, new.rotation):
            return False
        # Columns can reorder but must retain amounts, dates and repeated words.
        if _tokens(old.text) - _tokens(new.text):
            return False
        old_gaps, new_gaps = _gaps(old), _gaps(new)
        if old_gaps >= 2 and new_gaps < old_gaps:
            improved = True
        if len(old.text.split()) <= 5 and len(new.text.split()) >= len(old.text.split()) + 5:
            improved = True
    return improved


def _tokens(text):
    return Counter(re.findall(r"\d+(?:[.,]\d+)*|[$£€₩]|[^\W\d_]{4,}|\b(?:no|not|nor|if|by|usd|cad|eur|gbp|krw)\b", text.casefold()))


def split_cells(lines, width):
    """Separate aligned labels and values without moving or editing any ink."""
    cuts = []
    for line in lines:
        gaps = [i for i in range(1, len(line))
                if float(line[i][1]["x0"]) - float(line[i - 1][1]["x1"]) > width * .08]
        if len(gaps) == 1:
            cuts.append((line, gaps[0]))
    if len(cuts) < 3:
        return
    positions = [float(line[i][1]["x0"]) for line, i in cuts]
    if max(positions) - min(positions) > width * .03:
        return
    for line, index in cuts:
        if line[0][0]:
            line[0] = ("\n\n", line[0][1])
        line[index] = ("\n\n", line[index][1])

    # A tiled form can be emitted as two headings, then two values.
    # Require repeated short/long row pairs and a wider gap between cards.
    if len(cuts) % 2 or len(cuts) < 4 or len(lines) - len(cuts) > 1:
        return
    if not all(row is line for (row, _), line in zip(cuts, lines[-len(cuts):])):
        return
    if min(positions) - float(cuts[0][0][0][1]["x0"]) < .32 * width:
        return
    tops = [float(row[0][1]["top"]) for row, _ in cuts]
    steps = [b - a for a, b in zip(tops, tops[1:])]
    if min(steps) <= 0 or min(steps[1::2]) < 1.5 * max(steps[::2]):
        return
    ordered = []
    for (titles, a), (values, b) in zip(cuts[::2], cuts[1::2]):
        if max(a, len(titles) - a) > 3 or min(b, len(values) - b) <= 3:
            return
        ordered.extend([titles[:a], values[:b], titles[a:], values[b:]])
    lines[-len(cuts):] = ordered
