"""What the questions about a chat keep from the AI because it gives orders to an AI.

The words go, the line stays: number, time and sender of a message are sent, so the AI still sees that there is one.
What was kept back is counted in the run's checks (``left_out``), by message number of the chat asked about, and never
by a name: a sender or a title may belong to another chat.
"""

from __future__ import annotations

import re

from caseorg_core.ai.services import left_out
from caseorg_core.ai.services.left_out_text import mask, pieces

GONE = "(left out)"  # no colon: "<sender>: <text>" stays readable
FIELD_WORDS = 60
ASK = "\nSomething was left out where it says (left out) or [Left out …]. Never base an answer on those marks."


def body(text: str) -> str:
    """A message's text on one line, as sent."""
    return " ".join(mask(text or "")[0].split())


def has_order(text) -> bool:
    """Whether a name, title or file name gives an order. Some orders are known only at the start of a sentence, and an
    app writes its own words around a title ("WhatsApp Chat with …") or joins the words of a file name: each word
    of a short text counts as a start."""
    if not text:
        return False
    text = str(text)
    if left_out.spans(text):
        return True
    words = re.sub(r"[_\-.()\[\]]+", " ", text).split()[:FIELD_WORDS]
    starts = (words[i:] for i in range(len(words) - 2))
    ends = (words[:-i] for i in range(1, min(5, len(words) - 1)))  # "… 님과 카카오톡 대화"
    return any(left_out.spans(" ".join(part)) for part in (*starts, *ends))


def field(text):
    """A name, a title, a file name or an account: gone as a whole, since a part of one says nothing."""
    return GONE if has_order(text) else text


def nothing_sent(text: str) -> bool:
    """No word of this message was sent."""
    return bool(text) and all(p is None or not any(c.isalnum() for c in p) for p in pieces(text))


def find(text: str, name: str) -> int:
    """Where ``name`` stands in the part of ``text`` that was sent, or -1."""
    cut, low, wanted, at = left_out.spans(text), text.casefold(), name.casefold(), -1
    while (at := low.find(wanted, at + 1)) >= 0:
        if not any(a < at + len(wanted) and at < b for a, b in cut):
            return at
    return -1


def note(messages=(), names: int = 0) -> dict:
    """For the run's checks; empty when nothing was left out."""
    return {"left_out": {"messages": list(messages), "names": names}} if messages or names else {}
