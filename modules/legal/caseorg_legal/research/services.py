"""Search, read and save Canadian case law from A2AJ.

Each function here is one user action and makes the requests that action needs
(plus, at most once a day, the coverage list used to name courts). Nothing is
prefetched. Texts from A2AJ are unofficial copies; saved copies say so in their
header. CanLII links are built offline (authorities.canlii_links); CanLII is
never contacted.
"""

from __future__ import annotations

import re
import time
import uuid
from datetime import date
from html.parser import HTMLParser
from io import BytesIO

from django.db import transaction
from django.utils import timezone

from caseorg_legal.authorities import canlii_links
from caseorg_legal.authorities import services as authority_services
from caseorg_legal.authorities.decision_text import A2AJ_COPY
from caseorg_legal.authorities.models import Authority
from caseorg_core.cases.models import Proceeding

from . import a2aj

PROVIDER_INFO = {
    "name": "A2AJ (Access to Algorithmic Justice, York University)",
    "site": "https://a2aj.ca",
    "api": "https://api.a2aj.ca",
    "coverage_note": (
        "A2AJ covers the Supreme Court of Canada, the federal courts, the Court of Appeal for Ontario, "
        "British Columbia courts and several other courts and tribunals, plus federal and some provincial "
        "legislation. It does not cover the Ontario Superior Court of Justice, Alberta or Quebec courts: "
        "search CanLII in your browser for those. Texts are unofficial copies; check the official source "
        "before relying on them."
    ),
    "privacy_note": (
        "When this is on, only what you type into the case-law search, the filters you choose, or a citation "
        "you open is sent to A2AJ. Case content, evidence, notes and proceeding names are never sent. "
        "Every request is logged."
    ),
}

COVERAGE_TTL_S = 24 * 3600
COVERAGE_RETRY_S = 10 * 60
_coverage_cache: dict[str, tuple[float, list[dict]]] = {}
_coverage_failed: dict[str, float] = {}

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}")
_URL = re.compile(r"^https?://[^\s<>\"'\\]{1,490}$", re.IGNORECASE)


class BadInput(a2aj.ResearchError):
    status = 400
    code = ""


class ImportFailed(a2aj.ResearchError):
    status = 500
    code = "import_failed"


def clear_coverage_cache() -> None:
    _coverage_cache.clear()
    _coverage_failed.clear()


# ------------------------------------------------------------------ snippet


class _SnippetParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.em = 0
        self.parts: list[dict] = []

    def handle_starttag(self, tag, attrs):
        if tag == "em":
            self.em += 1
        elif tag == "br":
            self._add("\n")

    def handle_endtag(self, tag):
        if tag == "em" and self.em:
            self.em -= 1

    def handle_data(self, data):
        self._add(data)

    def _add(self, text: str):
        if not text:
            return
        hit = self.em > 0
        if self.parts and self.parts[-1]["hit"] == hit:
            self.parts[-1]["text"] += text
        else:
            self.parts.append({"text": text, "hit": hit})


def snippet_segments(html: str) -> list[dict]:
    """A2AJ's HTML snippet as plain-text segments; <em> marks hits, every other tag is dropped."""
    if not isinstance(html, str) or not html:
        return []
    parser = _SnippetParser()
    try:
        parser.feed(html[:20000])
        parser.close()
    except Exception:  # noqa: BLE001 - never fail a search on a snippet
        return [{"text": re.sub(r"<[^>]*>", "", html), "hit": False}]
    return [p for p in parser.parts if p["text"]]


# ------------------------------------------------------------------ coverage / court names


def coverage(doc_type: str, *, user=None, proceeding: Proceeding | None = None) -> list[dict]:
    """Coverage rows for a doc type; cached in-process for 24 hours."""
    cached = _coverage_cache.get(doc_type)
    if cached and time.monotonic() - cached[0] < COVERAGE_TTL_S:
        return cached[1]
    data = a2aj.get("coverage", {"doc_type": doc_type}, user=user, proceeding=proceeding)
    rows = []
    for r in data.get("results") or []:
        if not isinstance(r, dict) or not isinstance(r.get("dataset"), str):
            continue
        rows.append({
            "dataset": r["dataset"],
            "name": _str(r.get("description_en")) or r["dataset"],
            "name_fr": _str(r.get("description_fr")),
            "earliest": _date(r.get("earliest_document_date")),
            "latest": _date(r.get("latest_document_date")),
            "count": r.get("number_of_documents") if isinstance(r.get("number_of_documents"), int) else None,
        })
    _coverage_cache[doc_type] = (time.monotonic(), rows)
    _coverage_failed.pop(doc_type, None)
    return rows


