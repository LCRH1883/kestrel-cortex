"""Words, spans and excerpts for search. Reads text only: no database access and no scope decisions."""

from __future__ import annotations

import re
import unicodedata

from django.db.models import Q, TextField, Value
from django.db.models.functions import Replace
from django.db.models.lookups import Contains

from caseorg_core.extraction.pdf import normalize_for_search

from . import operators as query_operators

EXCERPT_CHARS = 220
HL_START, HL_STOP = "⟦", "⟧"  # sentinels for ts_headline; stripped from the excerpt

CJK = re.compile(r"[ᄀ-ᇿ぀-ヿ㄰-㆏㐀-䶿一-鿿가-힯豈-﫿]")
QUOTES = "\"'“”‘’「」『』"
_PAIRS = {'"': '"', "'": "'", "“": "”", "‘": "’", "「": "」", "『": "』"}
QUOTED_TOKENS = re.compile(r"""(?:["“「『]|(?<!\w)['‘])(?=\S)""")
DASH_CLASS = "[-‐‑‒–—―−﹘﹣－]"


# ------------------------------------------------------------------ helpers


def is_quoted(q: str) -> bool:
    q = q.strip()
    return len(q) >= 2 and _PAIRS.get(q[0]) == q[-1]


def strip_quotes(q: str) -> str:
    q = q.strip()
    return q[1:-1].strip() if is_quoted(q) else q


def has_cjk(q: str) -> bool:
    return bool(CJK.search(q))


def literal_pattern(phrase: str) -> re.Pattern | None:
    """Exact words in order; any run of whitespace between them; dash and apostrophe variants equal."""
    tokens = phrase.split()
    if not tokens:
        return None
    parts = []
    for t in tokens:
        esc = re.escape(t)
        esc = re.sub(r"(?:\\-|[‐‑‒–—―−﹘﹣－])", DASH_CLASS, esc)
        esc = re.sub("['’]", "['’]", esc)
        parts.append(esc)
    return re.compile(r"\s+".join(parts), re.IGNORECASE)


def phrase_filter(field: str, needle: str) -> Q:
    """``needle`` with either apostrophe, as ``literal_pattern`` reads it. Stored search text keeps the one written."""
    if needle.count("'") + needle.count("’") > 1:
        # Straight and curly marks can be mixed. Do not enumerate all combinations.
        straight = Replace(field, Value("’"), Value("'"), output_field=TextField())
        return Q(Contains(straight, needle.replace("’", "'")))
    found = Q()
    for spelling in {needle.replace("’", "'"), needle.replace("'", "’")}:  # one, when there is no apostrophe
        found |= Q(**{f"{field}__contains": spelling})
    return found


def phrase_spans(text: str, pattern) -> list[tuple[int, int]]:
    """Search a normalised phrase but return only complete slices of the source text."""
    if not isinstance(pattern, re.Pattern):  # A calendar expression checks the original spelling itself.
        return [m.span() for m in pattern.finditer(text)]
    composed = unicodedata.normalize("NFKC", text)
    folded = composed.casefold()
    spans = [m.span() for m in pattern.finditer(folded)]
    if spans and (composed != text or len(folded) != len(text)):
        return _source_offsets(text, composed, spans)
    return spans


