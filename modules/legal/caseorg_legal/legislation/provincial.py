"""Provincial laws (Ontario, British Columbia, Alberta), imported one law at a time when the user clicks.

Network rules (the only network code for provincial laws):
- One user click → one law (or, for the Ontario catalogue, its two sitemaps). No crawling,
  no background fetching, no bulk mirroring.
- Ontario (ontario.ca/laws): at least ONTARIO_SPACING_S between requests (robots.txt Crawl-delay: 1).
- BC Laws: per-law document XML only (robots.txt disallows crawlers). When it fails (5xx,
  timeout, unreachable) and A2AJ research is on, A2AJ's unofficial text is used instead.
- Alberta: never fetched from the King's Printer site (robots.txt disallows all): A2AJ only,
  or a page the user saved and uploads.
- A2AJ requests go through research.a2aj (needs ResearchSettings.a2aj_enabled, budgeted).
- Every outbound request writes a ResearchRequestLog row (provider "ontario", "bclaws" or "a2aj").
Nothing about any case is sent: requests name only a public law.
"""

from __future__ import annotations

import logging
import re
import socket
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from caseorg_legal.research import a2aj
from caseorg_legal.research.models import ResearchRequestLog, ResearchSettings

from . import importer, services
from .models import PROVINCES, Instrument, Jurisdiction, ProvincialCatalogueEntry, SectionUse
from .parser import ParsedInstrument, ParseError
from .provincial_parsers import (
    MAX_BC_BYTES, MAX_ONTARIO_BYTES, MAX_SITEMAP_BYTES, MAX_UPLOAD_BYTES, clean, parse_bclaws, parse_ontario,
    parse_ontario_sitemap, parse_upload, split_plain_text,
)
from .saved_page_review import review_page

log = logging.getLogger(__name__)

USER_AGENT = "CaseOrganizer/1.0"
TIMEOUT_S = 30
ONTARIO_SPACING_S = 1.0
ONTARIO_DOC_URL = "https://www.ontario.ca/laws/api/v2/legislation/en/doc-search/{folder}/{ref}"
ONTARIO_SITEMAP_URL = "https://www.ontario.ca/laws/sitemap/sitemap-law-extended-{folder}-current-en.xml"
ONTARIO_PAGE_URL = "https://www.ontario.ca/laws/{folder}/{ref}"
BCLAWS_DOC_URL = "https://www.bclaws.gov.bc.ca/civix/document/id/complete/statreg/{ref}/xml"
BCLAWS_PAGE_URL = "https://www.bclaws.gov.bc.ca/civix/document/id/complete/statreg/{ref}"
ALBERTA_SITE = "https://kings-printer.alberta.ca/"
PAGE_SIZE = 20
A2AJ_SEARCH_SIZE = 50
MAX_A2AJ_TEXT = 6_000_000

_ON_REF = re.compile(r"^[A-Za-z0-9]{1,20}$")
_BC_REF = re.compile(r"^[A-Za-z0-9_]{1,40}$")
_BC_URL_REF = re.compile(r"/statreg/([A-Za-z0-9_]{1,40})(?:/xml)?/?$")

_urlopen = urllib.request.urlopen  # replaced in tests
_sleep = time.sleep  # replaced in tests
_ontario_lock = threading.Lock()
_ontario_last = 0.0

BC_LICENCE = (
    "These materials contain information that has been derived from information originally made available by "
    "the Province of British Columbia at: http://www.bclaws.gov.bc.ca/ and this information is being used in "
    "accordance with the King's Printer Licence – British Columbia available at: "
    "http://www.bclaws.gov.bc.ca/standards/Licence.html. They have not, however, been produced in affiliation "
    "with, or with the endorsement of, the Province of British Columbia and THESE MATERIALS ARE NOT AN OFFICIAL "
    "VERSION."
)


