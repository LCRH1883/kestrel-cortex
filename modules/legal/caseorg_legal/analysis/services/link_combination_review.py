"""Extra checks for independent Korean records."""

import re

from .link_combination_values import dates, references

# Only explicit travel language. A location followed by 에서 alone can also be a place of work.
_TO = re.compile(
    r"(?<!\w)([가-힣]{2,}?)(?:행(?=\s|$)|(?:으?로|에)\s*(?:가는|향하는|도착))"
)
_FROM = re.compile(
    r"(?<!\w)([가-힣]{2,}?)(?:발(?=\s|$)|에서\s*(?:출발|출항|떠나|떠난|나오는|나온))"
)


def reversed_route(fact, chosen):
    """A stated origin cannot stand in for a destination, or vice versa."""
    text = "\n".join(row[2] for row in chosen)
    destinations, origins = set(_TO.findall(text)), set(_FROM.findall(text))
    return bool((destinations - origins).intersection(_FROM.findall(fact))
                or (origins - destinations).intersection(_TO.findall(fact)))


_KOREAN_CODE = re.compile(r"(?<!\w)(?:[가-힣]{1,8}\d{1,8}(?!\d)|\d{1,8}(?:호기|호선|호실|번지))")
_CLOCK = re.compile(r"(?<!\d)(?:[01]?\d|2[0-3])(?:시(?!간)|:[0-5]\d(?!\d))")


def comparable_records(chosen):
    """Require a common reference or a date/time comparison before retrying a weak reading.

    Use only the text for the connection. A document date can resolve a written
    month and day, but matching metadata alone says nothing about the events.
    """
    codes, days, clocks = [], [], []
    for _, on, text in chosen:
        codes.append(references(text).union(_KOREAN_CODE.findall(text)))
        days.append({day for start, end in dates(text, on) for day in (start, end)})
        clocks.append(bool(_CLOCK.search(text)))
    if len(chosen) < 2:
        return False
    if frozenset.intersection(*codes) or set.intersection(*days):
        return True
    # Two readings can compare clock times even when the day is only implicit.
    return len(chosen) == 2 and all(clocks) and not all(days)
