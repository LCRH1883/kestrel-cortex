"""Bring a stored reading to the layout reader: the wrapped lines of a PDF joined, and the rows around the scanned blocks."""

import re

from django.db.models import Q
from django.utils import timezone

from . import timeline_layout, timeline_layout_tables, timeline_more_dates
from .timeline_layout_parts import heading_rows, page_lines, spaced

BEFORE, AFTER = 400, 150
_NEW_ENTRY = re.compile(r"\s*(?:[-–—•*·▪]\s|\(?[\dA-Za-z가-힣]{1,3}[.)]\s|[^:：]{1,40}[:：]\s)")


def _continued_action(above, below):
    """A hard line break in dated prose, with the verb and object on opposite sides."""
    if not re.search(r"\b(?:19|20)\d\d(?:년|\b)", above) or re.search(r"\d", below):
        return False
    if re.search(r"\b(?:returned|delivered|received|signed|submitted|sent|paid|filed)$", above):
        return bool(re.match(r"(?:the|a|an|my|our|their)\s+(?!(?:next|following|previous|last|same)\b)[a-z]", below) and below.endswith("."))
    return bool(re.search(r"[가-힣]+[을를]$", above) and re.fullmatch(
        r"[가-힣 ]{1,60}(?:했다|했습니다|보냈다|보냈습니다|받았다|받았습니다)\.", below))


def unwrapped(block):
    """The text of a PDF page with a space where a sentence only ran on to the next line. The length does not change.

    A line was wrapped when the first word of the next line would not have fitted beside it. A row of a table is not a sentence.
    """
    text = block.text
    if block.page is None or not block.words or "\n" not in text:
        return text
    lines = page_lines(block)
    boxes = [(min(w[2] for w in inside), max(w[4] for w in inside)) for _, _, inside in lines if inside]
    if len(boxes) < 2:
        return text
    left, right = min(a for a, _ in boxes), max(b for _, b in boxes)
    full = sum(b > right - .02 for _, b in boxes)
    limit = right if full >= 2 else max(right, 1 - left)
    out = list(text)
    for (begin, end, above), (start, stop, below) in zip(lines, lines[1:], strict=False):
        if not above or not below:
            continue
        last, first = above[-1], below[0]
        height = max(last[5] - last[3], first[5] - first[3])
        gap = first[3] - last[3]
        if not 0 < gap < 2.7 * height or first[2] > left + .5 * (limit - left):
            continue  # another column, a gap between paragraphs or the same line
        space = .25 * height
        if spaced(above, block, 1.3):
            continue  # a row of a table
        following = text[start:stop]
        if _NEW_ENTRY.match(following) or re.match(r"(?:19|20)\d{2}(?:년|[-./])", following):
            continue
        if text[begin:end].rstrip().endswith((".", "!", "?")):
            continue
        # A hard break in exported prose has wider spacing than a soft wrap.
        wrapped = gap < 2.2 * height and last[4] + space + (first[4] - first[2]) > limit
        if wrapped or (
            not spaced(below, block, 1.3) and _continued_action(text[begin:end], following)
        ):
            out[end] = " "
    return "".join(out)


def around(searchable, scanned):
    """The scanned blocks with the ones before and after them, and the headings of the tables they are in."""
    orders = [block.order for block in scanned]
    first, last = min(orders), max(orders)
    wanted = Q(order__lt=8) | Q(order__gte=first - BEFORE, order__lte=last + AFTER)
    if scanned[0].page is not None:
        wanted = Q(order__lt=2) | Q(order__gte=first - 5, order__lte=last + 1)
    for start in heading_rows(block.block_key for block in scanned):
        wanted |= Q(block_key__startswith=start)
    return list(searchable.filter(wanted).order_by("order")[:3000])


def read(reading, searchable, scanned):
    """(Found, {pk: text with wrapped lines joined}) for the blocks of one scan."""
    joined = {block.pk: unwrapped(block) for block in scanned}
    blocks = around(searchable, scanned)
    pages = {block.pk for block in scanned}
    grids = timeline_layout_tables.grids(reading, [block for block in blocks if block.pk in pages])
    today = timezone.localdate().isoformat()
    found = timeline_layout.read(
        [(b.pk, b.page, b.block_key if b.page is None else None, b.block_type, joined.get(b.pk) or unwrapped(b)) for b in blocks],
        grids, limit=today,
        html_cells={b.pk: b.geometry["html_cell"] for b in blocks if b.block_type == "table_cell"
                    and isinstance(b.geometry, dict) and "html_cell" in b.geometry},
    )
    for pk, offers in found.offers.items():
        found.offers[pk] = [offer for offer in offers if timeline_more_dates.on(offer[3])]
    return found, joined