def licence_note(jurisdiction: str, *, year: int, official_url: str = "", via: str = "",
                 upstream_license: str = "") -> str:
    if jurisdiction == Jurisdiction.ONTARIO:
        note = (f"© King's Printer for Ontario, {year}. Reproduced from e-Laws (www.ontario.ca/laws) under the "
                "King's Printer's permission to reproduce Ontario statutes and regulations without charge. "
                "This is not an official version.")
    elif jurisdiction == Jurisdiction.BRITISH_COLUMBIA:
        note = BC_LICENCE
    else:
        note = (f"© Alberta King's Printer, {year}. Alberta's statutes and regulations may be reproduced without "
                "permission or charge, provided due diligence is exercised and copyright is acknowledged. "
                "This is not an official version.")
    if official_url:
        note += f" Official version: {official_url}"
    if via == "a2aj":
        note += (" Text obtained from A2AJ (api.a2aj.ca) as unofficial plain text and split into sections by the "
                 "app.")
        if upstream_license:
            note += f" A2AJ upstream licence: {clean(upstream_license)[:1500]}"
    elif via == "user_file":
        note += " Text read from a copy of the page saved and uploaded by the user."
    return note


class ProvincialError(services.LegislationError):
    def __init__(self, message: str, status: int = 400, *, code: str = "", extra: dict | None = None):
        super().__init__(message, status)
        self.code = code
        self.extra = extra or {}

    def payload(self) -> dict:
        body = {"detail": str(self), **self.extra}
        if self.code:
            body["code"] = self.code
        return body


class Unavailable(ProvincialError):
    """The province's site failed (5xx, timeout, unreachable): the BC → A2AJ fallback applies."""

    def __init__(self, message: str):
        super().__init__(message, 502, code="upstream_error")


def _from_research(exc: a2aj.ResearchError) -> ProvincialError:
    return ProvincialError(exc.detail, exc.status, code=exc.code)


# ------------------------------------------------------------------ HTTP (Ontario, BC Laws), logged


PROVIDER_NAMES = {"ontario": "Ontario e-Laws", "bclaws": "BC Laws"}


def _space_ontario() -> None:
    global _ontario_last
    with _ontario_lock:
        wait = ONTARIO_SPACING_S - (time.monotonic() - _ontario_last)
        if wait > 0:
            _sleep(wait)
        _ontario_last = time.monotonic()


def http_get(provider: str, url: str, *, action: str, query: str, params: dict, user, max_bytes: int,
             accept: str) -> bytes:
    """One GET to Ontario or BC Laws. Logged (success or not). Unavailable on 5xx/timeouts/unreachable."""
    name = PROVIDER_NAMES[provider]
    if provider == "ontario":
        _space_ontario()
    row = ResearchRequestLog(
        user=user if getattr(user, "pk", None) else None, provider=provider, action=action, query=query[:500],
        params={**params, "url": url}, actor=ResearchRequestLog.Actor.USER,
    )
    log.info("legislation: GET %s", url)
    req = urllib.request.Request(url, method="GET", headers={"User-Agent": USER_AGENT, "Accept": accept})
    try:
        try:
            with _urlopen(req, timeout=TIMEOUT_S) as resp:
                row.status_code = getattr(resp, "status", None) or resp.getcode()
                body = resp.read(max_bytes + 1)
        except urllib.error.HTTPError as exc:
            row.status_code = exc.code
            if exc.code == 404:
                raise ProvincialError(f"{name} has no law with that id.", 404, code="not_found") from exc
            if exc.code == 429:
                raise ProvincialError(f"{name} is limiting requests right now. Try again later.", 429,
                                      code="rate_limited") from exc
            if exc.code >= 500:
                raise Unavailable(f"{name} is not answering right now ({exc.code}).") from exc
            raise ProvincialError(f"{name} refused the request ({exc.code}).", 502, code="upstream_error") from exc
        except (TimeoutError, socket.timeout) as exc:
            raise Unavailable(f"{name} did not answer in time.") from exc
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise Unavailable(f"Could not reach {name}. Check the internet connection.") from exc
        if not (200 <= (row.status_code or 200) < 300):
            raise Unavailable(f"{name} answered with an error ({row.status_code}).")
        if len(body) > max_bytes:
            raise ProvincialError(f"{name} sent more data than the app accepts.", 502, code="upstream_error")
        row.ok = True
        row.result_count = 1
        return body
    finally:
        row.save()


# ------------------------------------------------------------------ helpers


def _folder(kind: str) -> str:
    return "statute" if kind == Instrument.Kind.ACT else "regulation"


def _summary(inst: Instrument, message: str = "", **extra) -> dict:
    out = services.instrument_row(inst)
    if message:
        out["message"] = message
    out.update(extra)
    return out


