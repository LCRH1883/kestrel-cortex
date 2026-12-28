"""Bounded lexical retrieval and rank fusion for scoped evidence candidates."""

import re

from django.contrib.postgres.search import SearchQuery, SearchRank, SearchVectorExact, SearchVectorField
from django.db.models import F, Func, Q
from django.db.models.functions import Length

from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_core.extraction.pdf import normalize_for_search
from caseorg_core.search.advanced import combine

from . import sheet_interpretation
from .link_target_features import references as _references


POOL = 50
RESULTS = 16
_SPREADSHEET_KINDS = (DocumentVersion.Kind.CSV, DocumentVersion.Kind.XLSX)
_HANGUL = re.compile(r"[가-힣]")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?。！？])\s+|\n+")
_SHEET_WORD = re.compile(r"[a-z][a-z0-9'-]{2,}|[가-힣]{2,}")
_SHEET_STOP = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "was", "were", "are", "been",
    "has", "have", "had", "not", "but", "into", "onto", "over", "under", "about", "after",
    "before", "during", "between", "through", "will", "would", "could", "should",
})


def _term_present(normalized_text: str, term: str) -> bool:
    if _HANGUL.search(term):
        return bool(re.search(rf"(^|[^\w가-힣]){re.escape(term)}[가-힣]{{0,3}}($|[^\w가-힣])", normalized_text))
    # Allow simple inflectional prefixes/suffixes (e.g. repair/repaired/repairs, leak/leaking).
    root = term[:-1] if len(term) >= 5 and term.endswith("e") else term
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(root)}[a-z]{{0,4}}(?![a-z0-9])", normalized_text))


def matched_terms(text: str, terms: tuple[str, ...]) -> set[str]:
    normalized = normalize_for_search(text)
    return {term for term in terms if _term_present(normalized, term)}


