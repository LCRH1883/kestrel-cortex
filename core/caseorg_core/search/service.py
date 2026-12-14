"""One search service for the UI, and later the AI assistant and MCP tools.

search(user, proceeding, q, mode, kinds, limit, offset, include_notes) -> dict

Scope is applied before anything is read: evidence comes only from versions
documents.scope lets this proceeding see, and only from each version's newest
READY extraction run; drafts, claims and pleadings come only from this
proceeding. Nothing here counts or names records outside that scope.

Modes
- exact:   labels, case aliases, binder locations (binders.services.resolve),
           claim IDs, paragraph numbers and the court file number. Never AI.
- literal: a quoted phrase, found in the normalized search text and then
           verified against the stored original text.
- text:    PostgreSQL full-text search ('simple' config, GIN indexes) ranked
           with ts_rank and excerpted with ts_headline; substring fallback for
           Korean/CJK queries or when full-text finds nothing.
- auto:    exact first, then literal if the query is quoted, else text.
- fuzzy:   exact references and optional indexed similar-spelling search.
- semantic/hybrid: opt-in local meaning search, alone or combined with ordinary search.

Operators (search.operators): ``kind:``, ``case:``, ``claim:``, ``incident:``, ``event:``,
``has:gap`` and ``review:proposed|reviewed`` are parsed out of ``q`` before any mode runs. The rest of the query is
searched as usual and the results are narrowed to the records the operators select; with no free text left, the
selected records are listed. Operators only ever remove results. Unrecognised ``name:value`` words stay in the
query as plain words and are returned in ``ignored_operators`` with a ``notice``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from django.db.models import BooleanField, Case, F, FloatField, JSONField, Prefetch, Q, TextField, When
from django.db.models.expressions import RawSQL

from caseorg_core.ai.services.local_embeddings import LocalEmbeddingError
from caseorg_core.cases.models import ClaimIssue, PleadingParagraph, Proceeding
from caseorg_core.citations.services import current_run_ids
from caseorg_core.citations.spreadsheets import cell_ranges, range_label
from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion, EvidenceItem
from caseorg_core.drafts import policy as draft_policy
from caseorg_core.drafts import services as draft_services
from caseorg_core.drafts.models import WorkingDocument, WorkingRevision
from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_core.extraction.pdf import normalize_for_search
from caseorg_core.platform import document_intelligence as rollout

from . import advanced, operators as query_operators
from . import providers as provider_registry
from . import semantic

MODES = ("auto", "exact", "literal", "text", *advanced.MODES)
KINDS = (
    "evidence_passage", "evidence_item", "binder_location", "claim", "pleading_paragraph", "draft", "proceeding",
)
CANDIDATE_CAP = 200  # per kind, before pagination
EXCERPT_CHARS = 220
HL_START, HL_STOP = "⟦", "⟧"  # sentinels for ts_headline; stripped from the excerpt
HEADLINE_OPTS = (
    f"StartSel={HL_START}, StopSel={HL_STOP}, MaxWords=32, MinWords=12, ShortWord=2, "
    "MaxFragments=2, FragmentDelimiter=\" … \""
)

CJK = re.compile(r"[ᄀ-ᇿ぀-ヿ㄰-㆏㐀-䶿一-鿿가-힯豈-﫿]")
QUOTES = "\"'“”‘’「」『』"
QUOTED_TOKENS = re.compile(r"""(?:["“「『]|(?<!\w)['‘])(?=\S)""")
DASH_CLASS = "[-‐‑‒–—―−﹘﹣－]"
ORIGIN_LABELS = {"ocr": "OCR text", "embedded": "", "mixed": "Embedded + OCR text", "transcription": "Transcription"}

# Full-text expressions: must match the GIN indexes in search/migrations exactly.
TSV_BLOCK = "to_tsvector('simple'::regconfig, \"extraction_sourceblock\".\"search_text\")"
TSV_REVISION = "to_tsvector('simple'::regconfig, \"drafts_workingrevision\".\"search_text\")"
TSQ = "websearch_to_tsquery('simple'::regconfig, %s)"


# ------------------------------------------------------------------ helpers


def is_quoted(q: str) -> bool:
    q = q.strip()
    return len(q) >= 2 and q[0] in QUOTES and q[-1] in QUOTES


def strip_quotes(q: str) -> str:
    return q.strip().strip(QUOTES).strip()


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
        esc = esc.replace("'", "['’]").replace("’", "['’]")
        parts.append(esc)
    return re.compile(r"\s+".join(parts), re.IGNORECASE)


def token_spans(text: str, tokens: list[str], *, source_offsets=False) -> list[tuple[int, int]]:
    spans = []
    low = text.casefold()
    # Sheet offsets must still address the original cells after a length-changing
    # fold such as ß -> ss. Most rows need no extra index.
    positions = ([i for i, ch in enumerate(text) for _ in ch.casefold()]
                 if source_offsets and len(low) != len(text) else None)
    for t in tokens:
        t = t.casefold()
        if not t:
            continue
        start = 0
        while (i := low.find(t, start)) >= 0:
            spans.append((positions[i], positions[i + len(t) - 1] + 1) if positions else (i, i + len(t)))
            start = i + len(t)
    spans.sort()
    merged: list[tuple[int, int]] = []
    for s, e in spans:
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(e, merged[-1][1]))
        else:
            merged.append((s, e))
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


