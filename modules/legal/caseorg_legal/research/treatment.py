"""Treatment check: the later cases citing a saved authority, listed by A2AJ.

- `check` is one user action (or one AI tool call already gated by both switches):
  it asks A2AJ's /fetch for the authority's neutral citation with its citations,
  fetching further pages only while A2AJ says the list is truncated, at most
  MAX_PAGES pages. Every request goes through research.a2aj (logged, rate guarded).
  Only the authority's own neutral citation is sent; nothing from case files.
- A2AJ can't say how a case was treated. It lists citing citations; the user records
  treatment (CitingCaseReview), shared across proceedings because it is about the law.
- Everything else here is offline: court, year, CanLII link and the "possible appeal"
  hint are derived from the citation with authorities.canlii_links; CanLII is never
  contacted.
"""

from __future__ import annotations

import math
import re

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from caseorg_legal.authorities import canlii_links
from caseorg_legal.authorities.models import Authority, AuthorityPinpoint

from . import a2aj
from .models import CitingCaseReview, TreatmentCheck

PAGE_LIMIT = 1000
MAX_PAGES = 3
MAX_CITATION = 200
FILTERS = ("all", "new", "unreviewed", "reviewed", "appeal_hint")
TREATMENTS = [t for t, _ in CitingCaseReview.Treatment.choices]
NEGATIVE = frozenset(CitingCaseReview.NEGATIVE)

_CITE = re.compile(r"^(?P<year>(?:18|19|20)\d{2})\s+(?P<court>[A-Z]{2,8})\s+(?P<num>\d{1,6})$")

# Court ranking: SCC > (FCA, provincial courts of appeal) > (FC, TCC, superior/KB/QB/SC trial courts, ONSCDC)
# > (provincial courts, ONCJ). Courts outside the table have no rank (no hint).
_RANKS = {
    "SCC": 4,
    "FCA": 3, "ONCA": 3, "BCCA": 3, "ABCA": 3, "SKCA": 3, "MBCA": 3, "QCCA": 3, "NSCA": 3, "NBCA": 3,
    "NLCA": 3, "PECA": 3, "YKCA": 3, "NWTCA": 3,
    "FC": 2, "TCC": 2, "ONSC": 2, "ONSCDC": 2, "BCSC": 2, "ABKB": 2, "ABQB": 2, "SKKB": 2, "SKQB": 2,
    "MBKB": 2, "MBQB": 2, "QCCS": 2, "NSSC": 2, "NBKB": 2, "NLSC": 2, "PESC": 2, "NUCJ": 2,
    "ONCJ": 1, "BCPC": 1, "QCCQ": 1,
}


class BadInput(a2aj.ResearchError):
    status = 400
    code = ""


# ------------------------------------------------------------------ offline derivation


def _parse(citation: str) -> tuple[int | None, str]:
    m = _CITE.match(" ".join((citation or "").split()))
    if not m:
        return None, ""
    return int(m.group("year")), m.group("court")


def authority_court_code(authority: Authority) -> str:
    _, code = _parse(authority.neutral_citation)
    if code:
        return code
    known = canlii_links.COURTS_BY_DB.get(authority.canlii_db or "")
    return known[0] if known else ""


def appeal_hint(authority_code: str, citing_code: str) -> bool:
    """True when the citing court could have heard an appeal from the authority's court: check it."""
    a_rank, c_rank = _RANKS.get(authority_code), _RANKS.get(citing_code)
    if a_rank is None or c_rank is None:
        return False
    if citing_code == "SCC" and a_rank == 3:
        return True
    a_court, c_court = canlii_links.COURTS.get(authority_code), canlii_links.COURTS.get(citing_code)
    if a_court is None or c_court is None:
        return False
    return a_court.jurisdiction == c_court.jurisdiction and c_rank > a_rank


def _review_out(r: CitingCaseReview | None) -> dict | None:
    if r is None:
        return None
    return {
        "treatment": r.treatment,
        "note": r.note,
        "reviewed_by": r.reviewed_by.get_username() if r.reviewed_by_id and r.reviewed_by else None,
        "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else None,
    }


def citing_row(citation: str, *, authority_code: str, new: set[str], review: CitingCaseReview | None,
               names: dict[str, str] | None = None) -> dict:
    year, code = _parse(citation)
    court = canlii_links.COURTS.get(code) if code else None
    canlii_url = ""
    if court is not None and year is not None:
        num = _CITE.match(" ".join(citation.split())).group("num")
        case_id = f"{year}{code.lower()}{int(num)}"
        canlii_url = canlii_links.case_url("en", court.folder, court.db, year, case_id)
    return {
        "citation": citation,
        "year": year,
        "court_code": code,
        "court": (names or {}).get(code) or (court.name if court else code),
        "jurisdiction": court.jurisdiction if court else "",
        "canlii_url": canlii_url,
        "is_new": citation in new,
        "higher_or_same_court_appeal_hint": appeal_hint(authority_code, code) if code else False,
        "review": _review_out(review),
    }


