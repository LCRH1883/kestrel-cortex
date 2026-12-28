"""One search service for the UI, and later the AI assistant and MCP tools.

search(user, proceeding, q, mode, kinds, limit, offset, include_notes) -> dict

Scope is applied before anything is read: evidence comes only from versions
documents.scope lets this proceeding see, and only from each version's newest
READY extraction run; drafts, claims and pleadings come only from this
proceeding. Nothing here counts or names records outside that scope.

Modes
- exact:   labels, case aliases, binder locations (cases.extensions),
           claim IDs, paragraph numbers and the court file number. Never AI.
- literal: a quoted phrase, found in the normalized search text and then
           verified against the stored original text.
- text:    PostgreSQL full-text search ('simple' config, GIN indexes) ranked
           with ts_rank and excerpted with ts_headline; substring fallback for
           Korean/CJK queries or when full-text finds nothing.
- auto:    exact first, then literal if the query is quoted, else text. A query that is only a date finds that day
           however it is written (search.written_dates).
- fuzzy:   exact references and optional indexed similar-spelling search.
- semantic/hybrid: opt-in local meaning search, alone or combined with ordinary search.

Text operators (search.operators.boolean): ``AND``, ``OR``, ``NOT``, brackets, ``"phrase"``, ``word*`` and
``"a b"~N`` run as ``to_tsquery`` on passages and drafts and as a Python check on small tables and provider hits.
Unreadable input falls back to the plain words with a notice.

Operators (search.operators): ``kind:``, ``claim:``, ``person:``, ``date:``, ``element:``, ``relation:``, ``binder:``
and others are parsed out of ``q`` before any mode runs. The rest of the query is searched as usual and the results are
narrowed to the records the operators select; with no free text left, the selected records are listed. Operators only
ever remove results. Unrecognised ``name:value`` words stay in the query as plain words and are returned in
``ignored_operators`` with a ``notice``; a wrongly written filter returns nothing and a ``notice`` saying why.
"""

from __future__ import annotations

from django.db.models import BooleanField, FloatField, Q, TextField, Value
from django.db.models.expressions import RawSQL
from django.db.models.functions import Replace

from caseorg_core.ai.services.local_embeddings import LocalEmbeddingError
from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.citations.services import TEXT_KINDS
from caseorg_core.documents import scope
from caseorg_core.drafts import policy as draft_policy
from caseorg_core.drafts.models import WorkingDocument, WorkingRevision
from caseorg_core.extraction.models import SourceBlock
from caseorg_core.extraction.pdf import normalize_for_search
from caseorg_core.platform import document_intelligence as rollout
from caseorg_core.transcripts import places as transcript_places

from . import advanced, filtering, places
from . import operators as query_operators
from . import providers as provider_registry
from . import semantic, written_dates
from .matching import (  # noqa: F401
    CJK, DASH_CLASS, EXCERPT_CHARS, HL_START, HL_STOP, MD_LINE_MARKERS, QUOTED_TOKENS, QUOTES, _OCR_WRAP,
    _block_keyword_match, _collapse, _label_key, _text_match, _wrapped_spans, excerpt_around,
    has_cjk, is_quoted, literal_pattern, markdown_plain, parse_headline, phrase_filter, phrase_spans, strip_quotes, token_spans,
)
from .search_scope import Scope, _blocks, _in_case_scope
from .results import (  # noqa: F401
    ORIGIN_LABELS, _binder_chip, _draft_result, _paragraph_prefetch, _paragraphs, binder_locations,
    add_paper_locations, binder_result, case_aliases, chat_url, claim_result, item_result, paragraph_result, passage_result,
    reader_url,
)
from .exact_refs import CLAIM_ID, EV_LABEL, PARAGRAPH, _from_resolver, exact  # noqa: F401