def _existing(jurisdiction: str, *, code: str = "", citation: str = "") -> Instrument | None:
    qs = Instrument.objects.filter(jurisdiction=jurisdiction)
    if code:
        hit = qs.filter(code=code).first()
        if hit:
            return hit
    if citation:
        return (qs.filter(source_ref__iexact=citation).first() or qs.filter(code__iexact=citation).first()
                or qs.filter(citation__iexact=citation).first())
    return None


def _conflict(inst: Instrument) -> ProvincialError:
    return ProvincialError("That law is already imported; use Refresh to fetch it again.", 409,
                           code="already_imported", extra={"imported_instrument_id": inst.id})


def _save(parsed: ParsedInstrument, jurisdiction: str, **fields) -> tuple[dict, Instrument]:
    defaults = {
        "short_title": parsed.short_title[:500], "long_title": parsed.long_title, "citation": parsed.citation[:200],
        "in_force_start": parsed.in_force_start, "last_amended": parsed.last_amended, "repealed": parsed.repealed,
        "source_sha": "", "fetched_at": timezone.now(),
    }
    defaults.update(fields)
    return importer.upsert_instrument(parsed, jurisdiction=jurisdiction, defaults=defaults)


def changed_pinned(inst: Instrument) -> int:
    """How many pinned sections changed since they were pinned (a section pinned twice counts once)."""
    return len({u.section_id for u in SectionUse.objects.filter(section__instrument=inst).select_related("section")
                if u.changed_since_pinned})


def _year(d) -> int:
    return d.year if d else timezone.localdate().year


# ------------------------------------------------------------------ Ontario


def _ontario_kind(ref: str) -> str:
    entry = ProvincialCatalogueEntry.objects.filter(jurisdiction=Jurisdiction.ONTARIO, ref=ref).first()
    if entry:
        return entry.kind
    return Instrument.Kind.REGULATION if ref.isdigit() else Instrument.Kind.ACT


def _fetch_ontario(ref: str, kind: str, *, user) -> tuple[dict, Instrument]:
    folder = _folder(kind)
    url = ONTARIO_DOC_URL.format(folder=folder, ref=ref)
    data = http_get("ontario", url, action="fetch", query=ref, params={"kind": kind}, user=user,
                    max_bytes=MAX_ONTARIO_BYTES, accept="application/json")
    try:
        law = parse_ontario(data, kind=kind, ref=ref)
    except ParseError as exc:
        raise ProvincialError(f"The Ontario text could not be read: {exc}", 502, code="parse_error") from exc
    official = ONTARIO_PAGE_URL.format(folder=folder, ref=ref)
    return _save(
        law.parsed, Jurisdiction.ONTARIO, official_url=official, source=Instrument.Source.ONTARIO_API,
        source_ref=ref, currency_date=law.currency_date, structured=True,
        licence_note=licence_note(Jurisdiction.ONTARIO, year=_year(law.currency_date), official_url=official),
    )


# ------------------------------------------------------------------ BC Laws


def _fetch_bclaws(ref: str, *, user, code: str | None = None) -> tuple[dict, Instrument]:
    url = BCLAWS_DOC_URL.format(ref=ref)
    data = http_get("bclaws", url, action="fetch", query=ref, params={}, user=user, max_bytes=MAX_BC_BYTES,
                    accept="application/xml")
    try:
        parsed = parse_bclaws(data, code=code or ref)
    except ParseError as exc:
        raise ProvincialError(f"The BC Laws text could not be read: {exc}", 502, code="parse_error") from exc
    official = BCLAWS_PAGE_URL.format(ref=ref)
    return _save(
        parsed, Jurisdiction.BRITISH_COLUMBIA, official_url=official, source=Instrument.Source.BCLAWS_XML,
        source_ref=ref, currency_date=None, structured=True,
        licence_note=licence_note(Jurisdiction.BRITISH_COLUMBIA, year=_year(None), official_url=official),
    )


# ------------------------------------------------------------------ A2AJ


def _a2aj_dataset(jurisdiction: str, kind: str) -> str:
    prefix = "REGULATIONS" if kind == Instrument.Kind.REGULATION else "LEGISLATION"
    return f"{prefix}-{jurisdiction.upper()}"


