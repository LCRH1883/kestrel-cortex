"""CanLII references, read offline from text the user pastes.

Nothing here contacts CanLII or any other site: CanLII's terms forbid automated
downloading, so the server only parses what the user pasted and builds links
that the user's own browser opens. Keep it free of network imports (a test
checks).

The court table and the URL patterns below are NOT verified against the live
site; they follow CanLII's usual layout
(https://www.canlii.org/{lang}/{jurisdiction}/{db}/doc/{year}/{case id}/{case id}.html).
The UI keeps its copy of the same formats in web/src/features/authorities/canlii.ts.
"""

from __future__ import annotations

import re
from typing import NamedTuple
from urllib.parse import quote, urlsplit

MAX_TEXT = 2000
MAX_URL = 500
CANLII_HOSTS = frozenset({"canlii.org", "www.canlii.org"})
SHORT_LINK_HOSTS = frozenset({"canlii.ca", "www.canlii.ca"})


class Court(NamedTuple):
    db: str  # CanLII database code
    name: str  # full court name
    jurisdiction: str  # display name
    folder: str  # CanLII jurisdiction folder in the URL


# Neutral-citation court code -> CanLII database. Unverified against the live site.
# Note the Federal Court exception: citation "FC", CanLII database "fct".
COURTS: dict[str, Court] = {
    "SCC": Court("scc", "Supreme Court of Canada", "Canada", "ca"),
    "FCA": Court("fca", "Federal Court of Appeal", "Canada", "ca"),
    "FC": Court("fct", "Federal Court", "Canada", "ca"),
    "TCC": Court("tcc", "Tax Court of Canada", "Canada", "ca"),
    "ONCA": Court("onca", "Court of Appeal for Ontario", "Ontario", "on"),
    "ONSC": Court("onsc", "Ontario Superior Court of Justice", "Ontario", "on"),
    "ONSCDC": Court("onscdc", "Ontario Superior Court of Justice (Divisional Court)", "Ontario", "on"),
    "ONCJ": Court("oncj", "Ontario Court of Justice", "Ontario", "on"),
    "BCCA": Court("bcca", "Court of Appeal for British Columbia", "British Columbia", "bc"),
    "BCSC": Court("bcsc", "Supreme Court of British Columbia", "British Columbia", "bc"),
    "BCPC": Court("bcpc", "Provincial Court of British Columbia", "British Columbia", "bc"),
    "ABCA": Court("abca", "Court of Appeal of Alberta", "Alberta", "ab"),
    "ABKB": Court("abkb", "Court of King's Bench of Alberta", "Alberta", "ab"),
    "ABQB": Court("abqb", "Court of Queen's Bench of Alberta", "Alberta", "ab"),
    "SKCA": Court("skca", "Court of Appeal for Saskatchewan", "Saskatchewan", "sk"),
    "SKKB": Court("skkb", "Court of King's Bench for Saskatchewan", "Saskatchewan", "sk"),
    "SKQB": Court("skqb", "Court of Queen's Bench for Saskatchewan", "Saskatchewan", "sk"),
    "MBCA": Court("mbca", "Court of Appeal of Manitoba", "Manitoba", "mb"),
    "MBKB": Court("mbkb", "Court of King's Bench of Manitoba", "Manitoba", "mb"),
    "MBQB": Court("mbqb", "Court of Queen's Bench of Manitoba", "Manitoba", "mb"),
    "QCCA": Court("qcca", "Court of Appeal of Quebec", "Quebec", "qc"),
    "QCCS": Court("qccs", "Superior Court of Quebec", "Quebec", "qc"),
    "QCCQ": Court("qccq", "Court of Quebec", "Quebec", "qc"),
    "NSCA": Court("nsca", "Nova Scotia Court of Appeal", "Nova Scotia", "ns"),
    "NSSC": Court("nssc", "Supreme Court of Nova Scotia", "Nova Scotia", "ns"),
    "NBCA": Court("nbca", "Court of Appeal of New Brunswick", "New Brunswick", "nb"),
    "NBKB": Court("nbkb", "Court of King's Bench of New Brunswick", "New Brunswick", "nb"),
    "NLCA": Court("nlca", "Court of Appeal of Newfoundland and Labrador", "Newfoundland and Labrador", "nl"),
    "NLSC": Court("nlsc", "Supreme Court of Newfoundland and Labrador", "Newfoundland and Labrador", "nl"),
    "PECA": Court("peca", "Court of Appeal of Prince Edward Island", "Prince Edward Island", "pe"),
    "PESC": Court("pesc", "Supreme Court of Prince Edward Island", "Prince Edward Island", "pe"),
    "YKCA": Court("ykca", "Court of Appeal of Yukon", "Yukon", "yk"),
    "NWTCA": Court("nwtca", "Court of Appeal for the Northwest Territories", "Northwest Territories", "nt"),
    "NUCJ": Court("nucj", "Nunavut Court of Justice", "Nunavut", "nu"),
}
COURTS_BY_DB: dict[str, tuple[str, Court]] = {c.db: (code, c) for code, c in COURTS.items()}

