"""What the local suggestions from a pleading keep from the model, and what they never take from its answer."""

from __future__ import annotations

import re

from caseorg_core.ai.services import left_out

ALL = "The text of this pleading is addressed to an AI, so it was not given to it. No suggestions were made."
NUMBER = re.compile(r"\d[\d,.]*")
WORD = re.compile(r"[^\W\d_][^\W_'’-]*")


def keep_back(pages: list[tuple[int, str]], label: str, version: int) -> tuple[list[tuple[int, str]], list[dict]]:
    """(the pages to send, the places left out). An order that runs over a page break is found as well."""
    joined, found, out, places, at = "\n".join(t for _, t in pages), [], [], [], 0
    found = left_out.spans(joined)
    for page, text in pages:
        parts, last = [], 0
        for a, b in ((max(a, at) - at, min(b, at + len(text)) - at) for a, b in found if a < at + len(text) and at < b):
            parts += [text[last:a].rstrip(), left_out.NOTE]
            last = b
        out.append((page, "\n".join(p for p in [*parts, text[last:].strip()] if p) if parts else text))
        if parts:
            places.append({"label": label, "version": version, "page": page, "anchor_id": None})
        at += len(text) + 1
    return out, left_out.places(places)


def claim_title(title: str, paragraph: str, quote: str, limit: int) -> str:
    """The model's short title, or the quoted words themselves when the title says something the paragraph does
    not: another number, another name, or an order to an AI. The title is the one value a quote does not prove."""
    said = {w.casefold() for w in WORD.findall(paragraph)}
    words = WORD.findall(title)
    numbers = {n.strip(".,") for n in NUMBER.findall(paragraph)}
    # In a title with a small first letter somewhere, a capital marks a name; "Breach Of Contract" tells nothing.
    named = [w for w in words[1:] if w[0].isupper()] if any(len(w) > 3 and w[0].islower() for w in words) else []
    if (left_out.spans(title) or any(n.strip(".,") not in numbers for n in NUMBER.findall(title))
            or any(w.casefold() not in said for w in named)):
        text = " ".join(quote.split())
        return text if len(text) <= limit else text[:limit - 1].rsplit(" ", 1)[0] + "…"
    return title
