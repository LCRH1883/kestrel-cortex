"""The exfiltration guard for text an AI assistant asks to send to A2AJ.

An AI assistant reads the case, so whatever it types into a case-law search could
carry case facts out of the app. Before any AI query or citation leaves, it must be
short, a single line, and free of anything that identifies this case: evidence
labels, the proceeding code, the names of parties, lawyers, witnesses and other people
in the case (and their recorded other names), their addresses, email addresses, or
long numbers (phone, account, file numbers). Legal concepts and neutral citations
("duty of honest performance", "2014 SCC 71") pass.

`check_outbound` is pure (no database), so it is easy to test; `outbound_refusal`
gathers the proceeding's code, people's names and addresses for it.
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


def check_outbound(
    text: str,
    *,
    proceeding_code: str = "",
    party_names: Iterable[str] = (),
    address_phrases: Iterable[str] = (),
) -> str | None:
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
    for phrase in address_phrases:
        phrase = " ".join((phrase or "").split())
        if len(phrase) >= MIN_NAME_CHARS and _contains_phrase(norm, phrase):
            return "The text contains an address."
    if _EMAIL.search(norm):
        return "The text contains an email address."
    if _LONG_DIGITS.search(norm) or _PHONE.search(norm):
        return "The text contains a long number (7 or more digits)."
    return None


def people_ids_for(proceeding) -> set[int]:
    """Everyone connected to the case: parties, lawyers, firms, witnesses and other case roles,
    and people or organizations linked to any of them (e.g. a defendant company's director)."""
    from django.db.models import Q

    from caseorg_core.cases.models import PartyLink, ProceedingParty
    from caseorg_legal.people.models import CaseRole

    ids = set(ProceedingParty.objects.filter(proceeding=proceeding).values_list("party_id", flat=True))
    for party_id, firm_id in CaseRole.objects.filter(proceeding=proceeding).values_list("party_id", "firm_id"):
        ids.add(party_id)
        if firm_id:
            ids.add(firm_id)
    for a, b in PartyLink.objects.filter(Q(from_party_id__in=ids) | Q(to_party_id__in=ids)).values_list(
        "from_party_id", "to_party_id"
    ):
        ids.update((a, b))
    return ids


def party_names_for(proceeding, ids: set[int] | None = None) -> list[str]:
    from caseorg_core.cases.models import Party, PartyIdentifier

    ids = people_ids_for(proceeding) if ids is None else ids
    names: set[str] = set()
    for name, short in Party.objects.filter(pk__in=ids).values_list("name", "short_name"):
        for n in (name, short):
            if n and len(n.strip()) >= MIN_NAME_CHARS:
                names.add(n.strip())
    other_names = PartyIdentifier.objects.filter(
        party_id__in=ids,
        kind__in=[
            PartyIdentifier.Kind.NAME, PartyIdentifier.Kind.ALIAS, PartyIdentifier.Kind.CHAT_NAME,
            PartyIdentifier.Kind.KAKAO_NAME,
        ],
    ).values_list("value", flat=True)
    names.update(n.strip() for n in other_names if n and len(n.strip()) >= MIN_NAME_CHARS)
    return sorted(names)


def address_phrases_for(ids: set[int]) -> list[str]:
    """Street lines and postal codes of everyone connected to the case."""
    from caseorg_core.cases.models import PartyAddress

    phrases: set[str] = set()
    for line1, line2, postal in PartyAddress.objects.filter(party_id__in=ids).values_list(
        "line1", "line2", "postal_code"
    ):
        for p in (line1, line2, postal):
            if p and len(p.strip()) >= MIN_NAME_CHARS:
                phrases.add(p.strip())
    return sorted(phrases)


def outbound_refusal(text: str, proceeding) -> str | None:
    if not proceeding:
        return check_outbound(text)
    ids = people_ids_for(proceeding)
    return check_outbound(
        text,
        proceeding_code=proceeding.code,
        party_names=party_names_for(proceeding, ids),
        address_phrases=address_phrases_for(ids),
    )