MODES = ("auto", "exact", "literal", "text", *advanced.MODES)
KINDS = (
    "evidence_passage", "evidence_item", "binder_location", "claim", "pleading_paragraph", "draft", "proceeding",
)
CANDIDATE_CAP = 200  # per kind, before pagination
FILTERED_CAP = 5000  # asked of a provider when a filter then keeps only some of its hits
HEADLINE_OPTS = (
    f"StartSel={HL_START}, StopSel={HL_STOP}, MaxWords=32, MinWords=12, ShortWord=2, "
    "MaxFragments=2, FragmentDelimiter=\" … \""
)

# Full-text expressions: must match the GIN indexes in search/migrations exactly.
TSV_BLOCK = "to_tsvector('simple'::regconfig, \"extraction_sourceblock\".\"search_text\")"
TSV_REVISION = "to_tsvector('simple'::regconfig, \"drafts_workingrevision\".\"search_text\")"
TSQ = "websearch_to_tsquery('simple'::regconfig, %s)"
BOOL_TSQ = "to_tsquery('simple'::regconfig, %s)"  # search.operators.boolean output only


def case_records(p: Proceeding, mode: str, q: str, kinds: set[str],
                 bq: query_operators.Boolean | None = None, when: written_dates.WrittenDate | None = None) -> list[dict]:
    """Claims (title) and pleading paragraphs (exact text). Small per-proceeding tables: matched in Python."""
    phrase = strip_quotes(q)
    tokens = bq.terms if bq else normalize_for_search(phrase).split()
    pattern = when.pattern if when else literal_pattern(normalize_for_search(phrase)) if mode == "literal" else None
    match = ["date"] if when else ["literal"] if mode == "literal" else ["keyword"]
    out: list[dict] = []
    if not tokens:
        return out
    if "claim" in kinds:
        for claim in ClaimIssue.objects.filter(proceeding=p).prefetch_related(_paragraph_prefetch()):
            spans = _text_match(claim.title, mode, tokens, pattern, bq)
            if spans:
                out.append(claim_result(p, claim, match, {
                    "excerpt": claim.title, "highlights": [list(s) for s in spans if s[1] > s[0]],
                }))
            if len(out) >= CANDIDATE_CAP:
                break
    if "pleading_paragraph" in kinds:
        n = 0
        for para in _paragraphs(p):
            spans = _text_match(para.text, mode, tokens, pattern, bq)
            if spans:
                out.append(paragraph_result(p, para, match, excerpt_around(para.text, [s for s in spans if s[1] > s[0]])))
                n += 1
                if n >= CANDIDATE_CAP:
                    break
    return out


def passages_literal(sc: Scope, q: str, when: written_dates.WrittenDate | None = None) -> list[dict]:
    phrase = strip_quotes(q)
    pattern = when.pattern if when else literal_pattern(normalize_for_search(phrase))
    needle = normalize_for_search(phrase)
    if not pattern or not needle or not sc.run_ids:
        return []
    out = []
    candidates = _blocks(sc).filter(when.where("search_text")) if when else _blocks(sc).alias(
        joined=Replace("search_text", Value("- "), Value(""), output_field=TextField())).filter(
        phrase_filter("search_text", needle) |
        (Q(origin=SourceBlock.Origin.OCR, search_text__contains="- ") & phrase_filter("joined", needle))
    )
    for block in candidates.order_by("run_id", "order")[:CANDIDATE_CAP]:
        spans = phrase_spans(block.text, pattern)
        if not spans and block.origin == SourceBlock.Origin.OCR:
            spans = _wrapped_spans(block.text, pattern)
        if not spans:
            continue  # normalized hit that isn't verbatim in the stored text
        out.append(passage_result(sc, block, ["date" if when else "literal"], excerpt_around(block.text, spans), span=spans[0]))
    return out


