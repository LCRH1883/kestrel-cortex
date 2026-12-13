"""Validate M4 extractor output against the exact source text sent to it.

Callers must supply one policy-permitted block or contiguous slice at a time. This module
does not load evidence, call a model, verify an interpretation, or create case records.
"""

from collections.abc import Collection, Iterator
from dataclasses import dataclass
from enum import StrEnum

SCHEMA = "fact-spans-v1"
WINDOW_CHARS = 2_000
OVERLAP_CHARS = 200
WINDOW_STEP = WINDOW_CHARS - OVERLAP_CHARS
MAX_CLAIMS = 20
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


@dataclass(frozen=True)
class GroundedClaim:
    """Text provenance only. The kind and stance still need human review."""

    kind: Kind
    stance: Stance
    evidence: SourceSpan
    fields: dict[str, SourceSpan]


def windows_for(block_id: int, text: str, *, block_start: int = 0) -> Iterator[SourceWindow]:
    """Map bounded windows back to the original block, without normalizing or joining slices."""
    for start in range(0, len(text), WINDOW_STEP):
        end = min(start + WINDOW_CHARS, len(text))
        yield SourceWindow(block_id, block_start + start, text[start:end])
        if end == len(text):
            break


def _span(window: SourceWindow, value: object) -> SourceSpan:
    if not isinstance(value, dict) or value.keys() != {"start", "end", "text"}:
        raise GroundingError("Every span needs start, end and exact source text.")
    start, end, quote = value["start"], value["end"], value["text"]
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(window.text):
        raise GroundingError("Span offsets must be code points inside the source window.")
    text = window.text[start:end]
    if not isinstance(quote, str) or not text.strip() or quote != text:
        raise GroundingError("Span text does not match the source.")
    return SourceSpan(window.block_id, window.start + start, window.start + end, text)


def validate_output(window: SourceWindow, output: object, *,
                    example_passages: Collection[str] = ()) -> tuple[GroundedClaim, ...]:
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
        evidence = _span(window, raw["evidence"])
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
        resolved = {name: _span(window, value) for name, value in fields.items()}
        if any(not evidence.start <= s.start < s.end <= evidence.end for s in resolved.values()):
            raise GroundingError("Every assertion field must be inside its supporting passage.")
        found.append(GroundedClaim(kind, stance, evidence, resolved))
    return tuple(found)