def _clean_citations(raw) -> list[str]:
    out = []
    if not isinstance(raw, list):
        return out
    for c in raw:
        if isinstance(c, str):
            c = " ".join(c.split())[:MAX_CITATION]
            if c:
                out.append(c)
    return out


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    return [c for c in items if not (c in seen or seen.add(c))]


# ------------------------------------------------------------------ the check (network)


def check(*, authority: Authority, user, proceeding=None) -> TreatmentCheck:
    """Fetch the citing cases from A2AJ and store them as a new check. Raises a2aj.ResearchError."""
    a2aj.require_enabled()
    citation = " ".join((authority.neutral_citation or "").split())
    if not citation:
        raise BadInput("This authority has no neutral citation, so its citing cases can't be looked up. "
                       "Add a neutral citation such as 2014 SCC 71.")
    citing: list[str] = []
    cited: list[str] = []
    total = None
    truncated = False
    for page in range(MAX_PAGES):
        params = {"citation": citation, "include_citations": "true", "citations_limit": PAGE_LIMIT,
                  "citations_offset": page * PAGE_LIMIT, "end_char": 1}
        data = a2aj.get("fetch", params, user=user, proceeding=proceeding, query=citation)
        results = data.get("results") if isinstance(data, dict) else None
        raw = results[0] if isinstance(results, list) and results and isinstance(results[0], dict) else None
        if raw is None:
            if page == 0:
                raise a2aj.NotFound("A2AJ has no decision with that citation.")
            break
        got = _clean_citations(raw.get("cases_citing_en"))
        citing += got
        cited += _clean_citations(raw.get("cases_cited_en"))
        t = raw.get("cases_citing_en_total")
        if isinstance(t, int) and not isinstance(t, bool):
            total = t
        truncated = raw.get("cases_citing_en_truncated") is True
        if not truncated or not got:
            break
    citing, cited = _dedupe(citing), _dedupe(cited)
    previous = TreatmentCheck.objects.filter(authority=authority).order_by("-checked_at", "-id").first()
    before = set(previous.citing) if previous else None
    new = list(citing) if before is None else [c for c in citing if c not in before]
    actor = TreatmentCheck.Actor.AI if a2aj._ai_run.get() is not None else TreatmentCheck.Actor.USER
    with transaction.atomic():
        tc = TreatmentCheck.objects.create(
            authority=authority, checked_by=user if getattr(user, "pk", None) else None, actor=actor,
            citing_total=max(total if total is not None else 0, len(citing)), citing=citing, cited=cited,
            new_citations=new, incomplete=truncated,
        )
        AuthorityPinpoint.objects.filter(authority=authority).update(treatment_checked_on=timezone.localdate())
    return tc


# ------------------------------------------------------------------ reading (offline)


def latest_check(authority: Authority) -> TreatmentCheck | None:
    return (TreatmentCheck.objects.filter(authority=authority).select_related("checked_by")
            .order_by("-checked_at", "-id").first())


def _reviews(authority: Authority) -> dict[str, CitingCaseReview]:
    return {r.citation: r for r in CitingCaseReview.objects.filter(authority=authority).select_related("reviewed_by")}


def _all_rows(authority: Authority, tc: TreatmentCheck | None, reviews: dict[str, CitingCaseReview]) -> list[dict]:
    if tc is None:
        return []
    from . import services  # court names already cached in memory; never fetches

    names = services.cached_court_names("cases", "en")
    code = authority_court_code(authority)
    new = set(tc.new_citations or [])
    rows = []
    for i, c in enumerate(tc.citing or []):
        row = citing_row(c, authority_code=code, new=new, review=reviews.get(c), names=names)
        row["_i"] = i
        rows.append(row)
    # Newest year first; A2AJ lists oldest first, so later entries are newer within a year.
    rows.sort(key=lambda r: (r["year"] is not None, r["year"] or 0, r["_i"]), reverse=True)
    return rows


def treatment(authority: Authority, *, filter: str = "all", court: str = "", year_from: int | None = None,
              page: int = 1, page_size: int = 100) -> dict:
    tc = latest_check(authority)
    reviews = _reviews(authority)
    rows = _all_rows(authority, tc, reviews)
    counts = {t: 0 for t in TREATMENTS}
    for r in reviews.values():
        counts[r.treatment] = counts.get(r.treatment, 0) + 1
    out = {
        "authority_id": authority.id,
        "checked_at": tc.checked_at.isoformat() if tc else None,
        "checked_by": (tc.checked_by.get_username() if tc and tc.checked_by else None),
        "citing_total": tc.citing_total if tc else 0,
        "incomplete": tc.incomplete if tc else False,
        "new_count": len(tc.new_citations or []) if tc else 0,
        "unreviewed_count": sum(1 for r in rows if r["review"] is None),
        "appeal_hint_count": sum(1 for r in rows if r["higher_or_same_court_appeal_hint"]),
        "counts_by_treatment": counts,
    }
    if filter == "new":
        rows = [r for r in rows if r["is_new"]]
    elif filter == "unreviewed":
        rows = [r for r in rows if r["review"] is None]
    elif filter == "reviewed":
        rows = [r for r in rows if r["review"] is not None]
    elif filter == "appeal_hint":
        rows = [r for r in rows if r["higher_or_same_court_appeal_hint"]]
    if court:
        wanted = {c.strip().upper() for c in court.split(",") if c.strip()}
        rows = [r for r in rows if r["court_code"] in wanted]
    if year_from:
        rows = [r for r in rows if r["year"] is not None and r["year"] >= year_from]
    pages = max(1, math.ceil(len(rows) / page_size))
    start = (page - 1) * page_size
    out["citing"] = [{k: v for k, v in r.items() if k != "_i"} for r in rows[start:start + page_size]]
    out["page"] = page
    out["pages"] = pages
    return out