def _court_names(doc_type: str, lang: str, *, user, proceeding) -> dict[str, str]:
    """Dataset → court name. Fetches coverage lazily once; never fails the caller."""
    cached = _coverage_cache.get(doc_type)
    rows = None
    if cached and time.monotonic() - cached[0] < COVERAGE_TTL_S:
        rows = cached[1]
    elif time.monotonic() - _coverage_failed.get(doc_type, -1e9) >= COVERAGE_RETRY_S:
        try:
            rows = coverage(doc_type, user=user, proceeding=proceeding)
        except a2aj.ResearchError:
            _coverage_failed[doc_type] = time.monotonic()
    if rows is None and cached:
        rows = cached[1]  # stale is better than nothing
    names = {}
    for r in rows or []:
        names[r["dataset"]] = (r["name_fr"] if lang == "fr" and r["name_fr"] else r["name"])
    return names


def cached_court_names(doc_type: str, lang: str) -> dict[str, str]:
    """Dataset → court name from the coverage list already in memory; never fetches."""
    cached = _coverage_cache.get(doc_type)
    return {r["dataset"]: (r["name_fr"] if lang == "fr" and r["name_fr"] else r["name"])
            for r in (cached[1] if cached else [])}


def _court(dataset: str, names: dict[str, str]) -> str:
    if dataset in names:
        return names[dataset]
    known = canlii_links.COURTS.get(dataset)
    return known.name if known else dataset


# ------------------------------------------------------------------ mapping


def _str(v) -> str:
    return v.strip() if isinstance(v, str) else ""


def _date(v) -> str | None:
    v = _str(v)
    if not _DATE.match(v):
        return None
    try:
        return date.fromisoformat(v[:10]).isoformat()
    except ValueError:
        return None


def _url(v) -> str:
    v = _str(v)
    return v if _URL.match(v) else ""


def _pick(raw: dict, field: str, lang: str) -> str:
    other = "fr" if lang == "en" else "en"
    return _str(raw.get(f"{field}_{lang}")) or _str(raw.get(f"{field}_{other}"))


def _canlii(citation_en: str, lang: str) -> dict:
    """Offline CanLII ids and link for a neutral citation of a court in the table; else blanks."""
    out = {"canlii_url": "", "canlii_db": "", "canlii_case_id": "", "jurisdiction": "", "year": None}
    if not citation_en:
        return out
    parsed = canlii_links.parse_reference(citation_en)
    f = parsed["fields"]
    if f.get("year"):
        out["year"] = f["year"]
    if parsed["kind"] != "neutral_citation" or not parsed["url_derived"]:
        return out
    known = canlii_links.COURTS_BY_DB.get(f["canlii_db"])
    if known is None:
        return out
    out.update(
        canlii_db=f["canlii_db"], canlii_case_id=f["canlii_case_id"], jurisdiction=f["jurisdiction"],
        canlii_url=canlii_links.case_url(lang, known[1].folder, f["canlii_db"], f["year"], f["canlii_case_id"]),
    )
    return out


def _existing(*citations: str, canlii_db: str = "", canlii_case_id: str = "") -> Authority | None:
    for i, cite in enumerate(c for c in citations if c):
        found = authority_services.find_existing(
            neutral_citation=cite,
            canlii_db=canlii_db if i == 0 else "", canlii_case_id=canlii_case_id if i == 0 else "",
        )
        if found:
            return found
    if canlii_case_id:
        return authority_services.find_existing(canlii_db=canlii_db, canlii_case_id=canlii_case_id)
    return None


def _existing_ref(a: Authority | None) -> dict | None:
    return {"id": a.id, "citation": a.citation} if a else None


def _meta(raw: dict, lang: str, names: dict[str, str]) -> dict:
    citation = _pick(raw, "citation", lang)
    citation_en = _str(raw.get("citation_en")) or citation
    dataset = _str(raw.get("dataset"))
    canlii = _canlii(citation_en, lang)
    count = raw.get("citing_cases_count")
    return {
        "citation": citation,
        "citation2": _pick(raw, "citation2", lang),
        "name": _pick(raw, "name", lang),
        "date": _date(raw.get(f"document_date_{lang}")) or _date(raw.get("document_date_en"))
        or _date(raw.get("document_date_fr")),
        "dataset": dataset,
        "court": _court(dataset, names),
        "url": _url(raw.get(f"url_{lang}")) or _url(raw.get(f"source_url_{lang}")) or _url(raw.get("url_en"))
        or _url(raw.get("source_url_en")),
        "canlii_url": canlii["canlii_url"],
        "citing_cases_count": count if isinstance(count, int) and not isinstance(count, bool) else None,
        "_canlii": canlii,
        "_citations": [citation_en, _str(raw.get("citation_fr"))],
    }


def _public(meta: dict) -> dict:
    return {k: v for k, v in meta.items() if not k.startswith("_")}