# ------------------------------------------------------------------ scope


@dataclass
class Scope:
    proceeding: Proceeding
    items: dict[int, EvidenceItem] = field(default_factory=dict)
    versions: dict[int, DocumentVersion] = field(default_factory=dict)
    run_ids: list[int] = field(default_factory=list)
    coverage: dict = field(default_factory=dict)

    @classmethod
    def build(cls, proceeding: Proceeding) -> "Scope":
        sc = cls(proceeding)
        sc.items = {i.id: i for i in scope.visible_items(proceeding)}
        if sc.items:
            # Check each version's item and blob in one scoped query. Intersect the two reads
            # so a newly granted item cannot enter this request without an item record.
            versions = scope.all_visible_versions(proceeding).select_related("evidence_item")
            sc.versions = {v.id: v for v in versions if v.evidence_item_id in sc.items}
        vids = list(sc.versions)
        sc.run_ids = list(current_run_ids(vids).values())
        latest = dict(
            ExtractionRun.objects.filter(version_id__in=vids)
            .order_by("version_id", "-generation")
            .distinct("version_id")
            .values_list("version_id", "status")
        )
        processing = [v for v in vids if latest.get(v) in {ExtractionRun.Status.PENDING, ExtractionRun.Status.RUNNING}]
        failed = [v for v in vids if latest.get(v) in {ExtractionRun.Status.FAILED, ExtractionRun.Status.NEEDS_REVIEW}]
        unsupported = [v for v in vids if latest.get(v) in {ExtractionRun.Status.UNSUPPORTED, None}]
        sc.coverage = {
            "visible_versions": len(vids),
            "searchable_versions": len(sc.run_ids),
            "processing": len(processing),
            "failed": len(failed),
            "not_searchable": len(unsupported),
            "processing_labels": sorted({sc.versions[v].evidence_item.label for v in processing}),
            "failed_labels": sorted({sc.versions[v].evidence_item.label for v in failed}),
        }
        return sc


# ------------------------------------------------------------------ binders (W2), optional


def _binders():
    try:
        from caseorg_legal.binders import services as binder_services  # noqa: PLC0415
    except ImportError:
        return None
    return binder_services


def binder_locations(proceeding: Proceeding, version: DocumentVersion, page: int | None) -> list[dict]:
    b = _binders()
    if b is None or not hasattr(b, "placements_for"):
        return []
    try:
        rows = b.placements_for(proceeding, version, page)
    except Exception:  # noqa: BLE001 - binder lookup must never break search
        return []
    return [_binder_chip(r) for r in rows]


def _binder_chip(r: dict) -> dict:
    keys = ("binder", "edition", "volume", "tab", "leaf", "printed_label", "frozen", "source_page", "passage")
    return {k: r.get(k) for k in keys if k in r}