def _row_for(authority: Authority, citation: str, review: CitingCaseReview | None) -> dict:
    from . import services

    tc = TreatmentCheck.objects.filter(authority=authority).only("new_citations").order_by("-checked_at", "-id").first()
    return citing_row(citation, authority_code=authority_court_code(authority),
                      new=set(tc.new_citations or []) if tc else set(), review=review,
                      names=services.cached_court_names("cases", "en"))


def clean_citation(citation: str) -> str:
    citation = " ".join((citation or "").split())
    if not citation:
        raise BadInput("citation is required.")
    if len(citation) > MAX_CITATION:
        raise BadInput(f"citation must be at most {MAX_CITATION} characters.")
    return citation


def set_review(*, authority: Authority, user, citation: str, treatment: str, note: str = "") -> dict:
    citation = clean_citation(citation)
    if treatment not in TREATMENTS:
        raise BadInput(f"treatment must be one of: {', '.join(TREATMENTS)}.")
    review, _ = CitingCaseReview.objects.update_or_create(
        authority=authority, citation=citation,
        defaults={"treatment": treatment, "note": note or "", "reviewed_by": user if getattr(user, "pk", None)
                  else None},
    )
    return _row_for(authority, citation, review)


def delete_review(*, authority: Authority, citation: str) -> None:
    CitingCaseReview.objects.filter(authority=authority, citation=clean_citation(citation)).delete()


# ------------------------------------------------------------------ summaries for authority payloads


EMPTY_SUMMARY = {"checked_at": None, "new_count": 0, "unreviewed_count": 0, "negative_count": 0}


def summaries(authority_ids=None) -> dict[int, dict]:
    """Treatment summary per authority id, in two queries whatever the number of authorities.

    authority_ids=None loads every authority that has a check or a review.
    Authorities with neither are absent: use EMPTY_SUMMARY.
    """
    checks = TreatmentCheck.objects.all()
    reviews = CitingCaseReview.objects.all()
    if authority_ids is not None:
        ids = list(authority_ids)
        checks, reviews = checks.filter(authority_id__in=ids), reviews.filter(authority_id__in=ids)
    latest_ids = checks.order_by().values("authority_id").annotate(m=Max("id")).values("m")
    latest = {
        a_id: (at, citing, new)
        for a_id, at, citing, new in TreatmentCheck.objects.filter(id__in=latest_ids)
        .values_list("authority_id", "checked_at", "citing", "new_citations")
    }
    reviewed: dict[int, dict[str, str]] = {}
    for a_id, citation, treatment_ in reviews.values_list("authority_id", "citation", "treatment"):
        reviewed.setdefault(a_id, {})[citation] = treatment_
    out: dict[int, dict] = {}
    for a_id in set(latest) | set(reviewed):
        at, citing, new = latest.get(a_id, (None, [], []))
        done = reviewed.get(a_id, {})
        out[a_id] = {
            "checked_at": at.isoformat() if at else None,
            "new_count": len(new or []),
            "unreviewed_count": sum(1 for c in (citing or []) if c not in done),
            "negative_count": sum(1 for t in done.values() if t in NEGATIVE),
        }
    return out


# ------------------------------------------------------------------ AI tool (offline)


def ai_summary(authority: Authority) -> dict:
    """The latest stored check and the reviewed rows, for an AI assistant. No network; review notes left out."""
    full = treatment(authority, filter="all", page_size=MAX_PAGES * PAGE_LIMIT)
    reviewed = [{"citation": r["citation"], "year": r["year"], "court": r["court"],
                 "treatment": r["review"]["treatment"], "appeal_hint": r["higher_or_same_court_appeal_hint"]}
                for r in full["citing"] if r["review"] is not None]
    return {
        "authority_id": authority.id,
        "citation": authority.citation,
        "checked_at": full["checked_at"],
        "citing_total": full["citing_total"],
        "incomplete": full["incomplete"],
        "new_count": full["new_count"],
        "unreviewed_count": full["unreviewed_count"],
        "appeal_hint_count": full["appeal_hint_count"],
        "counts_by_treatment": full["counts_by_treatment"],
        "reviewed": reviewed,
        "note": ("Citing cases come from A2AJ, which does not say how a case was treated; treatments are the "
                 "user's own reviews." if full["checked_at"] else
                 "No treatment check has been run for this authority. The user can run one from the authority."),
    }
