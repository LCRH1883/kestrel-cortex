"""Bounded, read-only comparison of two explicitly selected text readings."""

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher

from django.db.models.functions import Substr

from caseorg_core.documents.models import DocumentVersion

Kind = DocumentVersion.Kind
SUPPORTED = (Kind.PDF, Kind.DOCX)
MAX_UNITS = 320
MAX_BLOCK_CHARS = 8192
MAX_UNIT_CHARS = 640
MAX_CHANGES = 120
MAX_REPLACE_SPAN = 32
_NUMBER = re.compile(r"\d+(?:[.,:/-]\d+)*")


@dataclass(frozen=True)
class Passage:
    text: str
    block: int
    order: int
    page: int | None
    line: int | None
    ocr: bool

    @property
    def key(self):
        return " ".join(self.text.split())

    def output(self):
        return {"text": self.text, **self.position()}

    def position(self):
        return {"block": self.block, "order": self.order, "page": self.page, "line": self.line, "ocr": self.ocr}


def passages(run, kind, *, limit=MAX_UNITS):
    if run is None:
        return [], False
    pdf = kind == Kind.PDF
    query = (run.blocks.filter(block_type="page") if pdf else run.blocks.filter(page__isnull=True))
    rows = query.exclude(text="").order_by("order", "pk").annotate(prefix=Substr("text", 1, MAX_BLOCK_CHARS + 1))
    out, limited = [], False
    for index, (pk, order, page, hint, origin, text) in enumerate(
        rows.values_list("pk", "order", "page", "page_hint", "origin", "prefix")[:limit + 1]
    ):
        if index == limit:
            return out, True
        if len(text) > MAX_BLOCK_CHARS:
            limited = True
            text = text[:MAX_BLOCK_CHARS]
            # Never compare half a PDF line or Word paragraph as though it were complete.
            if not pdf:
                continue
            text = text.rpartition("\n")[0]
        for line, part in enumerate(text.split("\n") if pdf else [text], start=1):
            if not (part := part.strip()):
                continue
            if len(part) > MAX_UNIT_CHARS:
                limited = True
                continue
            if len(out) == limit:
                return out, True
            out.append(Passage(part, pk, order, page if pdf else hint, line if pdf else None, origin == "ocr"))
    return out, limited


def shingles(passages):
    """Distinct five-word runs within a passage. Never join separately cited sections."""
    result = set()
    for text in passages:
        words = re.findall(r"\w+", unicodedata.normalize("NFC", text).casefold())
        result.update(tuple(words[i:i + 5]) for i in range(len(words) - 4))
    return result


def overlap(left, right):
    shared = sum((left & right).values())
    total = left.total() + right.total()
    return shared, round(2 * shared / total, 3) if total else None


def _position(items, at):
    if not items:
        return None
    return items[min(at, len(items) - 1)].position()


def _replacement(a, b, i, j, end_a, end_b):
    """Align nearby replacements monotonically; unrelated text stays an addition or deletion."""
    if max(end_a - i, end_b - j) > MAX_REPLACE_SPAN:
        return []
    start_j = j
    right = [p.key for p in b[start_j:end_b]]
    matches = []
    for left in range(i, end_a):
        matcher = SequenceMatcher(autojunk=True, a=a[left].key)
        best = None
        for offset in range(j - start_j, len(right)):
            matcher.set_seq2(right[offset])
            if matcher.quick_ratio() < .64:
                continue
            score = matcher.ratio()
            if score >= .64 and (best is None or score > best[0]):
                best = score, start_j + offset
        if best is not None:
            matches.append((left, best[1]))
            j = best[1] + 1
    return matches


def compare(a, b):
    left, right = [p.key for p in a], [p.key for p in b]
    counts = (Counter(left), Counter(right))
    matcher = SequenceMatcher(a=left, b=right, autojunk=False)
    changes = []

    def append(i, j, before=None, after=None):
        left_numbers = _NUMBER.findall(before.text) if before else []
        right_numbers = _NUMBER.findall(after.text) if after else []
        changes.append({
            "kind": ("changed" if before and after else "removed" if before else "added"),
            "before": before.output() if before else None,
            "after": after.output() if after else None,
            "before_context": None if before else _position(a, i),
            "after_context": None if after else _position(b, j),
            "numbers_changed": left_numbers != right_numbers,
            "repeated": any(max(counts[0][p.key], counts[1][p.key]) > 1 for p in (before, after) if p),
        })

    for tag, i, end_a, j, end_b in matcher.get_opcodes():
        if tag == "equal":
            continue
        pairs = _replacement(a, b, i, j, end_a, end_b) if tag == "replace" else []
        for x, y in [*pairs, (end_a, end_b)]:
            for k in range(i, x):
                append(k, j, before=a[k])
            for k in range(j, y):
                append(i, k, after=b[k])
            if x < end_a and y < end_b:
                append(x, y, before=a[x], after=b[y])
            i, j = x + 1, y + 1
    return changes[:MAX_CHANGES], len(changes), overlap(*counts)[1]