def case_aliases(proceeding: Proceeding, item: EvidenceItem) -> list[str]:
    b = _binders()
    if b is None or not hasattr(b, "aliases_for"):
        return []
    try:
        return [a.get("label") for a in b.aliases_for(proceeding, item) if a.get("label")]
    except Exception:  # noqa: BLE001
        return []


# ------------------------------------------------------------------ result builders


def reader_url(code: str, label: str, version: int, page: int | None) -> str:
    return f"/c/{code}/read/{label}?v={version}" + (f"&page={page}" if page else "")


def chat_url(code: str, label: str, version: int, seq: int, generation: int) -> str:
    return f"/c/{code}/chats/{label}?v={version}&gen={generation}&msg={seq}"


def passage_result(sc: Scope, block: SourceBlock, match: list[str], snippet: dict, span=None) -> dict:
    version = sc.versions[block.run.version_id]
    item = version.evidence_item
    code = sc.proceeding.code
    page = block.page if block.page is not None else block.page_hint
    locator = {"kind": "pdf_page", "page": page, "block_id": block.id, "run_id": block.run_id}
    if block.block_type == "sheet_row":
        locator.update(kind="sheet_row", block_key=block.block_key)
    if span:
        locator.update(start=span[0], end=span[1])
    out = {
        "kind": "evidence_passage",
        "key": f"block:{block.id}",
        "source_id": item.label,
        "label": item.label,
        "title": item.title,
        "source_version": version.number,
        "version": version.number,
        "page": page,
        "origin": block.origin,
        "origin_label": ORIGIN_LABELS.get(block.origin, ""),
        "locator": locator,
        "match": match,
        "url": (chat_url(code, item.label, version.number, int(block.block_key[1:]), block.run.generation)
                if version.kind == DocumentVersion.Kind.CHAT and block.block_key.startswith("m")
                else reader_url(code, item.label, version.number, page)),
        **snippet,
    }
    if block.block_type == "sheet_row":
        # Offsets refer to the stored source, never to the shortened excerpt.
        ranges = cell_ranges(block, *span) if span else []
        if ranges:
            locator["ranges"] = ranges
            locator["label"] = range_label(block, ranges)
            out["url"] += "&cell=" + ranges[0].split(":")[0]
        else:
            locator["label"] = " · ".join(block.heading_path)
        out["url"] += f"&row={block.pk}"
    if span:
        out["quote"] = block.text[span[0]:span[1]]
    return out


def item_result(sc: Scope, item: EvidenceItem, match: list[str], page: int | None = None,
                version_no: int | None = None, extra: dict | None = None) -> dict:
    versions = sorted((v for v in sc.versions.values() if v.evidence_item_id == item.id), key=lambda v: v.number)
    if version_no is not None:
        versions = [v for v in versions if v.number == version_no] or versions
    latest = versions[-1] if versions else None
    return {
        "kind": "evidence_item",
        "key": f"item:{item.id}",
        "label": item.label,
        "title": item.title,
        "version": latest.number if latest else None,
        "page": page,
        "filename": latest.original_name if latest else "",
        "match": match,
        "url": reader_url(sc.proceeding.code, item.label, latest.number, page) if latest else
        f"/c/{sc.proceeding.code}/evidence/{item.label}",
        "excerpt": item.title,
        "highlights": [],
        **(extra or {}),
    }


# ------------------------------------------------------------------ exact


CLAIM_ID = re.compile(r"^(?:(?P<code>[A-Za-z]\d+)[-\s]+)?(?P<id>[A-Za-z]{1,3}\d+(?:\.\d+)?)$")
PARAGRAPH = re.compile(r"^(?:¶+|para(?:graph)?\.?|par\.?)\s*(?P<label>\d+(?:\.\d+)?(?:\([a-z0-9]+\))?)$", re.I)
EV_LABEL = re.compile(r"^(?P<prefix>[A-Za-z]{1,4})[-\s]?0*(?P<num>\d{1,8})$")