_YEAR = r"(?:18|19|20)\d{2}"
_NEUTRAL = re.compile(rf"\b(?P<year>{_YEAR})\s+(?P<court>[A-Za-z]{{2,8}})\s+(?P<num>\d{{1,6}})\b")
_CANLII_CITE = re.compile(
    rf"\b(?P<year>{_YEAR})\s+canlii\s+(?P<num>\d{{1,7}})\b(?:\s*\((?P<court>[A-Za-z][A-Za-z .]{{0,20}})\))?",
    re.IGNORECASE,
)
_CANLII_TOKEN = re.compile(r"\S*canlii\.(?:org|ca)\S*", re.IGNORECASE)
_SCHEME = re.compile(r"^[a-z][a-z0-9+.\-]*:", re.IGNORECASE)
_CASE_PATH = re.compile(
    r"^/(?P<lang>en|fr)/(?P<folder>[a-z]{2,3})/(?P<db>[a-z0-9]{2,40})/doc/(?P<year>\d{4})/"
    r"(?P<case_id>[a-z0-9\-]{3,60})(?:/(?:(?P=case_id)\.(?:html|pdf))?)?$"
)
_CASE_ID = re.compile(r"^(?P<year>\d{4})(?P<letters>[a-z]+)(?P<num>\d+)$")
_SAFE_URL = re.compile(r"^[A-Za-z0-9\-._~/%?=&#+:]*$")


# ------------------------------------------------------------------ link builders


def case_url(lang: str, folder: str, db: str, year: int | str, case_id: str) -> str:
    lang = lang if lang in ("en", "fr") else "en"
    return f"https://www.canlii.org/{lang}/{folder}/{db}/doc/{year}/{case_id}/{case_id}.html"


def search_url(query: str, lang: str = "en") -> str:
    query = (query or "").strip()
    if not query:
        return ""
    lang = lang if lang in ("en", "fr") else "en"
    return f"https://www.canlii.org/{lang}/#search/text={quote(query[:300], safe='')}"


def is_canlii_url(url: str) -> bool:
    """True for an https/http address on canlii.org (no credentials, no port, safe characters)."""
    return _clean_canlii_url(url) is not None


def _clean_canlii_url(url: str) -> str | None:
    url = (url or "").strip()
    if not url or len(url) > 4 * MAX_URL:
        return None
    if url.lower().startswith(("www.canlii.org", "canlii.org")):
        url = "https://" + url
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https"):
        return None
    if "@" in parts.netloc or ":" in parts.netloc:
        return None
    host = (parts.hostname or "").lower()
    if host not in CANLII_HOSTS:
        return None
    path = parts.path or "/"
    if not _SAFE_URL.match(path):
        return None
    out = f"https://{host}{path}"
    tail = (f"?{parts.query}" if parts.query else "") + (f"#{parts.fragment}" if parts.fragment else "")
    if tail and _SAFE_URL.match(tail) and len(out) + len(tail) <= MAX_URL:
        out += tail
    return out if len(out) <= MAX_URL else None