def _existing_for_meta(meta: dict) -> Authority | None:
    c = meta["_canlii"]
    return _existing(*meta["_citations"], canlii_db=c["canlii_db"], canlii_case_id=c["canlii_case_id"])


def _first(data: dict) -> dict | None:
    results = data.get("results") if isinstance(data, dict) else None
    if isinstance(results, list) and results and isinstance(results[0], dict):
        return results[0]
    return None


# ------------------------------------------------------------------ actions


def search(*, user, proceeding: Proceeding, q: str, search_type: str, doc_type: str, dataset: str,
           start_date: str, end_date: str, sort: str, lang: str, size: int) -> dict:
    params = {
        "query": q, "search_type": search_type, "doc_type": doc_type, "size": size,
        "search_language": lang, "sort_results": sort, "dataset": dataset,
        "start_date": start_date, "end_date": end_date,
    }
    data = a2aj.get("search", params, user=user, proceeding=proceeding, query=q)
    raw_hits = [r for r in (data.get("results") or []) if isinstance(r, dict)]
    names = _court_names(doc_type, lang, user=user, proceeding=proceeding) if raw_hits else {}
    results = []
    for raw in raw_hits:
        meta = _meta(raw, lang, names)
        hit = _public(meta)
        hit["snippet"] = snippet_segments(raw.get("snippet"))
        hit["existing"] = _existing_ref(_existing_for_meta(meta)) if doc_type == "cases" else None
        results.append(hit)
    return {"query": q, "results": results}


def document(*, user, proceeding: Proceeding, citation: str, doc_type: str, lang: str, start: int,
             length: int) -> dict:
    # Ask for one character more than shown, to know whether there is more.
    params = {"citation": citation, "doc_type": doc_type, "output_language": lang,
              "start_char": start, "end_char": start + length + 1}
    data = a2aj.get("fetch", params, user=user, proceeding=proceeding, query=citation)
    raw = _first(data)
    if raw is None:
        raise a2aj.NotFound("A2AJ has no document with that citation.")
    names = _court_names(doc_type, lang, user=user, proceeding=proceeding)
    meta = _meta(raw, lang, names)
    text = raw.get(f"unofficial_text_{lang}")
    text = text if isinstance(text, str) else ""
    has_more = len(text) > length
    text = text[:length]
    return {
        **_public(meta),
        "upstream_license": _str(raw.get("upstream_license")),
        "unofficial": True,
        "text": text,
        "start": start,
        "end": start + len(text),
        "has_more": has_more,
        "existing": _existing_ref(_existing_for_meta(meta)) if doc_type == "cases" else None,
    }


def _already_saved(authority: Authority, *, proceeding, user, case_note: str) -> dict:
    if case_note:
        authority_services.create_note(proceeding=proceeding, authority=authority, user=user, body=case_note)
    return {"authority": authority_services.authority_detail(authority, proceeding), "already_saved": True,
            "imported_label": None}


def _safe_filename(citation: str, name: str) -> str:
    stem = f"{citation} - {name}" if name else citation
    stem = re.sub(r"[\x00-\x1f\x7f/\\:*?\"<>|]+", " ", stem)
    stem = " ".join(stem.split()).strip(" .")[:200] or "decision"
    return f"{stem}.md"


_MD_LEAD = re.compile(r"^(\s{0,3})([#>|=+\-*_`~<])")
_MD_NUMBERED = re.compile(r"^(\s{0,3}\d{1,9})([.)])(\s)")


def _markdown_copy(meta: dict, text: str, license_text: str, lang: str) -> bytes:
    """The saved copy: a header naming the source, then the text with one paragraph per line."""
    today = timezone.localdate().isoformat()
    cites = ", ".join(c for c in (meta["citation"], meta["citation2"]) if c)
    header = [
        f"# {meta['name'] or meta['citation']}",
        "",
        f"- Citation: {cites}",
        f"- Court: {meta['court']}",
    ]
    if meta["date"]:
        header.append(f"- Decision date: {meta['date']}")
    header += [
        f"- Official source: {meta['url'] or 'not given'}",
        "- Unofficial copy via A2AJ (Access to Algorithmic Justice, York University), https://api.a2aj.ca",
        f"- Retrieved: {today}",
        f"- Language: {lang}",
        f"- Upstream licence: {license_text or 'not given'}",
        "",
        "Check the official source before relying on this copy.",
        "",
        "---",
        "",
        "",
    ]
    body = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = line.rstrip()
        if not line.strip():
            continue
        # Keep the court's words as text, not Markdown structure.
        line = _MD_LEAD.sub(lambda m: m.group(1) + "\\" + m.group(2), line)
        body.append(_MD_NUMBERED.sub(lambda m: m.group(1) + "\\" + m.group(2) + m.group(3), line))
    return ("\n".join(header) + "\n\n".join(body) + "\n").encode("utf-8")


