"""Text rules for paragraphs that were joined together, or that may only look removed, in an amended version.

These only propose. A join needs every old paragraph to bring wording of its own into the new one, so two paragraphs
that merely share vocabulary (two invoices, two dates) are not reported as joined.
"""

from __future__ import annotations

import re

from .models import ParagraphAnchor

MERGE_CONTAINED = 0.7  # share of an old paragraph's words found in the new one
MERGE_COVERED = 0.5  # share of the new paragraph's words that the old ones explain
SIMILAR_CONTAINED = 0.6
MIN_SHARED = 3
MIN_EXACT_CHARS = 12
MAX_SIMILAR = 3


def words(norm_text: str) -> set[str]:
    """Meaningful words in any script. Numbers always count: they are often the only difference."""
    from .services import _STOP_WORDS

    found = re.findall(r"[^\W_]+", norm_text)
    return {w for w in found if w not in _STOP_WORDS and (len(w) > 1 or w.isdigit() or not w.isascii())}


def _contained(old_norm: str, new_norm: str, old_words: set[str], new_words: set[str], least: float) -> float:
    """How much of the old wording is in the new, 0 when it is too little to say."""
    if len(old_norm) >= MIN_EXACT_CHARS and old_norm.rstrip(".;, ") in new_norm:
        return 1.0
    shared = old_words & new_words
    if len(shared) < MIN_SHARED:
        return 0.0
    share = len(shared) / len(old_words)
    return share if share >= least else 0.0


def _same_part(a: ParagraphAnchor, b: ParagraphAnchor) -> bool:
    return not a.part or not b.part or a.part.strip().lower() == b.part.strip().lower()


def printed_predecessors(old_paras, new_paras, old_labels):
    """A struck number can refer only to that label in a compatible part."""
    from .paragraph_words import _normalize_para_label

    candidates = {}
    for new in new_paras:
        label = _normalize_para_label((new.marks or {}).get("old_label") or "")
        if label:
            candidates[new.id] = {old.id for old in old_paras
                                  if old_labels[old.id] == label and _same_part(old, new)}
    return candidates


def _with_own_wording(pieces: list, old_words: dict[int, set[str]], new_words: set[str]) -> list:
    """Drop paragraphs whose own words (those no other piece has) did not reach the new paragraph."""
    kept = sorted(pieces, key=lambda p: len(old_words[p.id]))
    changed = True
    while changed and len(kept) > 1:
        changed = False
        for piece in kept:
            others = set().union(*(old_words[p.id] for p in kept if p is not piece))
            own = old_words[piece.id] - others
            if not own or len(own & new_words) / len(own) < 0.5:
                kept.remove(piece)
                changed = True
                break
    return kept


def merged_groups(old_paras, new_paras, old_norm: dict[int, str], new_norm: dict[int, str]) -> list[tuple]:
    """[(new paragraph, [old paragraphs joined into it]), …] with at least two old paragraphs each."""
    body = ParagraphAnchor.Kind.PARAGRAPH
    olds = [p for p in old_paras if p.kind == body and old_norm[p.id]]
    news = [p for p in new_paras if p.kind == body and new_norm[p.id]]
    old_words = {p.id: words(old_norm[p.id]) for p in olds}
    new_words = {p.id: words(new_norm[p.id]) for p in news}

    # Each old paragraph goes to the one new paragraph that holds most of it.
    homes: dict[int, list] = {}
    for op in olds:
        best, best_score = None, (0.0, 0.0)
        for np in news:
            if not _same_part(op, np):
                continue
            share = _contained(old_norm[op.id], new_norm[np.id], old_words[op.id], new_words[np.id], MERGE_CONTAINED)
            if not share:
                continue
            # Between equal homes, the one with less other wording is the closer one.
            score = (share, 1 / max(1, len(new_words[np.id])))
            if score > best_score:
                best, best_score = np, score
        if best is not None:
            homes.setdefault(best.id, []).append(op)

    groups = []
    for np in news:
        pieces = _with_own_wording(homes.get(np.id, []), old_words, new_words[np.id])
        if len(pieces) < 2:
            continue
        covered = set().union(*(old_words[p.id] for p in pieces)) & new_words[np.id]
        if new_words[np.id] and len(covered) / len(new_words[np.id]) < MERGE_COVERED:
            continue
        groups.append((np, sorted(pieces, key=lambda p: (p.order, p.id))))
    return groups


def closest_old(old_paras, new_paras, old_norm: dict[int, str], new_norm: dict[int, str]) -> dict[int, set[int]]:
    """{new paragraph id: the old paragraph(s) holding the most of its wording}. A split piece must come from one."""
    old_words = {p.id: words(old_norm[p.id]) for p in old_paras}
    out = {}
    for np in new_paras:
        mine, text = words(new_norm[np.id]), new_norm[np.id].rstrip(".;, ")
        shares = {}
        for op in old_paras:
            whole = len(text) >= MIN_EXACT_CHARS and text in old_norm[op.id]
            shares[op.id] = 1.0 if whole else len(mine & old_words[op.id]) / max(1, len(mine))
        best = max(shares.values(), default=0.0)
        out[np.id] = {pid for pid, share in shares.items() if share == best}
    return out


def similar_paragraphs(old: ParagraphAnchor, new_paras) -> list[ParagraphAnchor]:
    """New paragraphs, in any Part, that still carry most of a paragraph reported as removed. Closest first."""
    from .services import _normalize_para_text

    norm = _normalize_para_text(old)
    if not norm:
        return []
    mine, scored = words(norm), []
    for np in new_paras:
        if np.kind != ParagraphAnchor.Kind.PARAGRAPH:
            continue
        other = _normalize_para_text(np)
        share = _contained(norm, other, mine, words(other), SIMILAR_CONTAINED) if other else 0.0
        if share:
            scored.append((-share, np.order, np.id, np))
    return [row[-1] for row in sorted(scored, key=lambda r: r[:3])[:MAX_SIMILAR]]