def passages_text(sc: Scope, q: str, bq: query_operators.Boolean | None = None) -> list[dict]:
    nq = normalize_for_search(q)
    if not nq or not sc.run_ids:
        return []
    tokens = bq.terms if bq else nq.split()
    tsq, arg = (BOOL_TSQ, bq.tsquery) if bq else (TSQ, nq)
    if bq or not has_cjk(nq):
        hits = list(
            _blocks(sc)
            .filter(RawSQL(f"{TSV_BLOCK} @@ {tsq}", [arg], output_field=BooleanField()))
            .annotate(rank=RawSQL(f"ts_rank({TSV_BLOCK}, {tsq})", [arg], output_field=FloatField()))
            .order_by("-rank", "run_id", "order")
            .values_list("id", flat=True)[:CANDIDATE_CAP]
        )
        if hits:
            heads = {
                b.id: b
                for b in _blocks(sc).filter(id__in=hits).annotate(
                    headline=RawSQL(
                        f"ts_headline('simple'::regconfig, \"extraction_sourceblock\".\"text\", {tsq}, %s)",
                        [arg, HEADLINE_OPTS], output_field=TextField(),
                    )
                )
            }
            out = []
            for i in hits:
                block = heads[i]
                snippet = parse_headline(block.headline)
                if not snippet["highlights"]:
                    # The index sees folded words such as strasse, but the
                    # headline is generated from the original text (Straße).
                    spans = token_spans(block.text, tokens)
                    if spans:
                        snippet = excerpt_around(block.text, spans)
                terms = (snippet["excerpt"][a:b] for a, b in snippet["highlights"])
                out.append(passage_result(sc, block, ["keyword"], snippet,
                                          span=_block_keyword_match(block, terms)))
            return out
    # Korean/CJK (no word segmentation in 'simple'), or nothing found: substring match on every token.
    qs = _blocks(sc)
    if bq:  # any looked-for word, then the whole expression checked in Python
        any_term = Q()
        for t in tokens:
            any_term |= Q(search_text__contains=t)
        qs = qs.filter(any_term)
    for t in [] if bq else tokens:
        qs = qs.filter(search_text__contains=t)
    out = []
    for block in qs.order_by("run_id", "order")[:CANDIDATE_CAP]:
        if bq and not bq.matches(block.text):
            continue
        spans = token_spans(block.text, tokens)
        out.append(passage_result(sc, block, ["substring"], excerpt_around(block.text, spans),
                                  span=spans[0] if spans and (block.page is None or block.block_type == "sheet_row") else None))
    return out


def items_text(sc: Scope, q: str, mode: str, bq: query_operators.Boolean | None = None,
               when: written_dates.WrittenDate | None = None) -> list[dict]:
    phrase = strip_quotes(q)
    tokens = bq.terms if bq else normalize_for_search(phrase).split()
    if not tokens:
        return []
    names: dict[int, list[str]] = {}
    for item_id, name in scope.visible_acquisitions(sc.proceeding).values_list("evidence_item_id", "original_filename"):
        names.setdefault(item_id, []).append(name)
    pattern = when.pattern if when else literal_pattern(normalize_for_search(phrase)) if mode == "literal" else None
    out = []
    for item in sc.items.values():
        fields = [item.label, item.title, *names.get(item.id, [])]
        hay = " ".join(fields)
        spans = _text_match(item.title, mode, tokens, pattern, bq)
        ok = bool(spans) or (
            bq.matches(hay) if bq else phrase_spans(hay, pattern) if pattern
            else all(t in normalize_for_search(hay) for t in tokens)
        )
        if ok:
            out.append(item_result(sc, item, ["date" if when else "literal" if mode == "literal" else "keyword"], extra={
                "excerpt": item.title, "highlights": [list(s) for s in spans if s[1] > s[0]],
                "filenames": names.get(item.id, []),
            }))
    return out


# ------------------------------------------------------------------ drafts