def exact(sc: Scope, q: str, kinds: set[str]) -> tuple[list[dict], dict | None]:
    results: list[dict] = []
    resolver = None
    p = sc.proceeding
    text = strip_quotes(q)
    if not text:
        return results, None

    # Labels, case aliases, exhibit numbers and paper locations: W2's resolver.
    b = _binders()
    if b is not None and hasattr(b, "resolve"):
        try:
            r = b.resolve(p, text)
        except Exception:  # noqa: BLE001
            r = None
        if r and r.get("kind") in {"forward", "reverse", "ambiguous"}:
            resolver = {k: r.get(k) for k in ("kind", "interpretation", "message", "query")}
            results += _from_resolver(sc, r, kinds)

    # Evidence label (fallback when binders is unavailable or found nothing).
    if not any(x["kind"] == "evidence_item" for x in results) and (m := EV_LABEL.match(text)) and "evidence_item" in kinds:
        want = f"{m.group('prefix').upper()}{int(m.group('num'))}"
        for item in sc.items.values():
            lm = EV_LABEL.match(item.label)
            if lm and f"{lm.group('prefix').upper()}{int(lm.group('num'))}" == want:
                results.append(item_result(sc, item, ["exact_label"]))

    # Claim ID, e.g. A12 or C1-A12 (another proceeding's prefix matches nothing).
    if "claim" in kinds and (m := CLAIM_ID.match(text)):
        if not m.group("code") or m.group("code").upper() == p.code.upper():
            claim = (
                ClaimIssue.objects.filter(proceeding=p, local_id__iexact=m.group("id"))
                .prefetch_related(_paragraph_prefetch()).first()
            )
            if claim:
                results.append(claim_result(p, claim, ["exact_label"]))

    # Paragraph number in the current pleadings, e.g. ¶12 or para 12.
    if "pleading_paragraph" in kinds and (m := PARAGRAPH.match(text)):
        for para in _paragraphs(p).filter(label=m.group("label")):
            if para.version.is_current:
                results.append(paragraph_result(p, para, ["exact_label"], {"excerpt": para.text, "highlights": []}))

    # This proceeding's own court file number.
    # A case with no court file number yet has nothing to match here.
    if "proceeding" in kinds and p.court_file_number and _label_key(text) == _label_key(p.court_file_number):
        results.append({
            "kind": "proceeding", "key": f"proceeding:{p.id}", "title": p.title or p.display_label,
            "label": p.court_file_number,
            "excerpt": " · ".join(x for x in (p.code, p.court, p.court_file_number) if x), "highlights": [],
            "match": ["exact_label"], "url": f"/c/{p.code}",
        })
    return results, resolver


def _from_resolver(sc: Scope, r: dict, kinds: set[str]) -> list[dict]:
    out: list[dict] = []
    code = sc.proceeding.code
    items_by_label = {i.label: i for i in sc.items.values()}
    if r["kind"] == "forward" and r.get("item") and "evidence_item" in kinds:
        info = r["item"]
        item = items_by_label.get(info.get("label"))
        if item is not None:
            out.append(item_result(
                sc, item, ["exact_label"], page=info.get("page"), version_no=info.get("version"),
                extra={
                    "aliases": [a.get("label") for a in info.get("aliases") or [] if a.get("label")],
                    "matched": r.get("matched"),
                    "binder_locations": [_binder_chip(c) for c in r.get("candidates") or []],
                    "excerpt": r.get("message") or item.title,
                },
            ))
    elif r["kind"] in {"reverse", "ambiguous"} and "binder_location" in kinds:
        for c in r.get("candidates") or []:
            label = c.get("label")
            if label and label not in items_by_label:
                continue  # defence in depth: never show a source this proceeding can't see
            url = reader_url(code, label, c.get("version"), c.get("source_page")) if label else f"/c/{code}/binders"
            out.append({
                "kind": "binder_location",
                "key": f"leaf:{c.get('leaf_id')}",
                "label": label,
                "title": c.get("title") or (c.get("leaf_kind") or "").capitalize(),
                "version": c.get("version"),
                "page": c.get("source_page"),
                "interpretation": c.get("interpretation") or r.get("interpretation"),
                "binder_locations": [_binder_chip(c)],
                "aliases": c.get("aliases") or [],
                "claim_uses": c.get("claim_uses") or [],
                "excerpt": r.get("message") or "",
                "highlights": [],
                "match": ["exact_label"],
                "url": url,
            })
    return out


