"""Words and labels of pleading paragraphs: normalising, comparing and reading references."""

from __future__ import annotations

import difflib
import re

from .models import ParagraphAnchor

_STOP_WORDS = frozenset(
    {
        "the",
        "a",
        "an",
        "and",
        "or",
        "of",
        "to",
        "in",
        "on",
        "at",
        "by",
        "for",
        "with",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "being",
        "that",
        "this",
        "these",
        "those",
        "as",
        "it",
        "its",
        "from",
        "into",
        "upon",
        "under",
        "not",
        "no",
        "nor",
        "but",
    }
)


def _normalize_para_text(p: ParagraphAnchor) -> str:
    raw = (p.effective_text or "").strip().lower()  # what it says now: struck-out words are gone
    return re.sub(r"\s+", " ", raw)


def _normalize_para_label(label: str) -> str:
    return (label or "").strip().lstrip("¶").strip().lower()


def _fmt_para_label(p: ParagraphAnchor) -> str:
    clean = (p.label or "").strip().lstrip("¶").strip()
    return f"¶ {clean}" if clean else f"#{p.id}"


def _tokens(norm_text: str) -> set[str]:
    # Keep Korean and other non-Latin wording. A shared price alone cannot establish a match.
    return set(re.findall(r"[^\W_]+", norm_text))


def _content_tokens(norm_text: str) -> set[str]:
    return {t for t in _tokens(norm_text) if t not in _STOP_WORDS and len(t) > 1}


def _text_similarity(a_norm: str, b_norm: str) -> float:
    if not a_norm or not b_norm:
        return 0.0
    seq = difflib.SequenceMatcher(None, a_norm, b_norm).ratio()
    ta, tb = _tokens(a_norm), _tokens(b_norm)
    jaccard = (len(ta & tb) / len(ta | tb)) if (ta or tb) else 0.0
    return max(seq, jaccard)


def _split_overlap(old_norm: str, new_norm: str) -> bool:
    """Return True if `new_norm` appears to be a split piece of `old_norm`."""
    if not old_norm or not new_norm:
        return False
    if len(new_norm) >= 12 and new_norm in old_norm:
        return True
    old_ct = _content_tokens(old_norm)
    new_ct = _content_tokens(new_norm)
    if not old_ct or not new_ct:
        return False
    shared = old_ct & new_ct
    if len(shared) < 2:
        return False
    containment = len(shared) / len(new_ct)
    if containment >= 0.55 and len(old_norm) >= len(new_norm) * 0.9:
        return True
    seq = difflib.SequenceMatcher(None, old_norm, new_norm).ratio()
    return containment >= 0.45 and seq >= 0.35


# ---------------------------------------------------------------------------
# Offline reviewable match suggestions (read-only, non-destructive)
# ---------------------------------------------------------------------------

_PARA_PREFIX = r"(?:\bpara(?:graph)?s?\b\.?|¶¶?)"
_PARA_INDEX = r"\d{1,6}[a-z]?(?:\.\d{1,6}[a-z]?)*"
_SUBPART = r"\([a-z0-9]{1,8}\)"
_NUMBER = rf"(?:{_PARA_INDEX}|\[{_PARA_INDEX}\]|\({_PARA_INDEX}\))"
_PARA_ITEM = rf"{_NUMBER}(?:\s*{_SUBPART})*(?!\w|\.\d|\()"
_FOLLOW = rf"(?:{_PARA_ITEM}|(?:{_SUBPART})+(?!\w|\())"
_RANGE = r"(?:\b(?:to|through)\b|[-–—])"
_LIST = r"(?:,\s*(?:and\b|&)?|&|\band\b)"
_PARA_REF_RE = re.compile(
    rf"{_PARA_PREFIX}\s*({_PARA_ITEM}(?:\s*(?:{_LIST}|{_RANGE})\s*{_FOLLOW})*)"
    r"(?:\s+(?:of|in)\s+part\s+(\d{1,3})\b(?!\.\d))?",
    re.IGNORECASE,
)
_PART_PREFIX = re.compile(r"\bpart\s+(\d{1,3})\b\s*[:,–—-]?\s*$", re.I)
_EXPLICIT = re.compile(rf"(?:{_PARA_PREFIX}|\bsubparagraphs?\b)\s*(?=[(\[\d]|part\b)", re.I)
_UNFINISHED = re.compile(
    r"\s*(?:[-–—(]|\b(?:to|through)\b(?=\s*(?:[\d(\[,.)]|$))|(?:of|in)\s+part\b"
    r"|(?:,|&|\band\b)\s*(?:and\s+)?(?=[\d(\[]))", re.I,
)


def _expanded(previous: str, item: str) -> str:
    """Restore omitted parents, e.g. 6(b)(i), (ii) and (iii)."""
    item = "".join(item.split())
    if item.startswith("[") or (item.startswith("(") and "(" not in previous and item[1:2].isdigit()):
        return re.sub(r"^[\[(]([\d.a-z]+)[\])]", r"\1", item, count=1, flags=re.I)
    if not item.startswith("("):
        return item
    depth = item.count("(")
    parent = previous.rsplit("(", depth)
    return parent[0] + item if len(parent) == depth + 1 else ""


def _split_para_refs(ref: str) -> list[str]:
    """ "1, 2 and 5 to 7" -> ["1", "2", "5-7"]."""
    previous, items = "", []
    for piece in re.split(rf"\s*{_LIST}\s*", ref, flags=re.I):
        if not piece.strip():
            continue
        endpoints = re.split(rf"\s*{_RANGE}\s*", piece.strip(), flags=re.I)
        if len(endpoints) > 2:
            return []
        expanded = []
        for label in endpoints:
            previous = _expanded(previous, label)
            if not previous or len(previous) > 30:
                return []
            expanded.append(previous)
        items.append("-".join(expanded))
    return items


def _read_refs(text: str, *, strict=True) -> tuple[list[tuple[str, str | None]], bool]:
    """Keep malformed references distinct from prose that is eligible for keyword matching."""
    text = " ".join((text or "").split())
    found, starts = {}, set()
    incomplete = False
    for m in _PARA_REF_RE.finditer(text):
        starts.add(m.start())
        prefix = _PART_PREFIX.search(text[max(0, m.start() - 60):m.start()])
        part = m.group(2) or (prefix[1] if prefix else None)
        items = _split_para_refs(m.group(1))
        if not items or (prefix and part != prefix[1]) or _UNFINISHED.match(text, m.end()):
            incomplete = True
            if strict:
                continue
        for item in items:
            found[(item, part)] = None
    if any(m.start() not in starts for m in _EXPLICIT.finditer(text)):
        incomplete = True
    return list(found), incomplete


def _para_refs(text: str) -> list[tuple[str, str | None]]:
    """Recognised references, including a readable prefix, for text inspection only."""
    return _read_refs(text, strict=False)[0]


def _format_para_locator(para: ParagraphAnchor) -> str:
    clean = (para.label or "").strip().lstrip("¶").strip()
    if para.part and clean:
        return f"{para.part} ¶ {clean}"
    if clean:
        return f"¶ {clean}"
    return para.part.strip() or f"#{para.id}"