def drafts_search(p: Proceeding, q: str, mode: str, include_notes: bool, user=None,
                  bq: query_operators.Boolean | None = None,
                  when: written_dates.WrittenDate | None = None) -> list[dict]:
    """Notes and drafts of this proceeding whose sources are all permitted for the UI here.

    drafts.policy is asked per matched head revision before a hit is built, so a
    draft drawing on a revoked, sealed or never-granted source yields no title,
    snippet or count - unless a recorded DerivedUseApproval covers it.
    """
    ev = draft_policy.Evaluator(user, p)
    docs = WorkingDocument.objects.filter(proceeding=p, head__isnull=False)
    if not include_notes:
        docs = docs.exclude(kind=WorkingDocument.Kind.NOTE)
    titles = dict(docs.values_list("head_id", "title")) if mode == "literal" and not bq else None
    head_ids = list(titles) if titles is not None else list(docs.values_list("head_id", flat=True))
    if not head_ids:
        return []
    revs = WorkingRevision.objects.filter(id__in=head_ids).select_related("document__proceeding")
    phrase = strip_quotes(q)
    nq = normalize_for_search(phrase if mode == "literal" else q)
    tokens = bq.terms if bq else normalize_for_search(phrase).split()
    if not nq:
        return []
    out = []
    if mode == "literal" and not bq:
        pattern = when.pattern if when else literal_pattern(normalize_for_search(phrase))
        found = when.where("search_text") if when else phrase_filter("search_text", nq)
        title_hits = {pk: ranges for pk, title in titles.items() if (ranges := phrase_spans(title, pattern))}
        for rev in revs.filter(found | Q(pk__in=title_hits)):
            if not ev.permitted(rev, draft_policy.UI):
                continue
            plain = markdown_plain(rev.text)
            spans = phrase_spans(plain, pattern)
            if not spans and rev.pk in title_hits:
                plain, spans = titles[rev.pk], title_hits[rev.pk]
            if spans:
                out.append(_draft_result(p, rev, ["date" if when else "literal"], excerpt_around(plain, spans)))
        return out
    matched: list[WorkingRevision] = []
    tsq, arg = (BOOL_TSQ, bq.tsquery) if bq else (TSQ, nq)
    if bq or not has_cjk(nq):
        title = Q(id__in=[]) if bq else Q(document__title__icontains=phrase)
        matched = list(
            revs.filter(RawSQL(f"{TSV_REVISION} @@ {tsq}", [arg], output_field=BooleanField()) | title)
            .annotate(rank=RawSQL(f"ts_rank({TSV_REVISION}, {tsq})", [arg], output_field=FloatField()))
            .order_by("-rank", "-document__updated_at")[:CANDIDATE_CAP]
        )
    if not matched and bq:
        matched = [r for r in revs.order_by("-document__updated_at")
                   if bq.matches(r.search_text) or bq.matches(r.document.title)][:CANDIDATE_CAP]
    elif not matched:
        qs = revs
        for t in tokens:
            qs = qs.filter(Q(search_text__contains=t) | Q(document__title__icontains=t))
        matched = list(qs.order_by("-document__updated_at")[:CANDIDATE_CAP])
    for rev in matched:
        if not ev.permitted(rev, draft_policy.UI):
            continue
        plain = markdown_plain(rev.text)
        spans = token_spans(plain, tokens)
        if not spans and (title_spans := token_spans(rev.document.title, tokens)):
            plain, spans = rev.document.title, title_spans
        out.append(_draft_result(p, rev, ["keyword"], excerpt_around(plain, spans)))
    return out


# ------------------------------------------------------------------ entry point