def save(*, user, proceeding: Proceeding, citation: str, doc_type: str, case_note: str, general_notes: str,
         import_copy: bool, lang: str = "en") -> tuple[dict, bool]:
    """Save a decision as an Authority. Returns (payload, created)."""
    if doc_type != "cases":
        raise BadInput("Saving legislation isn't supported yet.")
    a2aj.require_enabled()
    case_note = case_note.strip()

    pre = _canlii(citation, lang)
    existing = _existing(citation, canlii_db=pre["canlii_db"], canlii_case_id=pre["canlii_case_id"])
    if existing is not None:
        return _already_saved(existing, proceeding=proceeding, user=user, case_note=case_note), False

    params = {"citation": citation, "doc_type": doc_type, "output_language": lang}
    if not import_copy:
        params.update(start_char=0, end_char=1)  # details only, not the text
    data = a2aj.get("fetch", params, user=user, proceeding=proceeding, query=citation)
    raw = _first(data)
    if raw is None:
        raise a2aj.NotFound("A2AJ has no document with that citation.")
    names = _court_names(doc_type, lang, user=user, proceeding=proceeding)
    meta = _meta(raw, lang, names)
    if not meta["citation"]:
        raise a2aj.UpstreamError("A2AJ sent a decision without a citation.")
    existing = _existing_for_meta(meta)
    if existing is not None:
        return _already_saved(existing, proceeding=proceeding, user=user, case_note=case_note), False

    c = meta["_canlii"]
    year = c["year"] or (int(meta["date"][:4]) if meta["date"] else None)
    fields = {
        "style_of_cause": (meta["name"] or meta["citation"])[:300],
        "neutral_citation": meta["citation"][:80],
        "reporter_citation": meta["citation2"][:200],
        "court": meta["court"][:160],
        "year": year,
        "decision_date": date.fromisoformat(meta["date"]) if meta["date"] else None,
        "jurisdiction": c["jurisdiction"][:80],
        "url": meta["url"][:500],
        "source": Authority.Source.A2AJ,
        "language": lang,
        "canlii_db": c["canlii_db"],
        "canlii_case_id": c["canlii_case_id"],
        "notes": general_notes,
    }
    text = raw.get(f"unofficial_text_{lang}")
    text = text if isinstance(text, str) else ""
    if import_copy and not text.strip():
        raise a2aj.UpstreamError("A2AJ sent no text for this decision, so no copy could be imported.")

    imported_label = None
    try:
        with transaction.atomic():
            authority = authority_services.create_authority(proceeding=proceeding, user=user, data=fields)
            if case_note:
                authority_services.create_note(proceeding=proceeding, authority=authority, user=user,
                                               body=case_note)
            if import_copy:
                imported_label = _import_copy(authority, meta, text, _str(raw.get("upstream_license")), lang,
                                              user=user, proceeding=proceeding)
    except authority_services.AuthorityError as exc:
        if exc.status == 409 and exc.existing_id:
            found = Authority.objects.get(id=exc.existing_id)
            return _already_saved(found, proceeding=proceeding, user=user, case_note=case_note), False
        raise BadInput(str(exc)) from exc
    return {"authority": authority_services.authority_detail(authority, proceeding), "already_saved": False,
            "imported_label": imported_label}, True


def _import_copy(authority: Authority, meta: dict, text: str, license_text: str, lang: str, *, user,
                 proceeding: Proceeding, replace=None,
                 failed: str = "The copy couldn't be imported, so the decision wasn't saved. Try again, or save it "
                               "without a copy.") -> str:
    """Save the text as the authority's copy; with ``replace``, as a new version of that item."""
    from caseorg_core.documents.intake import ImportMeta, import_file
    from caseorg_core.documents.models import Acquisition

    content = _markdown_copy(meta, text, license_text, lang)
    title = (f"{meta['citation']} - {meta['name']}" if meta["name"] else meta["citation"])[:300]
    try:
        result = import_file(
            user=user,
            stream=BytesIO(content),
            filename=_safe_filename(meta["citation"], meta["name"]),
            proceeding=proceeding,
            request_id=str(uuid.uuid4()),
            meta=ImportMeta(
                title=title,
                method=Acquisition.Method.PUBLIC,
                received_from=A2AJ_COPY,
                received_on=timezone.localdate(),
            ),
            attach_to=replace,
            replace_file=replace is not None,
        )
    except Exception as exc:  # noqa: BLE001 - roll back the authority with it
        raise ImportFailed(failed) from exc
    item = result.acquisition.evidence_item
    authority.evidence_item = item
    authority.save(update_fields=["evidence_item", "updated_at"])
    return item.label