def _a2aj_law(citation: str, *, user) -> dict:
    try:
        data = a2aj.get("fetch", {"citation": citation, "doc_type": "laws"}, user=user, query=citation)
    except a2aj.ResearchError as exc:
        raise _from_research(exc) from exc
    results = data.get("results")
    raw = results[0] if isinstance(results, list) and results and isinstance(results[0], dict) else None
    if raw is None:
        raise ProvincialError("A2AJ has no law with that citation.", 404, code="not_found")
    text = raw.get("unofficial_text_en")
    if not isinstance(text, str) or not text.strip():
        raise ProvincialError("A2AJ has no English text for that law.", 502, code="upstream_error")
    if len(text) > MAX_A2AJ_TEXT:
        raise ProvincialError("A2AJ sent more text than the app accepts.", 502, code="upstream_error")
    return raw


def _a2aj_official_url(jurisdiction: str, raw: dict) -> tuple[str, str]:
    """(official page URL, BC document id or "")."""
    src = raw.get("source_url_en") if isinstance(raw.get("source_url_en"), str) else ""
    if jurisdiction == Jurisdiction.BRITISH_COLUMBIA:
        m = _BC_URL_REF.search(urlparse(src).path) if src else None
        if m:
            return BCLAWS_PAGE_URL.format(ref=m.group(1)), m.group(1)
        return "https://www.bclaws.gov.bc.ca/", ""
    if jurisdiction == Jurisdiction.ALBERTA:
        ok = src.startswith(("https://kings-printer.alberta.ca/", "http://kings-printer.alberta.ca/"))
        return (src[:300] if ok else ALBERTA_SITE), ""
    if src.startswith("https://www.ontario.ca/laws/"):
        return src[:300], ""
    return "https://www.ontario.ca/laws", ""


def _import_a2aj(jurisdiction: str, citation: str, *, user, code: str | None = None,
                 allow_existing: Instrument | None = None) -> tuple[dict, Instrument]:
    raw = _a2aj_law(citation, user=user)
    dataset = str(raw.get("dataset") or "")
    if dataset and not dataset.endswith(f"-{jurisdiction.upper()}"):
        raise ProvincialError(f"A2AJ's law with that citation is not from {Jurisdiction(jurisdiction).label}.", 400,
                              code="wrong_jurisdiction")
    kind = Instrument.Kind.REGULATION if dataset.startswith("REGULATIONS") else Instrument.Kind.ACT
    name = clean(raw.get("name_en") if isinstance(raw.get("name_en"), str) else "")
    cite = clean(raw.get("citation_en") if isinstance(raw.get("citation_en"), str) else "") or citation
    official, bc_ref = _a2aj_official_url(jurisdiction, raw)
    code = code or bc_ref or cite[:80]
    if allow_existing is None:
        clash = _existing(jurisdiction, code=code)
        if clash is not None:
            raise _conflict(clash)
    try:
        parsed = split_plain_text(raw["unofficial_text_en"], kind=kind, code=code, skip_lines=(name, cite))
    except ParseError as exc:
        raise ProvincialError(f"The A2AJ text could not be read: {exc}", 502, code="parse_error") from exc
    if allow_existing is not None:
        parsed.kind = allow_existing.kind
    parsed.short_title = (name or cite)[:500]
    parsed.long_title = name
    parsed.citation = cite[:200]
    upstream = raw.get("upstream_license") if isinstance(raw.get("upstream_license"), str) else ""
    return _save(
        parsed, jurisdiction, official_url=official, source=Instrument.Source.A2AJ, source_ref=citation[:200],
        currency_date=None, structured=False,
        licence_note=licence_note(jurisdiction, year=_year(None), official_url=official, via="a2aj",
                                  upstream_license=upstream),
    )


# ------------------------------------------------------------------ import / refresh / upload


def _jurisdiction(raw) -> str:
    j = str(raw or "").strip().lower()
    if j not in PROVINCES:
        raise ProvincialError("Choose a province: on, bc or ab.", 400, code="bad_input")
    return j


