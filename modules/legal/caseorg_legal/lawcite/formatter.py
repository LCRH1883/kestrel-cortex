"""McGill-style citation formatting for Canadian case law and legislation. Pure functions, no database.

Every formatting rule lives here so the picker, the table of authorities and any later
export agree. "McGill-style" only: common rules of the Canadian Guide to Uniform Legal
Citation, not a claim of conformity with any one edition.

A citation is a list of segments ``{"text", "italic"}``; ``render`` turns them into
plain ``text`` and ``markdown`` (``*…*`` italics) so an editor can insert either
without re-parsing. Stored data is never changed: periods are dropped ("v." → "v",
"S.C.R." → "SCR", "R.S.C. 1985, c. C-46" → "RSC 1985, c C-46") in the output only.
"""

from __future__ import annotations

import re

DASH = "–"  # en dash for ranges

_PERIOD = re.compile(r"(?<!\d)\.|\.(?!\d)")  # a period that is not a decimal point between digits
_SPACES = re.compile(r"\s+")
_RANGE = re.compile(r"\s*(?:-|–|—|\bto\b)\s*")
_VERSUS = re.compile(r"\s+v[.s]*\s+", re.IGNORECASE)  # " v. ", " v ", " vs. "
_CROWN = re.compile(r"^(?:R|The Queen|The King|Her Majesty the Queen|His Majesty the King|Regina|Rex)\.?$",
                    re.IGNORECASE)
_TRAILING_PAREN = re.compile(r"\s*\([^()]*\)\s*$")
_CORP_SUFFIX = re.compile(r"(?:,?\s+(?:Ltd|Limited|Inc|Incorporated|Corp|Corporation|Co|LLP|LLC|ULC)\.?)+$",
                          re.IGNORECASE)
_LABEL_PREFIX = re.compile(r"^(?:sections?|ss?\.?|rules?|rr?\.?)\s+", re.IGNORECASE)
_MD_SPECIAL = re.compile(r"([\\`*_\[\]<>])")


# ------------------------------------------------------------------ segments


def seg(text: str, italic: bool = False) -> dict:
    return {"text": text, "italic": italic}


def _merge(segments: list[dict]) -> list[dict]:
    out: list[dict] = []
    for s in segments:
        if not s["text"]:
            continue
        if out and out[-1]["italic"] == s["italic"]:
            out[-1] = seg(out[-1]["text"] + s["text"], s["italic"])
        else:
            out.append(seg(s["text"], s["italic"]))
    return out


def md_escape(text: str) -> str:
    return _MD_SPECIAL.sub(r"\\\1", text)


def to_markdown(segments: list[dict]) -> str:
    parts = []
    for s in _merge(segments):
        text = md_escape(s["text"])
        if s["italic"]:
            core = text.strip()
            if core:
                lead = text[: len(text) - len(text.lstrip())]
                trail = text[len(text.rstrip()):]
                text = f"{lead}*{core}*{trail}"
        parts.append(text)
    return "".join(parts)


def render(segments: list[dict]) -> dict:
    """{text, markdown, segments} for a list of segments."""
    merged = _merge(segments)
    return {"text": "".join(s["text"] for s in merged), "markdown": to_markdown(merged), "segments": merged}


# ------------------------------------------------------------------ cleaning


def squash(text: str) -> str:
    return _SPACES.sub(" ", text or "").strip()


def strip_periods(text: str) -> str:
    """McGill drops periods in abbreviations: 'R.S.C. 1985, c. C-46' → 'RSC 1985, c C-46'. Decimals stay."""
    return squash(_PERIOD.sub("", text or ""))


def style_of_cause(text: str) -> str:
    """'Bhasin v. Hrynew' → 'Bhasin v Hrynew'; 'R. v. Jordan' → 'R v Jordan'. Nothing else is changed."""
    text = squash(text)
    text = _VERSUS.sub(" v ", text)
    return re.sub(r"^R\.(?=\s+v\s)", "R", text)


def parties(style: str) -> list[str]:
    return [p.strip() for p in re.split(r"\s+v\s+", style_of_cause(style)) if p.strip()]


def default_short_name(style: str) -> str:
    """First party's name ('Bhasin'); for a Crown prosecution, the accused ('R v Jordan' → 'Jordan')."""
    names = parties(style)
    if not names:
        return ""
    name = names[0]
    if len(names) > 1 and _CROWN.match(name):
        name = names[1]
    name = _TRAILING_PAREN.sub("", name)
    name = _CORP_SUFFIX.sub("", name).strip().rstrip(",")
    return name or names[0]


def clean_short_name(text: str) -> str:
    return squash((text or "").replace("*", "").replace("_", " ").strip("[] "))


# ------------------------------------------------------------------ case law