def _source_offsets(text: str, composed: str, spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Project case-folded NFKC boundaries back to the original code points.

    A single syllable may be several jamo in the source. The original and
    composed strings have equal decomposed length at every complete boundary.
    Do not split one source character to highlight half an expansion.
    """
    needed = {pos for span in spans for pos in span}
    positions = {0: 0}
    original = source_width = composed_width = folded = 0
    for ch in composed:
        composed_width += len(unicodedata.normalize("NFKD", ch))
        folded += len(ch.casefold())
        if folded not in needed:
            continue
        while source_width < composed_width and original < len(text):
            source_width += len(unicodedata.normalize("NFKD", text[original]))
            original += 1
        if source_width == composed_width:
            positions[folded] = original
    # Combining marks can also change order. Only return slices that verify.
    low = composed.casefold()
    return [(positions[a], positions[b]) for a, b in spans if a in positions and b in positions
            and unicodedata.normalize("NFKC", text[positions[a]:positions[b]]).casefold() == low[a:b]]


def token_spans(text: str, tokens: list[str]) -> list[tuple[int, int]]:
    """Substring ranges are always in the original text, including titles and draft excerpts."""
    spans = []
    composed = unicodedata.normalize("NFKC", text)
    low = composed.casefold()
    for t in tokens:
        t = t.casefold()
        if not t:
            continue
        start = 0
        while (i := low.find(t, start)) >= 0:
            spans.append((i, i + len(t)))
            start = i + len(t)
    spans.sort()
    merged: list[tuple[int, int]] = []
    for s, e in spans:
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(e, merged[-1][1]))
        else:
            merged.append((s, e))
    if merged and (composed != text or len(low) != len(text)):
        return _source_offsets(text, composed, merged)
    return merged


def excerpt_around(text: str, spans: list[tuple[int, int]], width: int = EXCERPT_CHARS) -> dict:
    """A one-line excerpt centred on the first match, with highlight offsets into the excerpt."""
    if not spans:
        flat, _ = _collapse(text[:width * 2], [])
        return {"excerpt": flat[:width] + ("…" if len(flat) > width else ""), "highlights": []}
    first_s, first_e = spans[0]
    lo = max(0, first_s - width // 3)
    hi = min(len(text), max(first_e, lo + width))
    if lo > 0:
        # Start at a word boundary.
        sp = text.rfind(" ", 0, lo)
        lo = sp + 1 if sp >= 0 and lo - sp < 25 else lo
    inside = [(max(s, lo) - lo, min(e, hi) - lo) for s, e in spans if s < hi and e > lo]
    flat, hl = _collapse(text[lo:hi], inside)
    prefix = "…" if lo > 0 else ""
    suffix = "…" if hi < len(text) else ""
    return {"excerpt": prefix + flat + suffix, "highlights": [[s + len(prefix), e + len(prefix)] for s, e in hl]}


def _collapse(text: str, spans: list[tuple[int, int]]) -> tuple[str, list[tuple[int, int]]]:
    """Collapse whitespace runs to one space, remapping span offsets."""
    out: list[str] = []
    mapping: list[int] = []  # original index -> output index
    prev_space = False
    for ch in text:
        mapping.append(len(out))
        if ch.isspace():
            if not prev_space and out:
                out.append(" ")
            prev_space = True
        else:
            out.append(ch)
            prev_space = False
    mapping.append(len(out))
    flat = "".join(out).rstrip()
    new = []
    for s, e in spans:
        ns, ne = mapping[s], min(mapping[e], len(flat))
        if ne > ns:
            new.append((ns, ne))
    return flat, new


def parse_headline(headline: str) -> dict:
    """Turn a ts_headline string with sentinel markers into {excerpt, highlights}."""
    out: list[str] = []
    highlights: list[list[int]] = []
    start = None
    prev_space = False
    for ch in headline:
        if ch == HL_START:
            start = len(out)
            continue
        if ch == HL_STOP:
            if start is not None and len(out) > start:
                highlights.append([start, len(out)])
            start = None
            continue
        if ch.isspace():
            if not prev_space and out:
                out.append(" ")
            prev_space = True
            continue
        out.append(ch)
        prev_space = False
    return {"excerpt": "".join(out).strip(), "highlights": highlights}


MD_LINE_MARKERS = re.compile(r"(?m)^[ \t]{0,3}(?:#{1,6}[ \t]+|(?:>[ \t]?)+|[-*+][ \t]+|\d+[.)][ \t]+)")


def markdown_plain(text: str) -> str:
    """Drop line-leading Markdown markers (headings, quotes, bullets) for readable excerpts."""
    return MD_LINE_MARKERS.sub("", text)


def _label_key(text: str) -> str:
    return re.sub(r"[\s\-_./#‐‑‒–—−]", "", text or "").upper()


def _text_match(text: str, mode: str, tokens: list[str], pattern: re.Pattern | None,
                bq: query_operators.Boolean | None = None) -> list[tuple[int, int]]:
    if bq is not None:
        return (token_spans(text, bq.terms) or [(0, 0)]) if bq.matches(text) else []
    if mode == "literal":
        return phrase_spans(text, pattern) if pattern else []
    norm = normalize_for_search(text)
    if all(t in norm for t in tokens):
        return token_spans(text, tokens) or [(0, 0)]
    return []


def _block_keyword_match(block, terms):
    """Find a verified first hit in original code points, even if case folding expands a character."""
    if block.page is not None and block.block_type != "sheet_row":
        return None
    matches = (re.search(rf"(?<!\w){re.escape(term)}(?!\w)", block.text, re.IGNORECASE) for term in terms if term)
    return min((m.span() for m in matches if m), default=None)


_OCR_WRAP = re.compile(r"(?<=[A-Za-z])[-‐]\s*\n\s*(?=[a-z])")


def _wrapped_spans(text, pattern):
    """Search through line-end word breaks but cite the unmodified OCR offsets."""
    pieces, positions = [], []
    start = 0
    for match in _OCR_WRAP.finditer(text):
        pieces.append(text[start:match.start()])
        positions.extend(range(start, match.start()))
        start = match.end()
    if not start:
        return []
    pieces.append(text[start:])
    positions.extend(range(start, len(text)))
    return [(positions[a], positions[b - 1] + 1) for a, b in phrase_spans("".join(pieces), pattern)]
