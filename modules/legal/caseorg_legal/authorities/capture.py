"""Offline helpers for the "Send to Case Organizer" browser button (capture).

The bookmarklet hands the app only the page address, the page title and the
text the user highlighted. Everything here reads those three strings; nothing
fetches the address (a test checks this module has no network imports). The
results are suggestions the user checks on the capture screen before saving.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from . import canlii_links

MAX_TITLE = 300
MAX_SELECTION = 4000
MAX_SOURCE_URL = 500
MAX_QUOTE = 1000  # AuthorityPinpoint.quote

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f​-‏‪-‮⁦-⁩]")
_NO_SPACE_OR_CONTROL = re.compile(r"^[^\s\x00-\x1f\x7f]+$")

# ------------------------------------------------------------------ source address


def source_url(url: str) -> str:
    """The page address when it is a plain http(s) address of at most 500 characters, else ""."""
    url = (url or "").strip()
    if not url or len(url) > MAX_SOURCE_URL or not _NO_SPACE_OR_CONTROL.match(url):
        return ""
    try:
        parts = urlsplit(url)
        _ = parts.port
    except ValueError:
        return ""
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname or "@" in parts.netloc:
        return ""
    return url


# ------------------------------------------------------------------ title → style of cause

# A citation that ends the style of cause in a page title: neutral, CanLII or reporter.
_TITLE_CITATION = re.compile(
    r"(?:\b(?:18|19|20)\d{2}\s+[A-Z][A-Za-z]{1,7}\s+\d{1,7}\b"  # 2014 SCC 71, 2010 CanLII 123
    r"|\[(?:18|19|20)\d{2}\]\s+\d*\s*[A-Z]"  # [2014] 3 SCR 494
    r"|\((?:18|19|20)\d{2}\),\s+\d+\s+[A-Z])"  # (1990), 74 OR (2d)
)
_SEGMENT_SPLIT = re.compile(r"\s+[|\-–—·:]\s+")
# Segments of a title that name the site rather than the case.
_SITE_WORDS = re.compile(
    r"\b(?:canlii|lexum|court|cour|tribunal|decisions?|d[ée]cisions?|judgments?|jugements?|cases?|scc|csc|"
    r"search|recherche|home|accueil|website|site)\b",
    re.IGNORECASE,
)
_CASE_NAME = re.compile(r"\s(?:v|c)\.?\s|^(?:Re|Reference re|Renvoi)\b", re.IGNORECASE)
_TRAILING_PUNCT = " ,;:-–—(|·"


def clean_text(text: str, limit: int) -> str:
    """Control characters removed, whitespace collapsed, capped."""
    return " ".join(_CONTROL.sub("", text or "").split())[:limit]


def style_of_cause(title: str) -> str:
    """The case name in a page title: site suffixes (" - CanLII", " | ...") and the citation removed."""
    title = clean_text(title, MAX_TITLE)
    if not title:
        return ""
    m = _TITLE_CITATION.search(title)
    if m and m.start() > 0:
        return title[: m.start()].rstrip(_TRAILING_PUNCT).strip()
    if m:  # the title starts with the citation: look at what follows it
        title = title[m.end():].lstrip(_TRAILING_PUNCT + ")").strip()
        title = re.sub(r"^\(?CanLII\)?\s*", "", title, flags=re.IGNORECASE).lstrip(_TRAILING_PUNCT).strip()
    segments = [s.strip() for s in _SEGMENT_SPLIT.split(title) if s.strip()]
    if len(segments) > 1:
        named = [s for s in segments if _CASE_NAME.search(s)]
        segments = named or [s for s in segments if not _SITE_WORDS.search(s)]
    return segments[0].rstrip(_TRAILING_PUNCT).strip() if segments else ""


# ------------------------------------------------------------------ selection → paragraph, quote

_LEADING_PARA = re.compile(
    r"^\s*(?:"
    r"\[\s*(?P<bracket>\d{1,4})\s*\]"
    r"|(?:paras?\.?|paragraphs?|¶+)\s*(?P<word>\d{1,4})(?:\s*(?:-|–|to)\s*(?P<word_end>\d{1,4}))?"
    r"|(?P<dot>\d{1,4})\.(?=\s)"
    r")",
    re.IGNORECASE,
)
# Paragraph markers at the start of a line, e.g. "[14]" in a selection running over several paragraphs.
_LINE_MARKER = re.compile(r"(?:^|\n)[ \t]*\[\s*(\d{1,4})\s*\]")


def paragraph(selection: str) -> dict | None:
    """{start, end} from a leading "[12]", "12." or "para 12"; end set when [12] … [14] markers follow."""
    selection = _CONTROL.sub("", selection or "")[:MAX_SELECTION]
    m = _LEADING_PARA.match(selection)
    if not m:
        return None
    start = int(m.group("bracket") or m.group("word") or m.group("dot"))
    if start < 1:
        return None
    end = int(m.group("word_end")) if m.group("word_end") else None
    if end is None:
        markers = [int(n) for n in _LINE_MARKER.findall(selection)]
        later = [n for n in markers if n > start]
        end = later[-1] if later else None
    if end is not None and end <= start:
        end = None
    return {"start": str(start), "end": str(end) if end else ""}


def quote(selection: str) -> tuple[str, bool]:
    """The selection with whitespace collapsed (paragraph markers kept), at most 1000 characters."""
    text = clean_text(selection, MAX_SELECTION)
    if len(text) <= MAX_QUOTE:
        return text, False
    cut = text[: MAX_QUOTE - 1]
    space = cut.rfind(" ")
    if space > MAX_QUOTE * 0.8:
        cut = cut[:space]
    return cut.rstrip() + "…", True


# ------------------------------------------------------------------ the whole preview, minus the database


def read_capture(url: str, title: str, selection: str) -> dict:
    """Everything the preview shows that can be read offline from the three captured strings."""
    reference = canlii_links.parse_reference(clean_text(title, MAX_TITLE))
    style = style_of_cause(title)
    if canlii_links.is_canlii_url(url):
        page = canlii_links.parse_reference(url)
        address, heading = page["fields"], reference["fields"]
        # A CanLII-numbered page may also have a neutral citation in its title.
        # Compare like identifiers and any shared court/year before suggesting a case.
        conflict = any(address[k] and heading[k] and address[k] != heading[k]
                       for k in ("neutral_citation", "canlii_db", "year"))
        if "canlii" in heading["canlii_case_id"] and "canlii" in address["canlii_case_id"]:
            conflict |= heading["canlii_case_id"] != address["canlii_case_id"]
        if conflict or page["kind"] == "unknown":
            reference = canlii_links.parse_reference("")
            reference["message"] = "Check the decision address and page title before choosing an authority."
            style = ""
        else:
            reference = page
    text, truncated = quote(selection)
    return {
        "reference": reference,
        "style_of_cause": style,
        "source_url": source_url(url),
        "paragraph": paragraph(selection),
        "quote": text,
        "quote_truncated": truncated,
    }