# ------------------------------------------------------------------ claims and pleadings


def _paragraph_prefetch():
    return Prefetch(
        "paragraph_links__paragraph",
        queryset=PleadingParagraph.objects.select_related("version__superseded_by"),
    )


def _paragraphs(p: Proceeding):
    return (
        PleadingParagraph.objects.filter(version__proceeding=p)
        .select_related("version__superseded_by")
        .prefetch_related("claim_links__claim")
        .order_by("version__filed_on", "version_id", "order")
    )


def claim_result(p: Proceeding, claim: ClaimIssue, match: list[str], snippet: dict | None = None) -> dict:
    paras = [l.paragraph for l in claim.paragraph_links.all()]
    current = [x for x in paras if x.version.is_current and x.version.author_id == claim.advanced_by_id]
    pleaded = current[0] if current else (paras[0] if paras else None)
    return {
        "kind": "claim",
        "key": f"claim:{claim.id}",
        "local_id": claim.local_id,
        "label": claim.local_id,
        "title": claim.title,
        "status": claim.status,
        "pleaded": pleaded.text if pleaded else "",
        "pleaded_at": f"{pleaded.version.get_doc_type_display()} ¶{pleaded.label}" if pleaded else None,
        "match": match,
        "url": f"/c/{p.code}/claims/{claim.local_id}",
        **(snippet or {"excerpt": pleaded.text if pleaded else claim.title, "highlights": []}),
    }


def paragraph_result(p: Proceeding, para: PleadingParagraph, match: list[str], snippet: dict) -> dict:
    claims = [l.claim for l in para.claim_links.all()]
    claim = claims[0] if claims else None
    return {
        "kind": "pleading_paragraph",
        "key": f"para:{para.id}",
        "label": f"¶{para.label}",
        "title": para.version.title,
        "doc_type": para.version.get_doc_type_display(),
        "filed_on": para.version.filed_on,
        "is_current": para.version.is_current,
        "claim_local_id": claim.local_id if claim else None,
        "match": match,
        "url": f"/c/{p.code}/claims/{claim.local_id}" if claim else f"/c/{p.code}",
        **snippet,
    }


def _text_match(text: str, mode: str, tokens: list[str], pattern: re.Pattern | None) -> list[tuple[int, int]]:
    if mode == "literal":
        return [m.span() for m in pattern.finditer(text)] if pattern else []
    norm = normalize_for_search(text)
    if all(t in norm for t in tokens):
        return token_spans(text, tokens) or [(0, 0)]
    return []


def case_records(p: Proceeding, mode: str, q: str, kinds: set[str]) -> list[dict]:
    """Claims (title) and pleading paragraphs (exact text). Small per-proceeding tables: matched in Python."""
    phrase = strip_quotes(q)
    tokens = normalize_for_search(phrase).split()
    pattern = literal_pattern(phrase) if mode == "literal" else None
    match = ["literal"] if mode == "literal" else ["keyword"]
    out: list[dict] = []
    if not tokens:
        return out
    if "claim" in kinds:
        for claim in ClaimIssue.objects.filter(proceeding=p).prefetch_related(_paragraph_prefetch()):
            spans = _text_match(claim.title, mode, tokens, pattern)
            if spans:
                out.append(claim_result(p, claim, match, {
                    "excerpt": claim.title, "highlights": [list(s) for s in spans if s[1] > s[0]],
                }))
            if len(out) >= CANDIDATE_CAP:
                break
    if "pleading_paragraph" in kinds:
        n = 0
        for para in _paragraphs(p):
            spans = _text_match(para.text, mode, tokens, pattern)
            if spans:
                out.append(paragraph_result(p, para, match, excerpt_around(para.text, [s for s in spans if s[1] > s[0]])))
                n += 1
                if n >= CANDIDATE_CAP:
                    break
    return out


# ------------------------------------------------------------------ evidence passages