def search(
    user, proceeding: Proceeding, q: str, mode: str = "auto", kinds: list[str] | None = None,
    limit: int = 20, offset: int = 0, include_notes: bool = True,
) -> dict:
    """Scoped search. `user` is the authenticated principal; nothing a caller supplies widens scope."""
    original = (q or "").strip()[:500]
    mode = mode if mode in MODES else "auto"
    registered = provider_registry.providers()
    all_kinds = set(KINDS) | set(registered) | {"person"}
    asked = places.read(kinds, all_kinds)
    wanted = set(asked) or all_kinds
    limit = max(1, min(int(limit), 100))
    offset = max(0, int(offset))

    parsed = query_operators.parse(original, all_kinds)
    q = parsed.text
    from caseorg_core.correspondence.services import search as mail_search

    mail = mail_search.parse_query(q)
    scoped_mail = bool(mail.scopes or mail.headers)
    bq, q, bool_notice = (query_operators.boolean(q) if mode not in ("exact", "literal") and not scoped_mail else (None, q, None))
    if parsed.kinds is not None:
        wanted = wanted & parsed.kinds  # narrows only; may leave nothing to search
    sc = places.narrow(Scope.build(proceeding), asked)
    results: list[dict] = []
    resolver = None
    effective: list[str] = []
    meaning_index = None
    selection = _select(user, proceeding, sc, parsed, q) if parsed.has_filters else None
    allowed = selection.keys if selection is not None else None
    removed_words = (query_operators.only_exclusions(parsed.text)
                     if allowed is not None and not scoped_mail and mode not in ("exact", "literal") else None)
    if removed_words:  # "person:Lee NOT draft": the filters select, the words only leave some out
        bool_notice = None
    notices = list(selection.notices) if selection is not None else []
    if bool_notice:
        notices.append(bool_notice)
    if bq is not None and mode in advanced.MODES:
        notices.append("AND, OR, NOT, phrases and wildcards use ordinary search.")
    if not wanted:
        q = ""
        notices.append("The kind: filter names only kinds this search is not looking in.")

    if scoped_mail:
        provider_errors = []
        parsed.applied.extend({"name": name, "value": value} for name, value in mail.scopes)
        notices.extend(mail.notices)
        if wanted and not mail.notices and allowed != set():
            results = _scoped_correspondence_results(user, sc, q, mail, wanted, registered, selection)
        if not results and not mail.notices:
            notices.append("No visible records match these search filters.")
        q = mail.text
        effective.append("filter")
    elif removed_words:
        effective.append("filter")
        without, provider_errors = filtering.matching_keys(user, sc, removed_words, wanted, registered, allowed)
        results += query_operators.listing(user, proceeding, sc, allowed - without, wanted)
    elif q:
        optional = mode in advanced.MODES and bq is None
        base_mode = "auto" if mode in advanced.MODES else mode
        exact_hits = []
        if base_mode in ("auto", "exact"):
            exact_hits, resolver = exact(sc, q, wanted)
            effective.append("exact")
        extra = advanced.Result()
        if optional and (allowed is None or allowed):
            ordinary = "References, numbers and quoted phrases use ordinary search."
            if not rollout.enabled(advanced.FEATURES[mode]):
                extra.notice = "This search mode is disabled on this installation. Showing ordinary search."
            elif exact_hits or resolver or QUOTED_TOKENS.search(q) or any(ch.isnumeric() for ch in q):
                extra.notice = ordinary
            elif ":" in q:
                extra.notice = "Search operators not recognised here use ordinary search."
            elif mode == "fuzzy":
                extra = advanced.fuzzy(sc, q, wanted, allowed)
            else:
                ids = advanced.selected_ids(allowed, "block:")
                if "evidence_passage" not in wanted or ids == set():
                    extra.notice = "Meaning search searches source passages. Showing ordinary search."
                else:
                    vector = None
                    try:
                        vector = semantic.query_vector(user, proceeding, q, ids)
                    except LocalEmbeddingError as exc:
                        extra.notice = f"{exc} Showing ordinary search."
                    # Do not reuse permissions or resolver metadata from before the model call.
                    sc = places.narrow(Scope.build(proceeding), asked)
                    if parsed.has_filters:
                        selection = _select(user, proceeding, sc, parsed, q)
                        allowed, notices = selection.keys, list(selection.notices)
                    exact_hits, resolver = exact(sc, q, wanted)
                    if exact_hits or resolver:
                        extra.notice = ordinary
                    elif not extra.notice:
                        extra = advanced.meaning(user, sc, vector, allowed)
            if extra.notice:
                notices.append(extra.notice)
            meaning_index = extra.index
        results += exact_hits
        provider_errors = []
        lexical = []
        if not extra.mode or mode == "hybrid":
            quoted = base_mode == "literal" or (base_mode == "auto" and is_quoted(q))
            text_mode = ("text" if bq else "literal" if quoted
                         else "text" if base_mode in ("auto", "text") else None)
            if text_mode:
                effective.append("operators" if bq else text_mode)
                # A failed calendar check must not fall through to a looser keyword
                # search that can resurrect a serial number as a result for that day.
                when = written_dates.read(q) if text_mode == "text" and not bq else None
                if when:
                    text_mode = "literal"
                if "evidence_passage" in wanted:
                    lexical += passages_literal(sc, q, when) if text_mode == "literal" else passages_text(sc, q, bq)
                if "draft" in wanted:
                    lexical += drafts_search(proceeding, q, text_mode, include_notes, user, bq, when)
                lexical += case_records(proceeding, text_mode, q, wanted, bq, when)
                if "evidence_item" in wanted:
                    lexical += items_text(sc, q, text_mode, bq, when)
            provider_hits, provider_errors = _provider_results(user, proceeding, q, base_mode, wanted, registered, bq,
                                                               selection)
            lexical += provider_hits
        if extra.mode:
            effective.append(extra.mode)
        if mode == "hybrid" and extra.mode:
            if allowed is not None:
                lexical = [r for r in lexical if selection.allows(query_operators.result_key(r))]
            results += advanced.combine(lexical, extra.hits)
        else:
            results += lexical + extra.hits
    else:
        provider_errors = []
        if allowed:
            effective.append("filter")
            results += query_operators.listing(user, proceeding, sc, allowed, wanted)
        elif parsed.has_filters and allowed is None and wanted:
            notices.append("Add words to search for, or a filter such as claim:, person:, date: or has:gap that "
                           "is not left out.")
    if selection is not None and selection.narrows:
        results = [r for r in results if selection.allows(query_operators.result_key(r))]
    results = [r for r in _in_case_scope(sc, results) if places.allows(asked, r)]
    if parsed.ignored:
        notices.append("Not recognised as search operators, so searched as plain words: "
                       + ", ".join(parsed.ignored) + ".")

    if selection is not None and selection.narrows and not results and not notices:
        notices.append("No visible records match these search filters.")

    results = places.as_messages(results)

    # Exact hits stay on top; later duplicates of the same record are dropped.
    seen: set[str] = set()
    unique = []
    for r in results:
        if r["key"] in seen:
            continue
        seen.add(r["key"])
        unique.append(r)

    page = unique[offset:offset + limit]
    for r in page:
        if selection is not None and (note := selection.notes.get(query_operators.result_key(r))):
            r["filter_note"] = note
    add_paper_locations(sc, page)
    transcript_places.search_places(proceeding.code, page, {
        r["locator"]["run_id"] for r in page
        if r["kind"] == "evidence_passage" and sc.passage_versions[r["key"]].kind in TEXT_KINDS})

    counts: dict[str, int] = {}
    for r in unique:
        counts[r["kind"]] = counts.get(r["kind"], 0) + 1
    return {
        "query": original,
        "text": q,
        "operators": parsed.applied,
        "text_query": bq.tsquery if bq else None,
        "ignored_operators": parsed.ignored,
        "notice": " ".join(notices) or None,
        "mode": mode,
        "effective_modes": effective,
        "proceeding": proceeding.code,
        "include_notes": include_notes,
        "resolver": resolver,
        "results": page,
        "total": len(unique),
        "counts": counts,
        "place_counts": places.counts(unique),
        "offset": offset,
        "limit": limit,
        "has_more": offset + limit < len(unique),
        "capped": any(n >= CANDIDATE_CAP for n in counts.values()),
        "coverage": sc.coverage,
        **({"meaning_index": meaning_index} if meaning_index is not None else {}),
        "provider_errors": provider_errors,
    }


