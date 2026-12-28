"""Paragraphs of a draft kept from the AI that suggests edits: they repeat text that gives orders to an AI.

What a person writes in their own draft is theirs and is sent. A paragraph is kept back when such text stands in
quotation marks in it, when it is one of the draft's linked quotations, or when a document of the case has the same
words (it was pasted). The rest of the draft is sent as before; the draft itself is never changed.
"""

from __future__ import annotations

import re

from caseorg_core.ai.services import left_out
from caseorg_core.citations.quote_words import fold
from caseorg_core.documents import scope as doc_scope
from caseorg_core.extraction.models import SourceBlock

QUOTED = re.compile(r"[\"“”„«»「」『』《》]|(?<!\w)[\'‘]|^\s*>")
WORDS = 5  # so many words in a row are enough to find where a paragraph was pasted from
MOST_BLOCKS = 5
ALL = ("Every paragraph of this draft quotes text addressed to an AI, so nothing was given to the AI. No edits were "
       "suggested.")


def _source(paragraph: str, spans, versions) -> dict | None:
    """The place in a document of the case that has the words which give the order, or None."""
    for start, end in spans:
        words = paragraph[start:end].split()[:12]
        if len(words) < 3:
            continue
        pattern = r"\s+".join(re.escape(w) for w in words[:max(WORDS, 3)])
        block = (SourceBlock.objects.filter(run__version__in=versions, text__iregex=pattern)
                 .select_related("run__version__evidence_item").order_by("-run_id", "order").first())
        if block is not None:
            version = block.run.version
            return {"label": version.evidence_item.label, "version": version.number, "page": block.page or 1,
                    "anchor_id": None}
    return None


def keep_back(proceeding, text: str, quotes: list[str]) -> tuple[str, list[str], list[dict]]:
    """(the text to send, the paragraphs kept back by number, the places they were pasted from)."""
    whole = left_out.spans(text)
    if not whole:
        return text, [], []
    versions = doc_scope.all_visible_versions(proceeding)
    out, named, places, at, number = [], [], [], 0, 0
    for line in text.split("\n"):
        start, at = at, at + len(line) + 1
        number += bool(line.strip())
        near = [(max(a, start) - start, min(b, at - 1) - start) for a, b in whole if a < at - 1 and start < b]
        if not line.strip() or not near:
            out.append(line)
            continue
        folded = fold(line)
        place = _source(line, near, versions)
        # Not only the lines that follow an order; two orders in a row are one stretch of ``whole``.
        begins = any(start <= a < at for a, _ in whole) or bool(left_out.spans(line))
        if place or (begins and QUOTED.search(line)) or any(q in folded or folded in q for q in quotes):
            out.append(left_out.NOTE)
            named.append(f"Paragraph {number} of the draft")
            places += [place] if place else []
        else:
            out.append(line)
    return "\n".join(out), named, left_out.places(places)