def _blocks(sc: Scope):
    # Fetch cell offsets in the same query without loading page geometry for PDF hits.
    return (SourceBlock.objects.filter(run_id__in=sc.run_ids).select_related("run").defer("words", "geometry")
            .annotate(sheet_geometry=Case(When(block_type="sheet_row", then=F("geometry")), output_field=JSONField())))


def _sheet_keyword_match(block, terms):
    """Find a verified first hit in original code points, even if case folding expands a character."""
    if block.block_type != "sheet_row":
        return None
    matches = (re.search(rf"(?<!\w){re.escape(term)}(?!\w)", block.text, re.IGNORECASE) for term in terms if term)
    return min((m.span() for m in matches if m), default=None)


def passages_literal(sc: Scope, q: str) -> list[dict]:
    phrase = strip_quotes(q)
    pattern = literal_pattern(phrase)
    needle = normalize_for_search(phrase)
    if not pattern or not needle or not sc.run_ids:
        return []
    out = []
    for block in _blocks(sc).filter(search_text__contains=needle).order_by("run_id", "order")[:CANDIDATE_CAP]:
        spans = [m.span() for m in pattern.finditer(block.text)]
        if not spans:
            continue  # normalized hit that isn't verbatim in the stored text
        out.append(passage_result(sc, block, ["literal"], excerpt_around(block.text, spans), span=spans[0]))
    return out


def passages_text(sc: Scope, q: str) -> list[dict]:
    nq = normalize_for_search(q)
    if not nq or not sc.run_ids:
        return []
    if not has_cjk(nq):
        hits = list(
            _blocks(sc)
            .filter(RawSQL(f"{TSV_BLOCK} @@ {TSQ}", [nq], output_field=BooleanField()))
            .annotate(rank=RawSQL(f"ts_rank({TSV_BLOCK}, {TSQ})", [nq], output_field=FloatField()))
            .order_by("-rank", "run_id", "order")
            .values_list("id", flat=True)[:CANDIDATE_CAP]
        )
        if hits:
            heads = {
                b.id: b
                for b in _blocks(sc).filter(id__in=hits).annotate(
                    headline=RawSQL(
                        f"ts_headline('simple'::regconfig, \"extraction_sourceblock\".\"text\", {TSQ}, %s)",
                        [nq, HEADLINE_OPTS], output_field=TextField(),
                    )
                )
            }
            out = []
            for i in hits:
                block = heads[i]
                snippet = parse_headline(block.headline)
                terms = (snippet["excerpt"][a:b] for a, b in snippet["highlights"])
                out.append(passage_result(sc, block, ["keyword"], snippet,
                                          span=_sheet_keyword_match(block, terms)))
            return out
    # Korean/CJK (no word segmentation in 'simple'), or nothing found: substring match on every token.
    tokens = [t for t in nq.split() if t]
    qs = _blocks(sc)
    for t in tokens:
        qs = qs.filter(search_text__contains=t)
    out = []
    for block in qs.order_by("run_id", "order")[:CANDIDATE_CAP]:
        sheet = block.block_type == "sheet_row"
        spans = token_spans(block.text, tokens, source_offsets=sheet)
        out.append(passage_result(sc, block, ["substring"], excerpt_around(block.text, spans),
                                  span=spans[0] if sheet and spans else None))
    return out


def items_text(sc: Scope, q: str, mode: str) -> list[dict]:
    phrase = strip_quotes(q)
    tokens = normalize_for_search(phrase).split()
    if not tokens:
        return []
    names: dict[int, list[str]] = {}
    for item_id, name in scope.visible_acquisitions(sc.proceeding).values_list("evidence_item_id", "original_filename"):
        names.setdefault(item_id, []).append(name)
    pattern = literal_pattern(phrase) if mode == "literal" else None
    out = []
    for item in sc.items.values():
        fields = [item.label, item.title, *names.get(item.id, [])]
        hay = " ".join(fields)
        spans = _text_match(item.title, mode, tokens, pattern)
        ok = bool(spans) or (
            pattern.search(hay) if pattern else all(t in normalize_for_search(hay) for t in tokens)
        )
        if ok:
            out.append(item_result(sc, item, ["literal"] if mode == "literal" else ["keyword"], extra={
                "excerpt": item.title, "highlights": [list(s) for s in spans if s[1] > s[0]],
                "filenames": names.get(item.id, []),
            }))
    return out


