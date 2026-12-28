"""Validate M4 extractor output against the exact source text sent to it.

Callers must supply one policy-permitted block or contiguous slice at a time. This module
does not load evidence, call a model, verify an interpretation, or create case records.
"""

import re
from collections.abc import Collection, Iterator
from dataclasses import dataclass
from enum import StrEnum

from caseorg_core.citations import quote_check

SCHEMA = "fact-spans-v1"
WINDOW_CHARS = 2_000
OVERLAP_CHARS = 200
WINDOW_STEP = WINDOW_CHARS - OVERLAP_CHARS
MAX_CLAIMS = 20
_EXPLICIT_PROMISE = re.compile(r"\b(?:promise[sd]?|undertook|undertake[sd]?) to\b|(?:겠다고|기로) +약속했", re.I)
FIELDS = {"actor", "action", "recipient", "amount", "date", "deadline", "condition", "attribution"}


class GroundingError(ValueError):
    """Invalid extractor output; the error never includes source or model text."""


class Kind(StrEnum):
    REPORTED_EVENT = "reported_event"
    PROMISE = "promise"
    DEADLINE = "deadline"


class Stance(StrEnum):
    REPORTED = "reported"
    DENIED = "denied"
    HYPOTHETICAL = "hypothetical"
    ALLEGED = "alleged"


def review_label(fact: dict) -> str:
    label = {"reported_event": "Event account", "promise": "Promise", "deadline": "Stated deadline"}[fact["kind"]]
    return f"{label} ({fact['stance']})"


@dataclass(frozen=True)
class SourceWindow:
    block_id: int
    start: int
    text: str


@dataclass(frozen=True)
class SourceSpan:
    block_id: int
    start: int
    end: int
    text: str
    # CF7: "matches", or "corrected" when the model's wording differed slightly and the source's replaced it.
    check: str = quote_check.MATCHES
    ai_text: str = ""


@dataclass(frozen=True)
class GroundedClaim:
    """Text provenance only. The kind and stance still need human review."""

    kind: Kind
    stance: Stance
    evidence: SourceSpan
    fields: dict[str, SourceSpan]

    @property
    def quote_check(self) -> str:
        return self.evidence.check

    @property
    def ai_quote(self) -> str:
        return self.evidence.ai_text


def windows_for(block_id: int, text: str, *, block_start: int = 0) -> Iterator[SourceWindow]:
    """Map bounded windows back to the original block, without normalizing or joining slices."""
    for start in range(0, len(text), WINDOW_STEP):
        end = min(start + WINDOW_CHARS, len(text))
        yield SourceWindow(block_id, block_start + start, text[start:end])
        if end == len(text):
            break


def _span(window: SourceWindow, value: object, *, exact: bool = False) -> SourceSpan:
    if not isinstance(value, dict) or value.keys() != {"start", "end", "text"}:
        raise GroundingError("Every span needs start, end and exact source text.")
    start, end, quote = value["start"], value["end"], value["text"]
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(window.text):
        raise GroundingError("Span offsets must be code points inside the source window.")
    text = window.text[start:end]
    if isinstance(quote, str) and text.strip() and quote == text:
        return SourceSpan(window.block_id, window.start + start, window.start + end, text)
    if exact or not isinstance(quote, str) or not quote.strip():
        raise GroundingError("Span text does not match the source.")
    # CF7: the offsets or wording are slightly off. A bounded near match inside this window is used instead, in the
    # source's own wording; anything further off still rejects the window.
    found = quote_check.check_quote(quote, window.text, hint=start)
    if not found.ok or not found.quote.strip():
        raise GroundingError("Span text does not match the source.")
    corrected = found.status == quote_check.CORRECTED
    return SourceSpan(window.block_id, window.start + found.start, window.start + found.end, found.quote,
                      check=found.status, ai_text=quote if corrected else "")


def validate_output(window: SourceWindow, output: object, *,
                    example_passages: Collection[str] = (), exact_spans: bool = False) -> tuple[GroundedClaim, ...]:
    """Accept a strict, versioned payload or reject the entire window's output."""
    if (not isinstance(output, dict) or output.keys() != {"schema", "claims"}
            or output["schema"] != SCHEMA or not isinstance(output["claims"], list)):
        raise GroundingError("Expected a versioned fact extraction payload.")
    if len(output["claims"]) > MAX_CLAIMS:
        raise GroundingError("Too many claims for one source window.")
    found = []
    for raw in output["claims"]:
        if not isinstance(raw, dict) or raw.keys() != {"kind", "stance", "evidence", "fields"}:
            raise GroundingError("Each claim needs a kind, stance, evidence and fields.")
        try:
            kind, stance = Kind(raw["kind"]), Stance(raw["stance"])
        except ValueError:
            raise GroundingError("Unknown claim kind or stance.") from None
        evidence = _span(window, raw["evidence"], exact=exact_spans)
        if kind == Kind.REPORTED_EVENT and _EXPLICIT_PROMISE.search(evidence.text):
            raise GroundingError("An explicit promise is not evidence that the promised act occurred.")
        if any(example and example in evidence.text for example in example_passages):
            raise GroundingError("The evidence repeats a supplied example.")
        if window.text.find(evidence.text) != window.text.rfind(evidence.text):
            raise GroundingError("The evidence needs context to distinguish repeated wording.")
        fields = raw["fields"]
        required = {"action", "deadline"} if kind == Kind.DEADLINE else {"action"}
        if stance == Stance.ALLEGED:
            required.add("attribution")
        if not isinstance(fields, dict) or not required <= fields.keys() <= FIELDS:
            raise GroundingError("Unknown or missing assertion fields.")
        if kind != Kind.DEADLINE and "deadline" in fields:
            raise GroundingError("A deadline must be a separate claim.")
        resolved = {name: _span(window, value, exact=exact_spans) for name, value in fields.items()}
        if any(not evidence.start <= s.start < s.end <= evidence.end for s in resolved.values()):
            raise GroundingError("Every assertion field must be inside its supporting passage.")
        found.append(GroundedClaim(kind, stance, evidence, resolved))
    return tuple(found)
