"""Optional evidence-search modes. Ordinary search never needs these providers."""

import logging
from collections import defaultdict
from dataclasses import dataclass, field

from django.db import DatabaseError
from django.db.models.functions import Left

from caseorg_core.platform.document_intelligence import Feature

from . import semantic, trigrams

logger = logging.getLogger(__name__)

FEATURES = {"fuzzy": Feature.SIMILAR_SPELLING, "semantic": Feature.MEANING_SEARCH, "hybrid": Feature.COMBINED_SEARCH}
MODES = tuple(FEATURES)


@dataclass
class Result:
    mode: str | None = None
    hits: list[dict] = field(default_factory=list)
    notice: str = ""
    index: dict | None = None


def selected_ids(allowed: set[str] | None, prefix: str) -> set[int] | None:
    if allowed is None:
        return None
    return {int(key.removeprefix(prefix)) for key in allowed if key.startswith(prefix)}


def fuzzy(sc, query: str, wanted: set[str], allowed: set[str] | None) -> Result:
    from . import service

    ids = selected_ids(allowed, "block:")
    passages = "evidence_passage" in wanted and ids != set()
    person_ids = selected_ids(allowed, "person:")
    people = "person" in wanted and person_ids != set()
    if not passages and not people:
        return Result(notice="Similar spelling searches source passages and people. Showing ordinary search.")
    terms = trigrams.terms_for(query)
    if not terms:
        return Result(notice="Similar spelling needs a longer word. Showing ordinary search.")
    try:
        cap = trigrams.capability()
        if not cap.ready or cap.schema is None:
            return Result(notice=f"{cap.detail}. Showing ordinary search.")
        hits = []
        with trigrams.scoring():
            if passages:
                blocks = service._blocks(sc)
                if ids is not None:
                    blocks = blocks.filter(pk__in=ids)
                blocks = _bounded_text(blocks, trigrams.MAX_PASSAGE)
                for block in trigrams.ranked(blocks, trigrams.PASSAGE_EXPR, terms, cap.schema)[:service.CANDIDATE_CAP]:
                    block.text = block.bounded_text
                    spans = trigrams.source_spans(block.text, terms)
                    if spans:
                        hits.append(service.passage_result(
                            sc, block, ["similar_spelling"], service.excerpt_around(block.text, spans), span=spans[0],
                        ))
            if people:
                hits += trigrams.people(sc.proceeding, terms, cap.schema, service.CANDIDATE_CAP, person_ids)
    except DatabaseError as exc:
        logger.warning("Similar-spelling search unavailable: %s", type(exc).__name__)
        return Result(notice="The similar-spelling index could not be searched. Showing ordinary search.")
    return Result(mode="fuzzy", hits=hits)


def meaning(user, sc, vector: semantic.QueryVector | None, allowed: set[str] | None) -> Result:
    from . import service

    ids = selected_ids(allowed, "block:")
    if sc.narrowed:  # before ranking, so the best of this place are not lost behind better hits elsewhere
        here = set(service._blocks(sc).order_by().values_list("pk", flat=True))
        ids = here if ids is None else ids & here
    hits, index = semantic.ranked(user, sc.proceeding, vector, block_ids=ids, limit=service.CANDIDATE_CAP)
    if not index["indexed"]:
        return Result(notice="No permitted passages are indexed for meaning search. Showing ordinary search.", index=index)
    if vector is None:
        return Result(notice="The meaning index changed. Showing ordinary search.", index=index)
    blocks = {
        block.pk: block for block in _bounded_text(
            service._blocks(sc).filter(pk__in=[window.block_id for window, _ in hits]), semantic.MAX_SOURCE,
        )
    }
    rows = []
    for window, score in hits:
        block = blocks.get(window.block_id)
        if block is None or block.bounded_text[window.start:window.end] != window.text:
            continue
        block.text = block.bounded_text
        hit = service.passage_result(sc, block, ["meaning"], service.excerpt_around(window.text, []),
                                     span=(window.start, window.end))
        rows.append({**hit, "score": score})
    notice = "Meaning search covers only part of the permitted text." if index["partial"] else ""
    return Result(mode="semantic", hits=rows, notice=notice, index=index)


def _bounded_text(queryset, length):
    return queryset.defer("text", "search_text").annotate(bounded_text=Left("text", length))


def combine(lexical: list[dict], meaning: list[dict]) -> list[dict]:
    """Reciprocal rank fusion. Duplicates retain the meaning span and both reasons."""
    scores: dict[str, float] = defaultdict(float)
    hits = {}
    for ranked in (lexical, meaning):
        seen = set()
        for rank, hit in enumerate(ranked, start=1):
            key = hit["key"]
            if key in seen:
                continue
            seen.add(key)
            scores[key] += 1 / (60 + rank)
            matches = [*hits[key]["match"], *hit["match"]] if key in hits else hit["match"]
            hits[key] = {**hit, "match": list(dict.fromkeys(matches))}
    return [hits[key] for key in sorted(hits, key=lambda key: -scores[key])]
