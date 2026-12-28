"""Byte boundaries of message elements, even on one line or without an HTML id."""

import re
from html.parser import HTMLParser


class _Spans(HTMLParser):
    def __init__(self, raw: bytes):
        super().__init__(convert_charrefs=False)
        self.raw = raw
        self.lines = [0, *(m.end() for m in re.finditer(b"\n", raw))]
        self.stack: list[int | None] = []
        self.spans: list[tuple[int, int]] = []

    def _offset(self) -> int:
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def handle_starttag(self, tag, attrs):
        if tag == "div":
            idx = None
            if any(k == "class" and "message" in (v or "").split() for k, v in attrs):
                idx = len(self.spans)
                self.spans.append((self._offset(), -1))
            self.stack.append(idx)

    def handle_endtag(self, tag):
        if tag != "div" or not self.stack:
            return
        idx = self.stack.pop()
        if idx is not None:
            end = self.raw.find(b">", self._offset())
            if end >= 0:
                self.spans[idx] = self.spans[idx][0], end + 1


def message_spans(raw: bytes) -> list[tuple[int, int]]:
    # One character per byte for indexing only. The transcript reader decodes the actual text.
    # The tokenizer ignores comments and '<div>' or '</div>' in script data and quoted attributes.
    reader = _Spans(raw)
    try:
        reader.feed(raw.decode("latin-1"))
        reader.close()
    except (AssertionError, ValueError):
        return []  # malformed declarations, leave the reader to warn on unresolved sources
    return reader.spans