def _select(user, proceeding, sc: Scope, parsed: query_operators.Parsed, q: str) -> query_operators.Selection:
    """What the filters allow; with words to search for, also which passages, before any of them is ranked or capped."""
    selection = query_operators.select(user, proceeding, sc, parsed)
    if q and selection.narrows:
        sc.selection = selection
        selection.load_passages(SourceBlock.objects.filter(run_id__in=sc.run_ids))
    return selection


def _scoped_correspondence_results(user, sc, query, mail, wanted, registered, selection):
    from caseorg_core.correspondence.services import search_scopes

    hits, _ = _provider_results(user, sc.proceeding, query, "auto", wanted & {"correspondence"}, registered,
                                selection=selection)
    allowed = selection.keys if selection is not None else None
    if mail.headers or "evidence_item" not in wanted:
        return hits

    versions = search_scopes.apply(sc.proceeding, mail.scopes, mailbox=False)
    if allowed is not None:
        versions = versions.filter(evidence_item_id__in=advanced.selected_ids(allowed, "item:"))
    if mail.text:
        from django.db.models import Exists, OuterRef, Q

        term = strip_quotes(mail.text)
        blocks = SourceBlock.objects.filter(
            run__version_id=OuterRef("pk"), run_id__in=sc.run_ids,
            search_text__contains=normalize_for_search(term),
        )
        if sc.out_of_scope is not None:
            blocks = blocks.exclude(pk__in=sc.out_of_scope.values("block_id"))
        versions = versions.filter(
            Q(evidence_item__title__icontains=term) | Q(evidence_item__label__iexact=term)
            | Q(original_name__icontains=term) | Exists(blocks)
        )
    if sc.narrowed:
        versions = versions.filter(pk__in=list(sc.versions))
    versions = versions.order_by("evidence_item_id", "-number").distinct("evidence_item_id")
    for version in versions[:CANDIDATE_CAP]:
        item = sc.items.get(version.evidence_item_id)
        if item is not None and version.id in sc.versions:
            hits.append(item_result(sc, item, ["operator"], version_no=version.number))
    return hits