# ------------------------------------------------------------------ drafts


def drafts_search(p: Proceeding, q: str, mode: str, include_notes: bool, user=None) -> list[dict]:
    """Notes and drafts of this proceeding whose sources are all permitted for the UI here.

    drafts.policy is asked per matched head revision before a hit is built, so a
    draft drawing on a revoked, sealed or never-granted source yields no title,
    snippet or count - unless a recorded DerivedUseApproval covers it.
    """
    ev = draft_policy.Evaluator(user, p)
    docs = WorkingDocument.objects.filter(proceeding=p, head__isnull=False)
    if not include_notes:
        docs = docs.exclude(kind=WorkingDocument.Kind.NOTE)
    head_ids = list(docs.values_list("head_id", flat=True))
    if not head_ids:
        return []
    revs = WorkingRevision.objects.filter(id__in=head_ids).select_related("document")
    phrase = strip_quotes(q)
    nq = normalize_for_search(phrase if mode == "literal" else q)
    tokens = normalize_for_search(phrase).split()
    if not nq:
        return []
    out = []
    if mode == "literal":
        pattern = literal_pattern(phrase)
        for rev in revs.filter(Q(search_text__contains=nq) | Q(document__title__icontains=phrase)):
            if not ev.permitted(rev, draft_policy.UI):
                continue
            plain = markdown_plain(rev.text)
            spans = [m.span() for m in pattern.finditer(plain)]
            if spans or pattern.search(rev.document.title):
                out.append(_draft_result(p, rev, ["literal"], excerpt_around(plain, spans)))
        return out
    matched: list[WorkingRevision] = []
    if not has_cjk(nq):
        matched = list(
            revs.filter(
                RawSQL(f"{TSV_REVISION} @@ {TSQ}", [nq], output_field=BooleanField())
                | Q(document__title__icontains=phrase)
            )
            .annotate(rank=RawSQL(f"ts_rank({TSV_REVISION}, {TSQ})", [nq], output_field=FloatField()))
            .order_by("-rank", "-document__updated_at")[:CANDIDATE_CAP]
        )
    if not matched:
        qs = revs
        for t in tokens:
            qs = qs.filter(Q(search_text__contains=t) | Q(document__title__icontains=t))
        matched = list(qs.order_by("-document__updated_at")[:CANDIDATE_CAP])
    for rev in matched:
        if not ev.permitted(rev, draft_policy.UI):
            continue
        plain = markdown_plain(rev.text)
        out.append(_draft_result(p, rev, ["keyword"], excerpt_around(plain, token_spans(plain, tokens))))
    return out