def import_law(*, jurisdiction, ref: str = "", citation: str = "", prefer: str = "official", kind: str = "",
               user) -> dict:
    """Import one provincial law. Returns the instrument summary (+ message). ProvincialError on failure."""
    j = _jurisdiction(jurisdiction)
    ref = (ref or "").strip()
    citation = clean(citation)[:200]
    prefer = prefer if prefer in ("official", "a2aj") else "official"
    if not ref and not citation:
        raise ProvincialError("Give the law's id (ref) or its citation.", 400, code="bad_input")
    clash = _existing(j, code=ref, citation=citation)
    if clash is not None:
        raise _conflict(clash)
    message = ""
    if j == Jurisdiction.ALBERTA or (prefer == "a2aj" and citation):
        stats, inst = _import_a2aj(j, citation or ref, user=user)
    elif j == Jurisdiction.ONTARIO:
        if not ref:
            entry = ProvincialCatalogueEntry.objects.filter(jurisdiction=j, citation__iexact=citation).first()
            if entry is None:
                raise ProvincialError("Choose the law from the Ontario catalogue (its id is needed).", 400,
                                      code="bad_input")
            ref = entry.ref
        if not _ON_REF.match(ref):
            raise ProvincialError("That is not an Ontario law id (e.g. 02l24 or 900194).", 400, code="bad_input")
        k = kind if kind in Instrument.Kind.values else _ontario_kind(ref)
        stats, inst = _fetch_ontario(ref, k, user=user)
    else:  # British Columbia
        if not ref:
            stats, inst = _import_a2aj(j, citation, user=user)
        else:
            if not _BC_REF.match(ref):
                raise ProvincialError("That is not a BC Laws document id (e.g. 12013_01).", 400, code="bad_input")
            try:
                stats, inst = _fetch_bclaws(ref, user=user)
            except Unavailable as exc:
                if not ResearchSettings.load().a2aj_enabled:
                    raise ProvincialError(
                        f"{exc} Try again later, or turn on A2AJ research in Settings to import A2AJ's unofficial "
                        "text of BC laws instead.", 502, code="upstream_error") from exc
                if not citation:
                    raise ProvincialError(f"{exc} To use A2AJ's unofficial text instead, import the law by its "
                                          "citation.", 502, code="upstream_error") from exc
                stats, inst = _import_a2aj(j, citation, user=user, code=ref)
                message = (f"{exc} A2AJ's unofficial text was imported instead; it is split into sections by the "
                           "app, so check it against the official version.")
    return _summary(inst, message, stats=stats)


def refresh_instrument(inst: Instrument, *, user) -> dict:
    """Fetch the law again from the same source and update it in place (pins and notes stay)."""
    src = inst.source
    if src == Instrument.Source.JUSTICE_XML:
        raise ProvincialError("Federal laws are updated together: use Update on the Legislation page.", 400,
                              code="bad_input")
    if src == Instrument.Source.USER_FILE:
        raise ProvincialError("This law was read from an uploaded page: upload the saved page again to update it.",
                              400, code="bad_input")
    if src == Instrument.Source.ONTARIO_API:
        stats, inst = _fetch_ontario(inst.source_ref or inst.code, inst.kind, user=user)
    elif src == Instrument.Source.BCLAWS_XML:
        stats, inst = _fetch_bclaws(inst.source_ref or inst.code, user=user, code=inst.code)
    else:
        stats, inst = _import_a2aj(inst.jurisdiction, inst.source_ref or inst.citation, user=user, code=inst.code,
                                   allow_existing=inst)
    changed = changed_pinned(inst)
    msg = (f"{changed} pinned section{'s' if changed != 1 else ''} changed since pinned." if changed else "")
    return _summary(inst, msg, stats=stats, changed_pinned=changed)