def _provider_hits(fn, user, proceeding, q: str, bq: query_operators.Boolean | None, limit: int = CANDIDATE_CAP) -> list:
    """A provider's hits. Providers read plain words, so a boolean query asks once per looked-for word and keeps
    the hits whose title and excerpt satisfy the whole expression."""
    if bq is None:
        return fn(user=user, proceeding=proceeding, query=q, normalized=normalize_for_search(strip_quotes(q)),
                  limit=limit) or []
    hits: dict = {}
    for term in bq.terms:
        for h in fn(user=user, proceeding=proceeding, query=term, normalized=term, limit=limit) or []:
            if isinstance(h, dict):
                hits.setdefault(repr(h.get("key") or h.get("id") or h.get("title")), h)
    return [h for h in hits.values() if bq.matches(" ".join(
        str(h.get(f) or "") for f in ("title", "excerpt", "snippet", "text", "description")))]


def _provider_results(user, proceeding: Proceeding, q: str, mode: str, wanted: set[str],
                      registered: dict, bq: query_operators.Boolean | None = None,
                      selection: query_operators.Selection | None = None) -> tuple[list[dict], list[str]]:
    """Hits from providers registered in search.providers (authorities, arguments, chronology, ...)."""
    out: list[dict] = []
    errors: list[str] = []
    literal = not bq and (mode == "literal" or (mode == "auto" and is_quoted(q)))
    match = ["literal"] if literal else (["exact_label"] if mode == "exact" else ["keyword"])
    narrows = selection is not None and selection.narrows
    for kind, fn in sorted(registered.items()):
        if kind not in wanted:
            continue
        try:
            hits = _provider_hits(fn, user, proceeding, q, bq, FILTERED_CAP if narrows else CANDIDATE_CAP)
        except Exception:  # noqa: BLE001 - one provider must never break search
            errors.append(kind)
            continue
        ranked = sorted((h for h in hits if isinstance(h, dict)), key=lambda h: -(h.get("score") or 0))
        found = [n for h in ranked if (n := provider_registry.normalize_hit(kind, h, match)) is not None]
        if narrows:  # before the cap, so a record the filter keeps is not lost behind ones it drops
            found = [n for n in found if selection.allows(query_operators.result_key(n))]
        out += found[:CANDIDATE_CAP]
    return out, errors
