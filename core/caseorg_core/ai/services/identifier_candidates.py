"""Conservative, unreviewed identifier candidates from one authorized source block.

The caller supplies scoped text. Results are source spans, not validated identities or case records.
This extractor is independent of the existing names-and-dates engine and does not change document job results.
"""

import re
import unicodedata
from dataclasses import dataclass

from .mention_candidates import MAX_TEXT

MAX_RESULTS = 1000

# These deliberately cover common forms only; no candidate establishes an address owner's identity.
_EMAIL = re.compile(
    r"(?<![\w.+@-])(?P<value>[A-Za-z0-9][A-Za-z0-9._%+-]{0,63}@"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+)"
    r"(?![\w@-]|\.[A-Za-z0-9.])"
)
_PHONE = re.compile(
    r"\b(?:tel(?:ephone)?|phone|mobile|fax)[ \t]*[:#][ \t]*"
    r"(?P<value>\+?[0-9(][0-9() .-]{5,32}[0-9)])(?![\w.+()-])",
    re.IGNORECASE,
)
_INVOICE = re.compile(
    r"\b(?:invoice|inv)[ \t]*(?:number\b|no\b\.?|#|:)[ \t]*"
    r"(?P<value>[A-Za-z0-9][A-Za-z0-9/-]{0,63})(?![\w/-])",
    re.IGNORECASE,
)
_ADDRESS = re.compile(r"(?<!\w)(?:address|주소)[ \t]*[:：][ \t]*(?P<value>[^\r\n]*)", re.IGNORECASE)
_AMOUNT = re.compile(r"(?<!\w)(?:amount|금액)[ \t]*[:：][ \t]*(?P<value>[^\r\n]*)", re.IGNORECASE)
_AMOUNT_VALUE = re.compile(
    r"(?:[+-]?(?:(?:CAD|USD|EUR|GBP|KRW)[ \t]+|[$€£₩])?"
    r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]{1,4})?"
    r"|\((?:(?:CAD|USD|EUR|GBP|KRW)[ \t]+|[$€£₩])?"
    r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]{1,4})?\))",
    re.IGNORECASE,
)
MAX_ADDRESS = 160
MAX_AMOUNT = 40


@dataclass(frozen=True)
class IdentifierCandidate:
    kind: str
    start: int
    end: int
    written: str


@dataclass(frozen=True)
class IdentifierScan:
    candidates: tuple[IdentifierCandidate, ...]
    refused: str = ""


def scan_identifiers(text: str) -> IdentifierScan:
    """Find bounded common forms without interpreting or normalizing their meaning."""
    if len(text) > MAX_TEXT:
        return IdentifierScan((), "too_long")
    if not unicodedata.is_normalized("NFC", text):
        return IdentifierScan((), "not_nfc")

    found = []
    for kind, pattern in (("email", _EMAIL), ("phone", _PHONE), ("invoice", _INVOICE), ("address", _ADDRESS),
                          ("amount", _AMOUNT)):
        for match in pattern.finditer(text):
            written = match["value"]
            start, end = match.span("value")
            if kind == "email":
                local, domain = written.split("@")
                if ".." in local or local.endswith(".") or len(domain) > 253:
                    continue
            elif kind == "phone":
                digits = sum(c.isdigit() for c in written)
                if not 7 <= digits <= 15 or written.count("(") != written.count(")"):
                    continue
                if written.count("(") > 1 or ("(" in written and written.index("(") > written.index(")")):
                    continue
            elif kind == "invoice" and not any(c.isdigit() for c in written):
                continue
            elif kind == "address":
                written = written.rstrip(" \t")
                end = start + len(written)
                if (not written or len(written) > MAX_ADDRESS or not any(c.isdigit() for c in written)
                        or not any(c.isalpha() for c in written) or any(c in written for c in "@;\t")
                        or any(unicodedata.category(c).startswith("C") for c in written)):
                    continue
            elif kind == "amount":
                written = written.rstrip(" \t")
                end = start + len(written)
                if len(written) > MAX_AMOUNT or not _AMOUNT_VALUE.fullmatch(written):
                    continue
            found.append(IdentifierCandidate(kind, start, end, written))
            if len(found) > MAX_RESULTS:
                return IdentifierScan((), "too_many")
    return IdentifierScan(tuple(sorted(found, key=lambda candidate: (candidate.start, candidate.end, candidate.kind))))