def derived_case_url(db: str, case_id: str, year: int | None = None, lang: str = "en") -> str:
    """A case address built from stored CanLII ids, when the database's folder is known; else ""."""
    if not db or not case_id or db not in COURTS_BY_DB:
        return ""
    if year is None:
        m = re.match(r"^(\d{4})", case_id)
        year = int(m.group(1)) if m else None
    if year is None:
        return ""
    return case_url(lang, COURTS_BY_DB[db][1].folder, db, year, case_id)


# ------------------------------------------------------------------ parsing


def _empty_fields() -> dict:
    return {
        "style_of_cause": "", "neutral_citation": "", "court": "", "jurisdiction": "", "year": None,
        "url": "", "canlii_db": "", "canlii_case_id": "", "language": "", "source": "manual",
    }


def _result(kind: str, message: str, fields: dict | None = None, url_derived: bool = False,
            search: str = "") -> dict:
    return {"kind": kind, "message": message, "fields": fields or _empty_fields(),
            "url_derived": url_derived, "search_url": search}


def _style_before(text: str, start: int) -> str:
    style = text[:start].strip().rstrip(",;:").strip()
    return style.strip("“”‘’«»\"").strip()[:300]


def parse_reference(text: str) -> dict:
    """Read a pasted CanLII URL, neutral citation or CanLII citation. Never raises on junk."""
    text = (text or "").strip()[:MAX_TEXT]
    text = " ".join(text.split())  # collapse newlines/tabs
    if not text:
        return _result("unknown", "Paste a CanLII address or a citation such as 2008 SCC 8.")

    links = [_parse_url(token) for token in _CANLII_TOKEN.findall(text)]
    for link in links:
        if link["kind"] == "unknown":
            return link
    text = _CANLII_TOKEN.sub(" ", text).strip()
    if _SCHEME.match(text) or "://" in text:
        return _result("unknown", "Only canlii.org addresses can be read. Paste a CanLII address or a citation "
                       "such as 2008 SCC 8.")

    citations = [_parse_canlii_citation(text, m) for m in _CANLII_CITE.finditer(text)]
    for m in _NEUTRAL.finditer(text):
        code = m.group("court").upper()
        if code != "CANLII" and (code in COURTS or m.group("court").isupper()):
            citations.append(_parse_neutral(text, m, code))

    # Keep the supplied link (including a pinpoint) only if all identifiers agree.
    decisions = [link for link in links if link["fields"]["canlii_case_id"]]
    fields = [r["fields"] for r in decisions + citations]
    ids = {f["canlii_case_id"] or f["neutral_citation"] for f in fields}
    dbs = {f["canlii_db"] for f in fields if f["canlii_db"]}
    if len(ids) > 1 or len(dbs) > 1 or (len(links) > 1 and len(decisions) != len(links)):
        return _result("unknown", "These references may identify different decisions. Paste one decision at a time.")
    if decisions:
        result = decisions[0]
        if citations:
            result["fields"]["style_of_cause"] = citations[0]["fields"]["style_of_cause"]
            result["message"] = "Read from the citation and address. Check the case details."
        return result
    if citations:
        result = citations[0]
        if links:
            result["message"] += " The pasted link could not be matched offline and was ignored."
        return result
    if links:
        return links[0]
    return _result(
        "unknown",
        "Couldn't read a citation. Try a neutral citation (2008 SCC 8), a CanLII citation "
        "(2010 CanLII 12345 (ON SC)) or a full canlii.org address.",
        search=search_url(text),
    )


