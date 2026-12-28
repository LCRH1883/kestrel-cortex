"""The numbered paragraphs of an order, also when a scan misread a number or put two paragraphs on one line. No database."""

from __future__ import annotations

import re

from caseorg_legal.register.paragraph_detect import detect_paragraphs

# Reasons number their paragraphs [1]; the shared reader of paragraphs knows "1." only.
_BRACKETED = re.compile(r"^([ \t]*)\[(\d{1,3})\](?=[ \t])", re.M)
# "… stop work. 5. The defendant shall …": text read from a scan can put two paragraphs on one line.
_NUMBERED = re.compile(r"(?:^[ \t]*|(?<=[.;])(?<!\b[Nn]o\.)(?P<inline>[ \t]))(?P<n>\d{1,3})\.[ \t]+(?=[A-Z])", re.M)
_FIRST = re.compile(r"^[ \t]*(\d{1,3})[ \t]?[.,:][ \t]+(?=\S)", re.M)
_LETTER = re.compile(r"^([ \t]*)([A-Z])\.(?=[ \t]+\S)", re.M)
_ROUND = re.compile(r"^([ \t]*)\(?(\d{1,3})\)(?=[ \t]+\S)", re.M)


def reasons_style(pages: list[tuple[int, str]]) -> bool:
    """Whether the paragraphs are numbered [1], as in a judge's reasons."""
    return any(_BRACKETED.search(text) for _, text in pages)


def numbered(pages: list[tuple[int, str]]) -> list:
    """The order's paragraphs: 1., the [1] of reasons, or when there is none of these (1), 1) or A."""
    pages = [(page, _BRACKETED.sub(r"\1\2.", text)) for page, text in pages]
    if found := detect_paragraphs(_one_a_line(_from_one(pages))):
        return found
    if found := detect_paragraphs([(page, _ROUND.sub(r"\1\2.", text)) for page, text in pages]):
        return found
    letters = [m.group(2) for _, text in pages for m in _LETTER.finditer(text)]
    if "".join(letters[:2]) != "AB":  # a judge's initials are not a list
        return []
    found = detect_paragraphs([(page, _LETTER.sub(lambda m: f"{m[1]}{ord(m[2]) - 64}.", text)) for page, text in pages])
    for paragraph in found:
        paragraph.label = chr(int(paragraph.label) + 64) if int(paragraph.label) <= 26 else paragraph.label
    return found


def _from_one(pages: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """A scan can misread the first number ("4, Mr. Lane shall …", then 2., 3.). The line before number 2 is number 1."""
    marks = [(i, m) for i, (_, text) in enumerate(pages) for m in _FIRST.finditer(text)]
    numbers = [int(m[1]) for _, m in marks]
    if 1 in numbers or 2 not in numbers[1:]:
        return pages
    k = numbers.index(2, 1)
    if 3 not in numbers[k + 1:]:
        return pages
    i, m = marks[k - 1]
    out = list(pages)
    out[i] = (pages[i][0], f"{pages[i][1][: m.start(1)]}1{pages[i][1][m.end(1):]}")
    return out


def _one_a_line(pages: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """Each numbered paragraph on a line of its own. A number inside a line starts one only when it is the next number
    and no later line starts with it."""
    marks = [(i, m) for i, (_, text) in enumerate(pages) for m in _NUMBERED.finditer(text)]
    at_start = [int(m["n"]) if m["inline"] is None else None for _, m in marks]
    texts, last = [text for _, text in pages], 0
    for k, (i, m) in enumerate(marks):
        n = int(m["n"])
        if m["inline"] is None:
            last = n
        elif last and n == last + 1 and n not in at_start[k + 1:]:
            texts[i] = texts[i][: m.start()] + "\n" + texts[i][m.start() + 1:]  # same length, so places stay right
            last = n
    return [(page, text) for (page, _), text in zip(pages, texts)]