def pinpoint_words(kind: str, start: str, end: str = "") -> str:
    """'para 93', 'paras 93–94', '494', '494–495' (the words after 'at')."""
    start, end = squash(str(start or "")), squash(str(end or ""))
    if not start:
        return ""
    if not end:
        m = re.fullmatch(r"(\S+?)\s*(?:-|–|—)\s*(\S+)", start)  # a range typed into one field
        if m:
            start, end = m.group(1), m.group(2)
    is_range = bool(end) and end != start
    span = f"{start}{DASH}{end}" if is_range else start
    if kind == "page":
        return span
    return f"paras {span}" if is_range else f"para {span}"


def pinpoint_label(kind: str, start: str, end: str = "") -> str:
    """Label for a table of authorities: 'para 93', 'paras 93–94', 'p 494', 'pp 494–495'."""
    words = pinpoint_words(kind, start, end)
    if kind == "page" and words:
        return f"pp {words}" if DASH in words else f"p {words}"
    return words


def format_case(
    *, style: str, neutral: str = "", reporter: str = "", court: str = "", year=None,
    pin_kind: str = "", pin_start: str = "", pin_end: str = "", form: str = "full", short_name: str = "",
    establish_short: bool = False,
) -> dict:
    """A case citation.

    full:  *Bhasin v Hrynew*, 2014 SCC 71[ at para 93][ [*Bhasin*]]
           *Bhasin v Hrynew*, 2014 SCC 71, [2014] 3 SCR 494 at 494 (a page pinpoint cites the reporter's pages)
    short: *Bhasin*[ at para 93]
    Without a neutral citation the reporter citation is used; with neither, (court year).
    """
    style_text = style_of_cause(style)
    short = clean_short_name(short_name) or default_short_name(style_text)
    at = pinpoint_words(pin_kind or "para", pin_start, pin_end)
    if form == "short":
        out = [seg(short or style_text, True)]
        if at:
            out.append(seg(f" at {at}"))
        return render(out)
    out = [seg(style_text, True)]
    # The neutral citation alone; the reporter when there is none, or when a page pinpoint needs its pages.
    neutral, reporter = squash(neutral), strip_periods(reporter)
    cites = [neutral] if neutral else []
    if reporter and (not neutral or (pin_kind == "page" and at)):
        cites.append(reporter)
    if cites:
        out.append(seg(", " + ", ".join(cites)))
    else:
        tail = " ".join(x for x in (strip_periods(court), str(year or "")) if x)
        if tail:
            out.append(seg(f" ({tail})"))
    if at:
        out.append(seg(f" at {at}"))
    if establish_short and short and short != style_text:
        out += [seg(" ["), seg(short, True), seg("]")]
    return render(out)


# ------------------------------------------------------------------ legislation


def is_rules(title: str) -> bool:
    """Court rules ('Rules of Civil Procedure') are cited by rule: 'r 20.04'."""
    return squash(title).lower().startswith("rules of")


def clean_label(label: str) -> str:
    """'s. 718.1' / 'section 718.1' → '718.1'; subsection labels stay as printed ('718.1(1)')."""
    return _LABEL_PREFIX.sub("", squash(label)).replace(" (", "(")


def _numbered(label: str) -> bool:
    return label[:1].isdigit()


def section_words(labels: list[str], *, rule: bool = False, as_range: bool = False) -> str:
    """['718.1'] → 's 718.1'; ['718', '718.2'] with as_range → 'ss 718–718.2'; schedules stay as printed."""
    labels = [clean_label(x) for x in labels if squash(x)]
    if not labels:
        return ""
    one, many = ("r", "rr") if rule else ("s", "ss")
    if len(labels) == 1:
        label = labels[0]
        m = re.fullmatch(r"(\S+?)\s*(?:-|–|—)\s*(\S+)", label)
        if m and _numbered(label):
            return f"{many} {m.group(1)}{DASH}{m.group(2)}"
        return f"{one} {label}" if _numbered(label) else label
    numbered = [x for x in labels if _numbered(x)]
    other = [x for x in labels if not _numbered(x)]
    parts = []
    if numbered:
        body = f"{numbered[0]}{DASH}{numbered[-1]}" if as_range and len(numbered) > 1 else ", ".join(numbered)
        parts.append(f"{many if len(numbered) > 1 else one} {body}")
    parts.extend(other)
    return ", ".join(parts)


def format_legislation(
    *, title: str, citation: str = "", labels: list[str] | None = None, form: str = "full", as_range: bool = False,
) -> dict:
    """A statute or regulation citation.

    full:  *Criminal Code*, RSC 1985, c C-46, s 718.1
    short: *Criminal Code*, s 718.1
    'Rules of …' instruments use 'r'. With no labels, the instrument alone.
    """
    title_text = squash(title).rstrip(".")
    out = [seg(title_text, True)]
    cite = strip_periods(citation).rstrip(",")
    if form != "short" and cite:
        out.append(seg(f", {cite}"))
    words = section_words(labels or [], rule=is_rules(title_text), as_range=as_range)
    if words:
        out.append(seg(f", {words}"))
    return render(out)


def sort_key(text: str) -> str:
    """Plain, case-insensitive alphabetical order."""
    return squash(text).casefold()
