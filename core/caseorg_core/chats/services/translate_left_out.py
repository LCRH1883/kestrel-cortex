"""A chat message or transcript that gives orders to an AI: the rest of it is translated, that part is marked.

The parts around it go to the AI as entries of their own, under numbers no message has, and are put together again
with a marker where the part was. So the marker always stands, whatever the AI answers, and nothing is dropped
without a word. A message with no such text is sent exactly as before.
"""

from __future__ import annotations

from caseorg_core.ai.services import left_out
from caseorg_core.ai.services.left_out_text import UNTRANSLATED, mask, pieces


def context(rows: list) -> list:
    """Messages sent only so that the others are understood, without such text."""
    out = []
    for m in rows:
        text, marked = mask(m[2])
        sender = _sender(m[1])
        out.append((m[0], sender, text, *m[3:]) if marked or sender != m[1] else m)
    return out


def _sender(name):
    return left_out.NOTE if name and left_out.spans(name) else name


class Request:
    """The entries to send for ``rows`` (number, sender, text, ...), and their answers put back on the rows."""

    def __init__(self, rows: list, above: int):
        self.asked = [m[0] for m in rows]
        self.send: list = []
        self.parts: dict[int, list] = {}  # row -> its entries' numbers in order; None is a part not sent
        self.row_of: dict[int, int] = {}
        for m in rows:
            sender, cut = _sender(m[1]), pieces(m[2]) if left_out.spans(m[2]) else None
            if cut is None:
                self.send.append(m if sender == m[1] else (m[0], sender, *m[2:]))
                continue
            self.parts[m[0]] = []
            for part in cut:
                if part is None or not any(c.isalnum() for c in part):
                    self.parts[m[0]].append(part)
                    continue
                above += 1
                self.send.append((above, sender, part.strip(), *m[3:]))
                self.parts[m[0]].append(above)
                self.row_of[above] = m[0]

    def answers(self, valid: dict[int, str], problems: list[dict]) -> tuple[dict[int, str], list[dict], list[int]]:
        """(translations by row, problems by row, the rows with a marker). A row with a part missing gets nothing."""
        out = {n: text for n, text in valid.items() if n not in self.row_of}
        marked = []
        for row, parts in self.parts.items():
            if all(not isinstance(p, int) or p in valid for p in parts):
                out[row] = "\n".join(UNTRANSLATED if p is None else valid[p] if isinstance(p, int) else p.strip()
                                     for p in parts)
                marked.append(row)
        found = [{**p, "messages": list(dict.fromkeys(self.row_of.get(n, n) for n in p["messages"]))} for p in problems]
        return out, found, marked


def noted(problems: list[dict], code: str, rows: list) -> list[dict]:
    """``problems`` with these rows named under ``code``: one entry, first, so that a long list never hides it."""
    if not rows:
        return problems
    before = next((p["messages"] for p in problems if p["code"] == code), [])
    return [{"code": code, "messages": list(dict.fromkeys([*before, *rows]))}, *(p for p in problems if p["code"] != code)]
