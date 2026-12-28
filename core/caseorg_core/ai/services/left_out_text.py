"""Text that gives orders to an AI, inside longer text a feature sends whole: a record's fields, a draft, a message.

``left_out`` decides what counts as such text and keeps whole passages back. This keeps back only the part concerned,
in text that is sent as one piece, and names the records it was found in for the note beside the result. Nothing here
changes a record, a draft or a document.
"""

from __future__ import annotations

from caseorg_core.citations.models import Anchor
from caseorg_core.extraction.models import SourceBlock

from . import left_out

MOST = 20  # records named with one result
NAME = 120
UNTRANSLATED = "[Not translated: this part is addressed to an AI. Read the original.]"


def pieces(text: str) -> list[str | None]:
    """``text`` cut where it gives orders to an AI: the other parts in order, and None where a part was taken out."""
    out: list[str | None] = []
    at = 0
    for start, end in left_out.spans(text or ""):
        if text[at:start].strip():
            out.append(text[at:start])
        out.append(None)
        at = end
    if (text or "")[at:].strip():
        out.append(text[at:])
    return out


def mask(text: str) -> tuple[str, bool]:
    """``text`` with a note in place of what gives orders to an AI, and whether there was any."""
    if not left_out.spans(text or ""):
        return text, False
    return "\n".join(left_out.NOTE if part is None else part.strip() for part in pieces(text)), True


def names(found) -> list[str]:
    """Names of records, once each, as stored with a result; from data that may have been to the screen and back."""
    rows = found if isinstance(found, list) else []
    return list(dict.fromkeys(n[:NAME] for n in rows if isinstance(n, str) and n.strip()))[:MOST]


def anchors_left(quotes: dict[int, str]) -> dict[int, dict]:
    """Of these passages (anchor id -> the words that would be sent), those an AI may not be given, with their place.

    A passage is also kept back when an order starts before it in its block and runs into it. The caller has already
    checked that each passage may be sent at all."""
    anchors = list(Anchor.objects.filter(pk__in=quotes).select_related("version__evidence_item"))
    segments = {a.pk: [s for s in a.segments or [] if type(s.get("block_id")) is int] for a in anchors}
    texts = dict(SourceBlock.objects.filter(
        pk__in={s["block_id"] for rows in segments.values() for s in rows}).values_list("pk", "text"))
    passages = []
    for a in anchors:
        place = {"label": a.version.evidence_item.label, "version": a.version.number, "page": a.page_start or 1,
                 "anchor_id": a.pk}
        passages.append({**place, "quote": quotes[a.pk] or ""})
        for s in segments[a.pk]:
            start, end = s.get("start") or 0, s.get("end")
            passages.append({**place, "block_id": s["block_id"], "offset": start,
                             "quote": (texts.get(s["block_id"]) or "")[start:end]})
    kept = {id(p) for p in left_out.split(passages)[0]}
    return {p["anchor_id"]: {k: p[k] for k in ("label", "version", "page", "anchor_id")}
            for p in passages if id(p) not in kept}
