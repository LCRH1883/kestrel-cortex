"""Bounded multi-passage assembly across consecutive permitted blocks in one reading.

Surfaces review candidates when a proposition's evidence is split across 2–3 adjacent
paragraphs, never crossing an unpermitted gap or mixing conflicting explicit references.
Messages between people are left to ``link_combination``, which checks who wrote what: shared
words alone cannot tell an answer from the next subject.
"""

from django.db.models import Q

from caseorg_core.citations.services import Segment
from caseorg_core.extraction.models import ExtractionRun, SourceBlock

from . import link_combination_values as values
from .link_combination_sources import SPEAKER
from .link_combination_words import NEGATED
from .link_literal_direction import instruction_content
from .link_ranked_matching import _HANGUL, matched_terms, required_term_count
from .link_target_features import references as _references

MAX_WINDOW = 3
MAX_HITS = 12
SEED_LIMIT = 40


def _same_particulars(fact: str, combined: str) -> bool:
    """Names, dates, amounts and a "not" in the fact must also be in the passages."""
    return (bool(NEGATED.search(fact.casefold())) == bool(NEGATED.search(combined.casefold()))
            and all(values.mentions(name, combined) for name in values.people(fact))
            and all(values.says_amount(value, combined) for value in values.amounts(fact))
            and set(values.dates(fact)) <= set(values.dates(combined)))


def _segment_for(block: SourceBlock) -> Segment:
    return Segment(
        page=block.page,
        start=0,
        end=len(block.text),
        block=None if block.page is not None else block.block_key,
    )


def _seed_filter(refs: frozenset[str], terms: tuple[str, ...]) -> Q:
    query = Q()
    if refs:
        for ref in refs:
            query |= Q(search_text__contains=ref)
        return query
    for term in terms:
        if _HANGUL.search(term):
            query |= Q(search_text__contains=term)
        else:
            root = term[:-1] if len(term) >= 5 and term.endswith("e") else term
            query |= Q(search_text__icontains=root)
    return query


def _window_qualifies(
    window: list[SourceBlock],
    *,
    refs: frozenset[str],
    terms: tuple[str, ...],
    needed: int,
    max_length: int,
) -> bool:
    if len(window) < 2:
        return False
    # Never mix page-addressed and block-key-addressed segments in one anchor.
    by_block = [b.page is None for b in window]
    if len(set(by_block)) != 1:
        return False
    if sum(len(b.text) for b in window) + (len(window) - 1) > max_length:
        return False
    # Require contiguous order so no hidden/redacted/out-of-scope block sits between them.
    if [b.order for b in window] != list(range(window[0].order, window[0].order + len(window))):
        return False
    combined = "\n".join(b.text for b in window)
    if instruction_content(combined):
        return False
    window_refs = _references(combined)
    if len(window_refs) > 1:
        return False
    if refs:
        if not window_refs.intersection(refs):
            return False
        per_block_refs = [_references(b.text) for b in window]
        per_block_terms = [matched_terms(b.text, terms) for b in window]
        # Must genuinely split across blocks: one block carries the reference without full terms,
        # and another block contributes complementary terms without repeating the reference.
        ref_only = any(r.intersection(refs) and len(t) < max(1, needed - 1) for r, t in zip(per_block_refs, per_block_terms, strict=True))
        term_contrib = any(not r.intersection(refs) and bool(t) for r, t in zip(per_block_refs, per_block_terms, strict=True))
        combined_terms = set().union(*per_block_terms)
        return ref_only and term_contrib and len(combined_terms) >= max(2, min(needed, len(terms)))
    # General-language multi-passage: combined window meets threshold while no single block does,
    # and every block at the boundary contributes at least one unique term.
    per_block_terms = [matched_terms(b.text, terms) for b in window]
    if any(len(t) >= needed for t in per_block_terms):
        return False
    combined_terms = set().union(*per_block_terms)
    if len(combined_terms) < needed:
        return False
    if not per_block_terms[0] or not per_block_terms[-1]:
        return False
    # Require genuine complementarity between first and last block.
    return bool(per_block_terms[0] - per_block_terms[-1]) and bool(per_block_terms[-1] - per_block_terms[0])


