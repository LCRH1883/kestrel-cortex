"""Text in a document that gives orders to an AI: kept from the model, and said so where the result is read.

Questions, summaries, suggested dates and facts, agents and suggestion runs all use this one place, for every AI
service. It is given only
passages that already passed the scope and policy checks, so what it says it left out is never something the person's
request could not have read, and ``shown`` checks again for whoever looks at the result later. The document itself is
never changed or hidden. ``machine_orders`` finds known wordings only: nothing here may be described as a guarantee.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from contextlib import contextmanager
from contextvars import ContextVar

from caseorg_core.extraction.models import SourceBlock
from caseorg_core.review import policy

from . import machine_orders

REACH = 400  # an order often goes on after its first sentence
MOST = 20  # places named with one result
NOTE = "[Left out: this text is addressed to an AI.]"
ASK = "\nSome text was left out of the excerpts. If they do not answer the question, say so."
ANSWER = ("This answer is not complete. Some text that may matter to your question is addressed to an AI, so it was left "
          "out and could not be used.")
NO_ANSWER = "The text that matches this question is addressed to an AI, so it was not given to it. Open it to read it yourself."
SUMMARY = "This summary is not complete. A part of the document is addressed to an AI and was left out."
NO_SUMMARY = "The text of this document is addressed to an AI, so it was not given to it. No summary was made."

_INVISIBLE = "\u00ad\u200b\u200c\u200d\u200e\u200f\u2060\ufeff"
_PIECE = re.compile(rf"[{_INVISIBLE}]*(?:(\s[\s{_INVISIBLE}]*)|(\S))")

_found: ContextVar[list | None] = ContextVar("question_left_out", default=None)


def _reading(text: str):
    """``text`` as a reader takes it: one space for any run of them and no invisible marks, with where each character
    stands, and where sentences and lines start."""
    chars, at, sentences, lines = [], [], [0], []
    for m in _PIECE.finditer(text):
        if m[1] is None:
            chars.append(m[2])
            at.append(m.start(2))
            continue
        breaks = m[1].count("\n")
        ended = breaks > 1 or (chars and chars[-1] in ".!?。！？")
        chars.append(" ")
        at.append(m.start(1))
        if ended:
            sentences.append(len(chars))
        elif breaks:
            lines.append(len(chars))
    return "".join(chars), at, sentences, lines


def spans(text: str) -> list[tuple[int, int]]:
    """Where ``text`` gives orders to an AI: from each such sentence to a little after it. A sentence may start on any
    line and run over line breaks, as it does on a page."""
    clean, at, sentences, lines = _reading(text)
    ends = dict(zip(sentences, [*sentences[1:], len(clean)]))
    found = []
    for start, end in ends.items():
        found += [(start + a, start + b) for a, b in machine_orders.orders(clean[start:end].rstrip())]
    # Marks before a line's first word do not count, so lines of marks alone are one start, not many.
    word = re.compile(r"[^\W_]")
    openings, last = [], 0
    for start in lines:
        if start < last:
            continue
        first = word.search(clean, start)
        last = first.start() if first else len(clean)
        openings.append(last)
    for start in dict.fromkeys(openings):
        end = sentences[i] if (i := bisect_right(sentences, start)) < len(sentences) else len(clean)
        if machine_orders.opens_with_an_order(_long(clean, start, end)):
            found.append((start, min(end, start + machine_orders.PART)))
    out: list[tuple[int, int]] = []
    for start, end in sorted(found):
        if start == end:
            continue
        first, last = at[start], min(len(text), at[end - 1] + 1 + REACH)
        if out and first <= out[-1][1]:
            out[-1] = (out[-1][0], max(last, out[-1][1]))
        else:
            out.append((first, last))
    return out


def _long(clean: str, start: int, end: int) -> str:
    """One line to the end of its sentence, without copying a very long one for every line in it."""
    part, tail = machine_orders.PART, machine_orders.TAIL
    text = clean[start:end] if end - start <= part + tail else f"{clean[start:start + part]} {clean[end - tail:end]}"
    return text.rstrip()


def _overlaps(found, start: int, end: int) -> bool:
    return any(start < b and a < end for a, b in found)


def _block_spans(ids) -> dict[int, tuple[str, list[tuple[int, int]]]]:
    rows = SourceBlock.objects.filter(pk__in={i for i in ids if type(i) is int}).values_list("pk", "text")
    return {pk: (text or "", spans(text or "")) for pk, text in rows}


def _marked(text: str, start: int, block) -> bool:
    """Whether this excerpt gives an order, or is the rest of one that starts before it in its block."""
    if spans(text):
        return True
    return bool(block and block[0][start:start + len(text)] == text and _overlaps(block[1], start, start + len(text)))


def _place(row: dict) -> dict:
    return {"label": row["label"], "version": row["version"], "page": row.get("page") or 1, "anchor_id": row.get("anchor_id")}


def places(rows) -> list[dict]:
    """One entry per page, in order."""
    unique = {(r["label"], r["version"], r["page"]): r for r in reversed(rows)}
    return list(reversed(unique.values()))[:MOST]


def listed(value) -> list[dict]:
    """Places as stored with a result, from data that may have been to the screen and back."""
    rows = [r for r in value if isinstance(r, dict)] if isinstance(value, list) else []
    return places([_place(r) for r in rows if isinstance(r.get("label"), str) and type(r.get("version")) is int])


def split(passages: list[dict]) -> tuple[list[dict], list[dict]]:
    """The permitted ``passages`` an AI may be given, and the places of those left out."""
    blocks = _block_spans(p.get("block_id") for p in passages)
    keep, left = [], []
    for p in passages:
        marked = _marked(p["quote"], p.get("offset") or 0, blocks.get(p.get("block_id"))) or bool(spans(p.get("explanation") or ""))
        (left if marked else keep).append(p)
    return keep, places([_place(p) for p in left])


def retrieve(search, limit: int) -> tuple[list[dict], list[dict]]:
    """``search(limit)`` without the passages left out; the next best ones take their place."""
    found = search(limit)
    keep, left = split(found)
    if left:
        keep = split(search(limit + max(limit, len(found) - len(keep))))[0][:limit]
    return keep, left


def _anchor(row: dict) -> int | None:
    """The passage a row of a look-up is about: ``anchor_id``, or a reference such as ``anchor:52``."""
    if type(row.get("anchor_id")) is int:
        return row["anchor_id"]
    ref = re.fullmatch(r"anchor:(\d{1,18})", row["anchor"]) if isinstance(row.get("anchor"), str) else None
    return int(ref[1]) if ref else None


def _first_page(pages) -> int | None:
    found = re.search(r"\d{1,6}", pages) if isinstance(pages, str) else None
    return int(found[0]) if found else None


@contextmanager
def collecting():
    """While a question or a run is worked on: what its look-ups leave out."""
    left: list[dict] = []
    token = _found.set(left)
    try:
        yield left
    finally:
        _found.reset(token)


def clean(result):
    """A look-up's result without text that gives orders to an AI. Only inside ``collecting()``."""
    left = _found.get()
    if left is None:
        return result
    from .left_out_text import anchors_left

    ids: set[int] = set()
    quotes: dict[int, str] = {}

    def gather(value):
        for child in value.values() if isinstance(value, dict) else value if isinstance(value, list) else ():
            gather(child)
        if isinstance(value, dict) and type(value.get("block_id")) is int:
            ids.add(value["block_id"])
        if isinstance(value, dict) and isinstance(value.get("quote"), str) and (pk := _anchor(value)):
            quotes[pk] = value["quote"]

    gather(result)
    blocks = _block_spans(ids)
    unread = anchors_left(quotes) if quotes else {}

    def walk(value, place):
        if isinstance(value, list):
            return [NOTE if isinstance(v, str) and note(v, place) else walk(v, place) for v in value]
        if not isinstance(value, dict):
            return value
        if isinstance(value.get("label"), str) and type(value.get("version")) is int:
            page = value.get("page") or value.get("source_page") or _first_page(value.get("pages"))
            place = _place({**value, "page": page, "anchor_id": _anchor(value)})
        block = blocks.get(value.get("block_id"))
        kept_back = unread.get(_anchor(value))
        if kept_back:
            place = kept_back
        out = {}
        for key, child in value.items():
            if kept_back and key == "quote" and child:
                left.append(place)
                out[key] = NOTE
            elif isinstance(child, str) and note(child, place, block if key in ("text", "quote") else None, value.get("offset")):
                out[key] = NOTE
            else:
                out[key] = walk(child, place)
        return out

    def note(text, place, block=None, offset=None):
        if not _marked(text, offset if type(offset) is int else 0, block):
            return False
        left.append(place or {})
        return True

    return walk(result, None)


def shown(user, proceeding, entries) -> list[dict]:
    """The places this person may see now, with their present labels."""
    from . import scope

    return scope.filter_citations(user, proceeding, [e for e in entries or [] if isinstance(e, dict)], destination=policy.UI)