def _draft_result(p: Proceeding, rev: WorkingRevision, match: list[str], snippet: dict) -> dict:
    doc = rev.document
    return {
        "kind": "draft",
        "key": f"draft:{doc.id}",
        "id": doc.id,
        "title": doc.title,
        "label": "Note" if doc.kind == WorkingDocument.Kind.NOTE else "Draft",
        "format": doc.format,
        "privacy": doc.privacy,
        "origin": doc.origin,
        **draft_services.source_state(rev),
        "head_revision": rev.number,
        "updated_at": doc.updated_at,
        "match": match,
        "url": f"/c/{p.code}/drafts/{doc.id}",
        **snippet,
    }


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
    wanted = {k for k in (kinds or all_kinds) if k in all_kinds} or all_kinds
    limit = max(1, min(int(limit), 100))
    offset = max(0, int(offset))

    parsed = query_operators.parse(original, all_kinds)
    q = parsed.text
    if parsed.kinds is not None:
        wanted = wanted & parsed.kinds  # narrows only; may leave nothing to search
    sc = Scope.build(proceeding)
    results: list[dict] = []
    resolver = None
    effective: list[str] = []
    meaning_index = None
    selection = query_operators.select(user, proceeding, sc, parsed) if parsed.has_filters else None
    allowed = selection.keys if selection is not None else None
    notices = list(selection.notices) if selection is not None else []
    if not wanted:
        q = ""
        notices.append("The kind: filter names only kinds this search is not looking in.")

    if q:
        optional = mode in advanced.MODES
        base_mode = "auto" if optional else mode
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
                    sc = Scope.build(proceeding)
                    if parsed.has_filters:
                        selection = query_operators.select(user, proceeding, sc, parsed)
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
            text_mode = ("literal" if base_mode == "literal" or (base_mode == "auto" and is_quoted(q))
                         else "text" if base_mode in ("auto", "text") else None)
            if text_mode:
                effective.append(text_mode)
                if "evidence_passage" in wanted:
                    lexical += (passages_literal if text_mode == "literal" else passages_text)(sc, q)
                if "draft" in wanted:
                    lexical += drafts_search(proceeding, q, text_mode, include_notes, user)
                lexical += case_records(proceeding, text_mode, q, wanted)
                if "evidence_item" in wanted:
                    lexical += items_text(sc, q, text_mode)
            provider_hits, provider_errors = _provider_results(user, proceeding, q, base_mode, wanted, registered)
            lexical += provider_hits
        if extra.mode:
            effective.append(extra.mode)
        if mode == "hybrid" and extra.mode:
            if allowed is not None:
                lexical = [r for r in lexical if query_operators.result_key(r) in allowed]
            results += advanced.combine(lexical, extra.hits)
        else:
            results += lexical + extra.hits
    else:
        provider_errors = []
        if allowed:
            effective.append("filter")
            results += query_operators.listing(user, proceeding, sc, allowed, wanted)
        elif parsed.has_filters and allowed is None and wanted:
            notices.append("Add words to search for, or a filter such as claim:, incident:, has:gap or review:.")
    if allowed is not None:
        results = [r for r in results if query_operators.result_key(r) in allowed]
    if parsed.ignored:
        notices.append("Not recognised as search operators, so searched as plain words: "
                       + ", ".join(parsed.ignored) + ".")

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
        if r["kind"] == "evidence_passage":
            version = next(v for v in sc.versions.values() if v.evidence_item.label == r["label"] and v.number == r["version"])
            r["binder_locations"] = binder_locations(proceeding, version, r["page"])
            r["aliases"] = case_aliases(proceeding, version.evidence_item)
            r["case_label"] = r["aliases"][0] if r["aliases"] else None

    counts: dict[str, int] = {}
    for r in unique:
        counts[r["kind"]] = counts.get(r["kind"], 0) + 1
    return {
        "query": original,
        "text": q,
        "operators": parsed.applied,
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
        "offset": offset,
        "limit": limit,
        "has_more": offset + limit < len(unique),
        "capped": any(n >= CANDIDATE_CAP for n in counts.values()),
        "coverage": sc.coverage,
        **({"meaning_index": meaning_index} if meaning_index is not None else {}),
        "provider_errors": provider_errors,
    }


def _provider_results(user, proceeding: Proceeding, q: str, mode: str, wanted: set[str],
                      registered: dict) -> tuple[list[dict], list[str]]:
    """Hits from providers registered in search.providers (authorities, arguments, chronology, ...)."""
    out: list[dict] = []
    errors: list[str] = []
    normalized = normalize_for_search(strip_quotes(q))
    literal = mode == "literal" or (mode == "auto" and is_quoted(q))
    match = ["literal"] if literal else (["exact_label"] if mode == "exact" else ["keyword"])
    for kind, fn in sorted(registered.items()):
        if kind not in wanted:
            continue
        try:
            hits = fn(user=user, proceeding=proceeding, query=q, normalized=normalized, limit=CANDIDATE_CAP) or []
        except Exception:  # noqa: BLE001 - one provider must never break search
            errors.append(kind)
            continue
        ranked = sorted(
            (h for h in hits if isinstance(h, dict)), key=lambda h: -(h.get("score") or 0),
        )[:CANDIDATE_CAP]
        for hit in ranked:
            norm = provider_registry.normalize_hit(kind, hit, match)
            if norm is not None:
                out.append(norm)
    return out, errors
