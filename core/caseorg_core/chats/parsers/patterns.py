"""Format-profile templates → patterns, matched with a timeout.

A profile writes line layouts as templates built from named pieces, e.g.
``"{date}, {time} - {rest}"`` or ``"{direction} {sender} ({phone}) on {date}, {time}"``.
Pieces compile to bounded sub-patterns, so a template cannot backtrack badly. Literal text is
escaped; a space in a template also matches a no-break or narrow no-break space (WhatsApp writes
U+202F before "a.m."). Raw patterns (profile "markers", the editor's Advanced mode) go through the
same ``regex`` engine with a per-match timeout, so a slow pattern fails instead of hanging a worker.
"""

from __future__ import annotations

import re as stdlib_re
from functools import lru_cache

import regex

MATCH_TIMEOUT = 0.05  # seconds per line; real lines match in microseconds

SPACE = "[ \u00a0\u202f]"

AMPM_WORDS = {
    "am": ["AM", "am", "A.M.", "a.m.", "a. m.", "오전", "午前", "上午"],
    "pm": ["PM", "pm", "P.M.", "p.m.", "p. m.", "오후", "午後", "下午"],
}


def _ampm_alternation() -> str:
    words = sorted({w for ws in AMPM_WORDS.values() for w in ws}, key=len, reverse=True)
    return "(?:" + "|".join(SPACE.join(map(regex.escape, w.split(" "))) for w in words) + ")"


AMPM = _ampm_alternation()

MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december"]


def _month_alternation() -> str:
    words = sorted({w for m in MONTHS for w in (m, m.capitalize(), m[:3].capitalize(), m[:3].capitalize() + ".")},
                   key=len, reverse=True)
    return "(?:" + "|".join(regex.escape(w) for w in words) + ")"

# Bounded pieces. Dates are captured loosely here; their order is resolved per file (dates.py).
PIECES = {
    "date": r"(?P<date>\d{4}년" + SPACE + r"?\d{1,2}월" + SPACE + r"?\d{1,2}일|" + _month_alternation()
            + SPACE + r"\d{1,2}," + SPACE + r"\d{4}|\d{1,4}(?:[./\-]" + SPACE + r"?|" + SPACE + r")\d{1,2}(?:[./\-]" + SPACE + r"?|" + SPACE
            + r")\d{1,4}\.?)",
    "time": r"(?P<time>(?:" + AMPM + SPACE + r"?)?\d{1,2}[:.]\d{2}(?:[:.]\d{2})?(?:" + SPACE + r"?" + AMPM + r")?)",
    "sender": r"(?P<sender>[^\n]{1,200}?)",
    "phone": r"(?P<phone>[^()\n]{0,40})",
    "title": r"(?P<title>[^\n]{1,300}?)",
    "count": r"(?P<count>\d{1,9})",
    "rest": r"(?P<rest>.*)",
    # Day-separator lines (KakaoTalk "--- Wednesday, October 9, 2024 ---"): the date in parts.
    "year": r"(?P<year>\d{4})",
    "month": r"(?P<month>\d{1,2}|" + _month_alternation() + ")",
    "day": r"(?P<day>\d{1,2})",
    "weekday": r"(?P<weekday>[^\W\d_]{1,20}\.?)",
    "body": r"(?P<body>.*)",
    "any": r"(?:.*?)",
    "rule": r"(?:-{3,}|={3,})",
}

UNNAMED = {"any", "rule"}  # pieces with no group, so they may appear more than once
PIECE_RE = stdlib_re.compile(r"\{([a-z_]+)\}")


class TemplateError(ValueError):
    pass


def template_to_pattern(template: str, directions: list[str] | None = None) -> str:
    """Translate a template into an anchored pattern string."""
    out: list[str] = []
    pos = 0
    seen: set[str] = set()
    for m in PIECE_RE.finditer(template):
        out.append(_literal(template[pos:m.start()]))
        name = m.group(1)
        if name in seen and name not in UNNAMED:
            raise TemplateError(f"{{{name}}} appears twice in the layout")
        seen.add(name)
        if name == "direction":
            if not directions:
                raise TemplateError("{direction} needs direction words")
            words = sorted(directions, key=len, reverse=True)
            out.append("(?P<direction>" + "|".join(_literal(w) for w in words) + ")")
        elif name in PIECES:
            out.append(PIECES[name])
        else:
            raise TemplateError(f"Unknown piece {{{name}}}")
        pos = m.end()
    out.append(_literal(template[pos:]))
    return "^" + "".join(out) + "$"


def _literal(text: str) -> str:
    return "".join(SPACE if ch == " " else regex.escape(ch) for ch in text)


@lru_cache(maxsize=256)
def compile_template(template: str, directions: tuple[str, ...] = ()) -> regex.Pattern:
    return regex.compile(template_to_pattern(template, list(directions) or None))


@lru_cache(maxsize=256)
def compile_raw(pattern: str) -> regex.Pattern:
    try:
        return regex.compile(pattern)
    except regex.error as exc:
        raise TemplateError(f"Pattern does not compile: {exc}") from exc


def match(pattern: regex.Pattern, text: str):
    """Full-string-anchored patterns use match(); a timeout counts as no match."""
    try:
        return pattern.match(text, timeout=MATCH_TIMEOUT)
    except TimeoutError:
        return None


def search(pattern: regex.Pattern, text: str):
    try:
        return pattern.search(text, timeout=MATCH_TIMEOUT)
    except TimeoutError:
        return None