def find_adjacent_passages(
    proposition,
    current,
    reading_run_id,
    excluded,
    *,
    permitted_blocks,
    max_length: int,
    seen_block_ids=(),
) -> list[dict]:
    """Find bounded 2–3 block windows within one reading that together address the proposition."""
    matching = proposition["matching"]
    refs = matching.references
    terms = matching.general_terms
    if not current:
        return []
    if refs and len(terms) < 2:
        return []
    if not refs and len(terms) < 3:
        return []
    needed = required_term_count(len(terms))
    seed_q = _seed_filter(refs, terms)
    runs = ExtractionRun.objects.filter(pk__in=current.values()).exclude(
        version__evidence_item__label__in=excluded,
    )
    if reading_run_id is not None:
        runs = runs.filter(pk=reading_run_id)
    matching_runs = SourceBlock.objects.filter(run_id__in=runs.values("pk")).filter(seed_q).values("run_id").distinct()
    runs = runs.filter(pk__in=matching_runs).select_related("version__evidence_item")

    hits: list[dict] = []
    seen_existing: set[int] = set(seen_block_ids)
    used_windows: set[tuple[int, ...]] = set()
    used_multi_blocks: set[int] = set()
    for run in runs.iterator(chunk_size=32):
        if len(hits) >= MAX_HITS:
            break
        blocks_qs = permitted_blocks(run).exclude(block_type="sheet_row")
        seeds = list(blocks_qs.filter(seed_q).order_by("order")[:SEED_LIMIT])
        if not seeds:
            continue
        orders = set()
        for seed in seeds:
            for offset in range(-(MAX_WINDOW - 1), MAX_WINDOW):
                if seed.order + offset >= 0:
                    orders.add(seed.order + offset)
        by_order = {
            b.order: b
            for b in blocks_qs.filter(order__in=orders).order_by("order")
        }
        for seed in seeds:
            if len(hits) >= MAX_HITS or seed.pk in used_multi_blocks:
                continue
            found_window = None
            # Try tightest windows first (2 blocks, then 3 blocks) around the seed.
            for width in range(2, MAX_WINDOW + 1):
                for start_order in range(seed.order - width + 1, seed.order + 1):
                    window = [by_order.get(o) for o in range(start_order, start_order + width)]
                    if any(b is None or b.pk in used_multi_blocks for b in window):
                        continue
                    key = tuple(b.pk for b in window)
                    if key in used_windows or all(b.pk in seen_existing for b in window):
                        continue
                    if not refs and any(b.pk in seen_existing for b in window):
                        continue
                    if any(b.block_type == "chat_message" or SPEAKER.match(b.text) for b in window):
                        continue
                    if not _same_particulars(proposition["text"], "\n".join(b.text for b in window)):
                        continue
                    if _window_qualifies(window, refs=refs, terms=terms, needed=needed, max_length=max_length):
                        found_window = window
                        break
                if found_window is not None:
                    break
            if found_window is not None:
                key = tuple(b.pk for b in found_window)
                used_windows.add(key)
                used_multi_blocks.update(key)
                combined = "\n".join(b.text for b in found_window)
                absent = [term for term in terms if term not in matched_terms(combined, terms)]
                hits.append({
                    "reason": "Related wording is spread over passages that follow each other. "
                              + (f"Not found in them: {', '.join(absent)}. " if absent else "")
                              + "Check how the passages connect before accepting.",
                    "run": run,
                    "blocks": found_window,
                    "segments": [_segment_for(b) for b in found_window],
                    "combined_text": combined,
                    "match": "multi_passage",
                })
    return hits