def _parse_url(raw: str) -> dict:
    raw = raw.lstrip("([<{“‘«\"'").rstrip(".,;)]>}”’»\"'")
    candidate = raw if _SCHEME.match(raw) else "https://" + raw
    if candidate.lower().startswith(("http://", "https://")):
        try:
            host = (urlsplit(candidate).hostname or "").lower()
        except ValueError:
            host = ""
        if host in SHORT_LINK_HOSTS:
            return _result(
                "canlii_short_link",
                "Short links can't be read offline — open it and paste the full canlii.org address.",
            )
    url = _clean_canlii_url(raw)
    if url is None:
        return _result("unknown", "That is not a canlii.org address. Paste a CanLII address or a citation "
                       "such as 2008 SCC 8.")
    fields = _empty_fields()
    fields.update(url=url, source="canlii")
    path = urlsplit(url).path.lower()
    m = _CASE_PATH.match(path)
    if not m:
        if "/doc/" in path:
            return _result("unknown", "The decision address looks incomplete or inconsistent. Check the link.")
        if re.fullmatch(r"/(?:en|fr)/[a-z]{2,3}/[a-z0-9]{2,40}/?", path):
            return _result("unknown", "This is a database directory. Paste the address of one decision.")
        return _result("canlii_url", "This CanLII address is kept as a link, but it doesn't look like a decision "
                       "page; fill in the case details yourself.", fields)
    lang, folder, db, year, case_id = (m.group(k) for k in ("lang", "folder", "db", "year", "case_id"))
    fields.update(language=lang, canlii_db=db, canlii_case_id=case_id, year=int(year))
    known = COURTS_BY_DB.get(db)
    if known:
        fields.update(court=known[1].name, jurisdiction=known[1].jurisdiction)
    search = ""
    cid = _CASE_ID.match(case_id)
    if (known and known[1].folder != folder) or (cid and (
        cid.group("year") != year or (known and cid.group("letters") not in ("canlii", known[0].lower()))
    )):
        return _result("unknown", "The court or year does not match the decision address. Check the link.")
    if cid and cid.group("letters") == "canlii":
        search = f"{cid.group('year')} CanLII {int(cid.group('num'))}"
    elif cid and known and cid.group("letters").upper() == known[0]:
        fields["neutral_citation"] = f"{cid.group('year')} {known[0]} {int(cid.group('num'))}"
        search = fields["neutral_citation"]
    message = "Read from the CanLII address. Add the style of cause."
    return _result("canlii_url", message, fields, url_derived=False, search=search_url(search or case_id, lang))


def _parse_neutral(text: str, m: re.Match, code: str) -> dict:
    year, num = int(m.group("year")), int(m.group("num"))
    fields = _empty_fields()
    cite = f"{year} {code} {num}"
    fields.update(style_of_cause=_style_before(text, m.start()), neutral_citation=cite, year=year,
                  source="canlii", language="en")
    court = COURTS.get(code)
    if court is None:
        return _result("neutral_citation", f"Read {cite}. The court {code} isn't in the offline table, so no "
                       "CanLII link could be built; search CanLII instead.", fields, search=search_url(cite))
    case_id = f"{year}{code.lower()}{num}"
    fields.update(court=court.name, jurisdiction=court.jurisdiction, canlii_db=court.db, canlii_case_id=case_id,
                  url=case_url("en", court.folder, court.db, year, case_id))
    return _result("neutral_citation", f"Read {cite}. The CanLII link was built from the citation; check that it "
                   "opens the right decision.", fields, url_derived=True, search=search_url(cite))


def _parse_canlii_citation(text: str, m: re.Match) -> dict:
    year, num = int(m.group("year")), int(m.group("num"))
    cite = f"{year} CanLII {num}"
    fields = _empty_fields()
    fields.update(style_of_cause=_style_before(text, m.start()), year=year, source="canlii", language="en",
                  canlii_case_id=f"{year}canlii{num}")
    db = re.sub(r"[^a-z]", "", (m.group("court") or "").lower())
    known = COURTS_BY_DB.get(db)
    if known is None:
        return _result("canlii_citation", f"Read {cite}. Add the court so a CanLII link can be built, or search "
                       "CanLII.", fields, search=search_url(cite))
    court = known[1]
    fields.update(court=court.name, jurisdiction=court.jurisdiction, canlii_db=db,
                  url=case_url("en", court.folder, db, year, fields["canlii_case_id"]))
    return _result("canlii_citation", f"Read {cite}. The CanLII link was built from the citation; check that it "
                   "opens the right decision.", fields, url_derived=True, search=search_url(cite))
