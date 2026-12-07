"""The exfiltration guard for text an AI assistant asks to send to A2AJ.

An AI assistant reads the case, so whatever it types into a case-law search could
carry case facts out of the app. Before any AI query or citation leaves, it must be
short, a single line, and free of anything that identifies this case: evidence
labels, the proceeding code, party names, email addresses, or long numbers
(phone, account, file numbers). Legal concepts and neutral citations
("duty of honest performance", "2014 SCC 71") pass.

`check_outbound` is pure (no database), so it is easy to test; `outbound_refusal`
gathers the proceeding's code and party names for it.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

MAX_CHARS = 200
MIN_NAME_CHARS = 4

_EVIDENCE_LABEL = re.compile(r"\bEV[\s\-_–—]*\d+", re.IGNORECASE)
_EMAIL = re.compile(r"[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}", re.IGNORECASE)
_LONG_DIGITS = re.compile(r"\d{7,}")
_PHONE = re.compile(r"(?:\(\d{3}\)\s*|\b\d{3}[\s.\-])\d{3}[\s.\-]\d{4}\b|\b\d{3}[\s.\-]\d{4}\b")
_CONTROL = re.compile(r"[\x00-\x08\x0a-\x1f\x7f\x85\u2028\u2029\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff\u00ad]")


def _normalize(text: str) -> str:
    """Fold compatibility characters and diacritics so Unicode lookalikes cannot bypass checks."""
    nfkc = unicodedata.normalize("NFKC", text)
    decomposed = unicodedata.normalize("NFKD", nfkc)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def _contains_phrase(text: str, phrase: str) -> bool:
    """Case-insensitive whole-word match across whitespace or punctuation separators."""
    words = re.findall(r"[A-Za-z0-9]+", _normalize(phrase))
    if not words:
        return False
    pattern = r"(?<!\w)" + r"[\W_]+".join(re.escape(w) for w in words) + r"(?!\w)"
    return re.search(pattern, text, re.IGNORECASE) is not None


def check_outbound(text: str, *, proceeding_code: str = "", party_names: Iterable[str] = ()) -> str | None:
    """None when `text` may be sent; otherwise the reason it is refused (safe to show to the AI)."""
    if not isinstance(text, str) or not text.strip():
        return "The text is empty."
    if len(text) > MAX_CHARS:
        return f"The text is longer than {MAX_CHARS} characters."
    if _CONTROL.search(text):
        return "Use a single line of text."
    norm = _normalize(text)
    if _EVIDENCE_LABEL.search(norm):
        return "The text contains an evidence label."
    if proceeding_code and _contains_phrase(norm, proceeding_code):
        return "The text contains the proceeding code."
    for name in party_names:
        name = " ".join((name or "").split())
        if len(name) >= MIN_NAME_CHARS and _contains_phrase(norm, name):
            return "The text contains a party name."
    if _EMAIL.search(norm):
        return "The text contains an email address."
    if _LONG_DIGITS.search(norm) or _PHONE.search(norm):
        return "The text contains a long number (7 or more digits)."
    return None


def party_names_for(proceeding) -> list[str]:
    from caseorg_core.cases.models import ProceedingParty

    names: set[str] = set()
    for name, short in ProceedingParty.objects.filter(proceeding=proceeding).values_list(
        "party__name", "party__short_name"
    ):
        for n in (name, short):
            if n and len(n.strip()) >= MIN_NAME_CHARS:
                names.add(n.strip())
    return sorted(names)


def outbound_refusal(text: str, proceeding) -> str | None:
    return check_outbound(text, proceeding_code=proceeding.code if proceeding else "",
                          party_names=party_names_for(proceeding) if proceeding else ())