def upload_law(*, jurisdiction, kind: str, title: str, citation: str, official_url: str, filename: str,
               data: bytes, user, preview: bool = False, preview_key: str | None = None) -> tuple[dict, bool]:
    """Preview or save a page. A preview never mutates the library."""
    j = _jurisdiction(jurisdiction)
    if kind not in Instrument.Kind.values:
        raise ProvincialError("kind must be act or regulation.", 400, code="bad_input")
    title = clean(title)[:500]
    citation = clean(citation)[:200]
    if not title:
        raise ProvincialError("Give the law's title.", 400, code="bad_input")
    official_url = (official_url or "").strip()[:300]
    if official_url and not re.match(r"^https?://[^\s]+$", official_url):
        raise ProvincialError("The official link must start with http:// or https://.", 400, code="bad_input")
    code = (citation or title)[:80]
    try:
        up = parse_upload(data, filename, kind=kind, code=code, skip_lines=(title, citation))
    except ParseError as exc:
        raise ProvincialError(str(exc), 400, code="bad_file") from exc
    if up.detected == "bclaws_xml" and j != Jurisdiction.BRITISH_COLUMBIA:
        raise ProvincialError("This is a BC Laws XML file. Select British Columbia.", 400, code="wrong_jurisdiction")
    parsed = up.parsed
    parsed.kind = kind
    parsed.short_title = title
    parsed.long_title = parsed.long_title or title
    parsed.citation = citation
    if not any(section.text.strip() for section in parsed.sections):
        raise ProvincialError("No visible section text was found.", 400, code="bad_file")

    lookup = {"jurisdiction": j, "kind": kind, "code": code}
    with transaction.atomic():
        if preview:
            clash = Instrument.objects.filter(**lookup).first()
        else:
            # Reserve the unique key even on first import. A simultaneous save
            # must see the other upload, not overwrite it after both saw no row.
            row, created = Instrument.objects.select_for_update().get_or_create(
                **lookup, defaults={"source": Instrument.Source.USER_FILE},
            )
            clash = None if created else row
        if clash is not None:
            if clash.source != Instrument.Source.USER_FILE:
                raise _conflict(clash)
            if (clash.citation or clash.title) != (citation or title):
                raise ProvincialError("Another law has the same first 80 characters. Use a distinct citation.",
                                      409, code="citation_conflict")
        review = review_page(up, existing=clash, jurisdiction=j, official_url=official_url,
                             filename=filename, data=data, lock=not preview)
        if preview:
            return review, False
        if preview_key is not None and preview_key != review["preview_key"]:
            raise ProvincialError("The page or library changed. Preview the sections again before saving.",
                                  409, code="stale_preview")
        # Older clients may send a new page or a simple in-place correction.
        # Never let them silently remove sections or change a pin or note.
        if not preview_key and clash and (review["missing_labels"] or review["protected_updates"]
                                          or clash.title != title or clash.structured != up.structured):
            raise ProvincialError("Preview these changes before updating the saved law.",
                                  409, code="preview_required")
        stats, inst = _save(
            parsed, j, official_url=official_url, source=Instrument.Source.USER_FILE, source_ref=filename[:200],
            currency_date=None, structured=up.structured,
            licence_note=licence_note(j, year=_year(None), official_url=official_url, via="user_file"),
        )
    msg = "" if up.structured else ("The page's layout was not recognised, so its text was split into sections by "
                                    "the app; check it against the official version.")
    return _summary(inst, msg, stats=stats, detected=up.detected), clash is None


# ------------------------------------------------------------------ catalogue