def required_term_count(total_terms: int) -> int:
    if total_terms <= 3:
        return total_terms
    return min(4, max(3, (total_terms + 1) // 2))


def select_passage_span(text: str, terms: tuple[str, ...], max_length: int) -> tuple[int, int] | None:
    """Return a sentence/line-bounded passage window <= max_length covering the matched terms."""
    if len(text) <= max_length:
        return (0, len(text))
    spans: list[tuple[int, int]] = []
    pos = 0
    for boundary in _SENTENCE_SPLIT.finditer(text):
        part = text[pos:boundary.start()]
        if part.strip():
            lpad = len(part) - len(part.lstrip())
            rpad = len(part) - len(part.rstrip())
            spans.append((pos + lpad, boundary.start() - rpad))
        pos = boundary.end()
    tail = text[pos:]
    if tail.strip():
        lpad = len(tail) - len(tail.lstrip())
        rpad = len(tail) - len(tail.rstrip())
        spans.append((pos + lpad, len(text) - rpad))
    if not spans:
        return None
    best: tuple[int, int, tuple[int, int]] | None = None
    for i in range(len(spans)):
        start = spans[i][0]
        for j in range(i, min(len(spans), i + 4)):
            end = spans[j][1]
            if end - start > max_length:
                break
            hits = len(matched_terms(text[start:end], terms))
            if hits == 0:
                continue
            score = (hits, -(end - start))
            if best is None or score > (best[0], best[1]):
                best = (hits, -(end - start), (start, end))
    return best[2] if best is not None else None


def _general_lexical(terms: tuple[str, ...], current, reading_run_id, excluded, *, permitted_blocks, max_length):
    needed = required_term_count(len(terms))
    if not terms or len(terms) < 3 or not current:
        return []
    en_terms = [t for t in terms if not _HANGUL.search(t)]
    ko_terms = [t for t in terms if _HANGUL.search(t)]
    query_filter = Q()
    search_query = None
    if en_terms:
        # Use root prefixes via icontains OR tsvector so inflected general-language words match.
        for term in en_terms:
            root = term[:-1] if len(term) >= 5 and term.endswith("e") else term
            query_filter |= Q(search_text__icontains=root)
            sq = SearchQuery(term, config="simple")
            search_query = sq if search_query is None else (search_query | sq)
    if ko_terms:
        for term in ko_terms:
            query_filter |= Q(search_text__contains=term)
    runs = ExtractionRun.objects.filter(pk__in=current.values()).exclude(
        version__evidence_item__label__in=excluded,
    )
    if reading_run_id is not None:
        runs = runs.filter(pk=reading_run_id)
    matching_runs = SourceBlock.objects.filter(run_id__in=runs.values("pk")).filter(query_filter).values("run_id").distinct()
    runs = runs.filter(pk__in=matching_runs).select_related("version__evidence_item")
    ranked = []
    for run in runs.iterator(chunk_size=32):
        blocks = permitted_blocks(run).exclude(block_type="sheet_row").filter(query_filter).order_by("pk")
        for pk, text in blocks.values_list("pk", "text").iterator(chunk_size=50):
            hits = matched_terms(text, terms)
            if len(hits) < needed:
                continue
            span = select_passage_span(text, terms, max_length)
            if span is None:
                continue
            window_hits = matched_terms(text[slice(*span)], terms)
            if len(window_hits) < needed:
                continue
            coverage = len(window_hits) / len(terms)
            ranked.append((len(window_hits), coverage, -pk, pk, text, span))
    ranked.sort(reverse=True)
    return [
        {"key": pk, "text": text, "span": span, "match": ["lexical"]}
        for _, _, _, pk, text, span in ranked[:POOL]
    ]


def _sheet_content_terms(text: str, refs: frozenset[str]) -> tuple[str, ...]:
    normalized = normalize_for_search(text)
    for ref in refs:
        normalized = normalized.replace(ref, " ")
    terms: list[str] = []
    seen: set[str] = set()
    for token in _SHEET_WORD.findall(normalized):
        clean = token.strip("'-")
        min_len = 2 if _HANGUL.search(clean) else 4
        if len(clean) >= min_len and clean not in _SHEET_STOP and clean not in seen and not clean.isdigit():
            seen.add(clean)
            terms.append(clean)
    return tuple(terms[:12])


def _phrase_present(normalized_text: str, phrase: str) -> bool:
    tokens = normalize_for_search(phrase).split()
    return bool(tokens) and all(_term_present(normalized_text, token) for token in tokens)


def _sheet_lexical(proposition, current, reading_run_id, excluded, *, permitted_blocks, max_length):
    """Match spreadsheet data rows using resolved multi-row headers + visible verified cells."""
    matching = proposition["matching"]
    refs = matching.references
    related = matching.related_terms
    if related:
        mode = "related"
        object_title, actions = related
        query_terms = (normalize_for_search(object_title), *(normalize_for_search(a) for a in actions))
    elif refs:
        mode = "identifier"
        query_terms = _sheet_content_terms(proposition.get("text", ""), refs)
    elif len(matching.general_terms) >= 3:
        mode = "general"
        query_terms = matching.general_terms
    else:
        return []

    excluded_labels = {label for label in excluded if label}
    sheet_runs = ExtractionRun.objects.filter(
        pk__in=current.values(), version__kind__in=_SPREADSHEET_KINDS,
    )
    if excluded_labels:
        sheet_runs = sheet_runs.exclude(version__evidence_item__label__in=excluded_labels)
    if reading_run_id is not None:
        sheet_runs = sheet_runs.filter(pk=reading_run_id)

    prefilter = Q()
    if mode == "identifier":
        for ref in refs:
            prefilter |= Q(search_text__contains=ref)
    else:
        for term in query_terms:
            for token in term.split():
                if _HANGUL.search(token):
                    prefilter |= Q(search_text__contains=token)
                else:
                    root = token[:-1] if len(token) >= 5 and token.endswith("e") else token
                    prefilter |= Q(search_text__icontains=root)
    if not prefilter:
        return []

    matching_run_ids = (
        SourceBlock.objects.filter(run_id__in=sheet_runs.values("pk"), block_type="sheet_row")
        .filter(prefilter)
        .values("run_id")
        .distinct()
    )
    runs = sheet_runs.filter(pk__in=matching_run_ids).select_related("version__evidence_item")
    ranked = []
    for run in runs.iterator(chunk_size=16):
        blocks = list(
            permitted_blocks(run)
            .filter(block_type="sheet_row")
            .order_by("order", "pk")
            .only("pk", "order", "block_key", "block_type", "heading_path", "text", "geometry")
        )
        if not blocks:
            continue
        by_id = {b.pk: b for b in blocks}
        for region in sheet_interpretation.interpret_sheet(blocks):
            for row in region["data_rows"]:
                block = by_id.get(row["block_id"])
                if block is None or len(block.text) > max_length:
                    continue
                combined, values_text = sheet_interpretation.searchable_row_text(row)
                if not values_text:
                    continue
                if mode == "general":
                    needed = required_term_count(len(query_terms))
                    hits = matched_terms(combined, query_terms)
                    data_hits = matched_terms(values_text, query_terms)
                    if len(hits) < needed or not data_hits:
                        continue
                    score = (len(hits), len(hits) / len(query_terms), -block.pk)
                elif mode == "related":
                    object_title, actions = related
                    combined_norm = normalize_for_search(combined)
                    values_norm = normalize_for_search(values_text)
                    if not _phrase_present(combined_norm, object_title):
                        continue
                    matched_actions = [a for a in actions if _phrase_present(combined_norm, a)]
                    if not matched_actions:
                        continue
                    if not (_phrase_present(values_norm, object_title)
                            or any(_phrase_present(values_norm, a) for a in matched_actions)):
                        continue
                    row_refs = _references(values_text)
                    if refs and row_refs and row_refs.isdisjoint(refs):
                        continue
                    score = (1 + len(matched_actions), 1.0, -block.pk)
                else:
                    combined_refs = _references(combined)
                    row_refs = _references(values_text)
                    ref_hits = combined_refs.intersection(refs)
                    if not ref_hits or (row_refs and row_refs.isdisjoint(refs)):
                        continue
                    content_hits = matched_terms(combined, query_terms) if query_terms else set()
                    data_content_hits = matched_terms(values_text, query_terms) if query_terms else set()
                    if not row_refs.intersection(refs) and not data_content_hits:
                        continue
                    min_content = 0 if not query_terms else (1 if len(query_terms) <= 2 else 2)
                    if len(content_hits) < min_content:
                        continue
                    score = (len(ref_hits) + len(content_hits), (len(content_hits) + 1) / (len(query_terms) + 1), -block.pk)
                ranked.append((score, block.pk, block.text, (0, len(block.text))))
    ranked.sort(key=lambda item: item[0], reverse=True)
    return [
        {"key": pk, "text": text, "span": span, "match": ["lexical"]}
        for _, pk, text, span in ranked[:POOL]
    ]


def lexical(proposition, current, reading_run_id, excluded, *, permitted_blocks, max_length):
    matching = proposition["matching"]
    terms = matching.related_terms
    if not current:
        return []
    sheet_hits = _sheet_lexical(
        proposition, current, reading_run_id, excluded,
        permitted_blocks=permitted_blocks, max_length=max_length,
    )
    if not terms:
        if matching.references:
            return sheet_hits[:POOL]
        if len(matching.general_terms) < 3:
            return []
        prose_hits = _general_lexical(
            matching.general_terms, current, reading_run_id, excluded,
            permitted_blocks=permitted_blocks, max_length=max_length,
        )
        seen = {hit["key"] for hit in prose_hits}
        return [*prose_hits, *(hit for hit in sheet_hits if hit["key"] not in seen)][:POOL]
    object_title, actions = terms
    alternatives = SearchQuery(actions[0], config="simple")
    for action in actions[1:]:
        alternatives |= SearchQuery(action, config="simple")
    object_filter = Q()
    if _HANGUL.search(object_title):
        # The simple tokenizer keeps Korean particles attached to their noun.
        # Match the full title literally with an allowed trailing particle.
        title = re.escape(normalize_for_search(object_title))
        object_filter = Q(search_text__regex=rf"(^|[^[:alnum:]_]){title}([을를이가은는])?($|[^[:alnum:]_])")
        query = alternatives
    else:
        query = SearchQuery(object_title, config="simple") & alternatives
    vector = Func(
        F("search_text"), template="to_tsvector('simple'::regconfig, %(expressions)s)",
        output_field=SearchVectorField(),
    )
    match = SearchVectorExact(vector, query)
    runs = ExtractionRun.objects.filter(pk__in=current.values()).exclude(
        version__evidence_item__label__in=excluded,
    )
    if reading_run_id is not None:
        runs = runs.filter(pk=reading_run_id)
    matching_runs = SourceBlock.objects.filter(run_id__in=runs.values("pk")).filter(match, object_filter).values("run_id").distinct()
    runs = runs.filter(pk__in=matching_runs).select_related("version__evidence_item")
    ranked = []
    for run in runs.iterator(chunk_size=32):
        blocks = permitted_blocks(run).exclude(block_type="sheet_row").annotate(length=Length("text")).filter(
            length__lte=max_length,
        ).filter(match, object_filter).annotate(
            rank=SearchRank(vector, query, normalization=32),
        ).order_by("-rank", "pk")
        ranked.extend(blocks.values_list("pk", "text", "rank")[:POOL])
        ranked = sorted(ranked, key=lambda row: (-row[2], row[0]))[:POOL]
    prose_hits = [{"key": pk, "text": text, "match": ["lexical"]} for pk, text, _ in ranked]
    seen = {hit["key"] for hit in prose_hits}
    return [*prose_hits, *(hit for hit in sheet_hits if hit["key"] not in seen)][:POOL]


def fuse(lexical_hits, meaning_windows):
    spans = {hit["key"]: hit["span"] for hit in lexical_hits if "span" in hit}
    meaning = [{"key": hit.block_id, "text": hit.text, "match": ["semantic"]} for hit in meaning_windows]
    fused = combine(lexical_hits, meaning)[:RESULTS]
    for row in fused:
        if row["key"] in spans:
            row["span"] = spans[row["key"]]
    return fused