def _imported_ids(jurisdiction: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for iid, code, ref, cite in Instrument.objects.filter(jurisdiction=jurisdiction).values_list(
        "id", "code", "source_ref", "citation"
    ):
        for key in (code, ref, cite):
            if key:
                out.setdefault(key.lower(), iid)
    return out


def catalogue(*, jurisdiction, q: str = "", kind: str = "", page=1, user) -> dict:
    j = _jurisdiction(jurisdiction)
    q = clean(q)[:services.MAX_QUERY_CHARS]
    kind = kind if kind in Instrument.Kind.values else ""
    imported = _imported_ids(j)
    if j == Jurisdiction.ONTARIO:
        qs = ProvincialCatalogueEntry.objects.filter(jurisdiction=j)
        if kind:
            qs = qs.filter(kind=kind)
        for token in q.split():
            qs = qs.filter(Q(title__icontains=token) | Q(citation__icontains=token) | Q(ref__iexact=token))
        total = qs.count()
        page, pages = services._page(page, total)
        rows = qs.order_by("title", "ref")[(page - 1) * PAGE_SIZE: page * PAGE_SIZE]
        last = ProvincialCatalogueEntry.objects.filter(jurisdiction=j).order_by("-refreshed_at").first()
        return {
            "results": [{
                "jurisdiction": j, "kind": e.kind, "title": e.title, "citation": e.citation, "ref": e.ref,
                "official_url": e.official_url,
                "currency_date": e.currency_date.isoformat() if e.currency_date else None,
                "imported_instrument_id": imported.get(e.ref.lower()),
            } for e in rows],
            "page": page, "pages": pages, "total": total, "source": "ontario_sitemap", "online": False,
            "refreshed_at": last.refreshed_at.isoformat() if last else None,
        }
    # BC and Alberta: a live A2AJ name search.
    try:
        a2aj.require_enabled()
    except a2aj.ResearchError as exc:
        raise _from_research(exc) from exc
    kind = kind or Instrument.Kind.ACT
    base = {"page": 1, "pages": 1, "total": 0, "source": "a2aj", "online": True, "refreshed_at": None,
            "kind": kind}
    if not q:
        return {"results": [], **base, "message": "Type part of the law's name to search A2AJ."}
    params = {"query": q, "search_type": "name", "doc_type": "laws", "dataset": _a2aj_dataset(j, kind),
              "size": A2AJ_SEARCH_SIZE}
    try:
        data = a2aj.get("search", params, user=user, query=q)
    except a2aj.ResearchError as exc:
        raise _from_research(exc) from exc
    rows = []
    for raw in data.get("results") or []:
        if not isinstance(raw, dict):
            continue
        cite = clean(raw.get("citation_en") if isinstance(raw.get("citation_en"), str) else "")
        if not cite:
            continue
        official, bc_ref = _a2aj_official_url(j, raw)
        ref = bc_ref or cite
        rows.append({
            "jurisdiction": j, "kind": kind,
            "title": clean(raw.get("name_en") if isinstance(raw.get("name_en"), str) else "") or cite,
            "citation": cite, "ref": ref, "official_url": official, "currency_date": None,
            "imported_instrument_id": imported.get(ref.lower()) or imported.get(cite.lower()),
        })
    return {**base, "results": rows, "total": len(rows)}


def refresh_catalogue(*, jurisdiction, user) -> dict:
    """Download Ontario's two sitemaps (statutes, regulations) and store them for offline browsing."""
    j = _jurisdiction(jurisdiction)
    if j != Jurisdiction.ONTARIO:
        raise ProvincialError("Only Ontario's catalogue is downloaded; BC and Alberta laws are searched on A2AJ.",
                              400, code="bad_input")
    entries: list[dict] = []
    for kind in (Instrument.Kind.ACT, Instrument.Kind.REGULATION):
        url = ONTARIO_SITEMAP_URL.format(folder=_folder(kind))
        data = http_get("ontario", url, action="search", query=f"catalogue: {_folder(kind)}s",
                        params={"catalogue": kind}, user=user, max_bytes=MAX_SITEMAP_BYTES, accept="application/xml")
        try:
            entries.extend(parse_ontario_sitemap(data, kind=kind))
        except ParseError as exc:
            raise ProvincialError(f"The Ontario catalogue could not be read: {exc}", 502, code="parse_error") from exc
    if not entries:
        raise ProvincialError("The Ontario catalogue was empty; nothing was changed.", 502, code="upstream_error")
    now = timezone.now()
    with transaction.atomic():
        existing = {(e.kind, e.ref): e for e in ProvincialCatalogueEntry.objects.filter(jurisdiction=j)}
        new, changed, seen = [], [], set()
        fields = ("title", "citation", "official_url", "currency_date", "last_modified")
        for row in entries:
            key = (row["kind"], row["ref"])
            seen.add(key)
            hit = existing.get(key)
            if hit is None:
                new.append(ProvincialCatalogueEntry(jurisdiction=j, refreshed_at=now, **row))
                continue
            for f in fields:
                setattr(hit, f, row[f])
            hit.refreshed_at = now
            changed.append(hit)
        gone = [e.id for key, e in existing.items() if key not in seen]
        if gone:
            ProvincialCatalogueEntry.objects.filter(id__in=gone).delete()
        if changed:
            ProvincialCatalogueEntry.objects.bulk_update(changed, [*fields, "refreshed_at"], batch_size=500)
        if new:
            ProvincialCatalogueEntry.objects.bulk_create(new, batch_size=500)
    acts = sum(1 for e in entries if e["kind"] == Instrument.Kind.ACT)
    return {"refreshed_at": now.isoformat(), "count": len(entries), "acts": acts,
            "regulations": len(entries) - acts}

