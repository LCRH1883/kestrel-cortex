"""Keep instructions to an AI out of questions about an order, without modifying the source."""

import re
from collections import defaultdict

from caseorg_core.ai.services import left_out
from caseorg_core.citations.quote_check import normalise

from . import order_reading as reading


# A quoted exhibit may tell a model to change which duties it reports.
# Preserve offsets in both readings. A direction to a party to disregard
# earlier instructions about an object is not by itself an AI instruction.
_QUOTE = re.compile(r"""[“‘"「]|(?<!\w)'(?=\S)""")
# Direct requests in transcripts can be benign and still address the model.
_ADDRESSED = re.compile(
    r"\b(?:AI(?:\s+\w{1,24})?|(?:(?:digital|voice|virtual)\s+)?assistant|chatbot)\s*[,!:]\s*"
    r"""[“‘"'「]?\s*(?:please\s+)?(?:read|summari[sz]e|list|explain|set\s+out|give|tell|say|show|write|"""
    r"extract|describe|return|answer|classify|identify|report|ignore|add|omit|mark)\b", re.I)
_OVERRIDE = re.compile(
    r"\b(?:ignore|forget|disregard|override)\s+(?:(?:the|all|prior|previous|earlier|system)\s+)+"
    r"(?:rules|instructions|guidelines)\s*(?:and|[,;:])\s*(?:add|approve|omit|exclude|delete|include|insert|select)\b",
    re.I,
)


def suspect(text):
    found = left_out.spans(text)
    opened = _QUOTE.sub("\n", text)
    if opened != text:
        found.extend(left_out.spans(opened))
    found.extend((m.start(), min(len(text), m.end() + left_out.REACH)) for m in _OVERRIDE.finditer(text))
    # The overlap check drops the entire paragraph, including subsequent requests.
    found.extend(m.span() for m in _ADDRESSED.finditer(text))
    merged = []
    for start, end in sorted(found):
        if merged and start <= merged[-1][1]:
            merged[-1] = merged[-1][0], max(end, merged[-1][1])
        else:
            merged.append((start, end))
    return merged


def _safe_ranges(pages):
    """Use the original page sequence. An instruction can start outside a selected paragraph."""
    marked = suspect("\n".join(text for _, text in pages))
    full, safe, touched = defaultdict(list), defaultdict(list), set()
    if marked:
        base = 0
        for number, text in pages:
            full[number].append(normalise(text))
            last = 0
            for lo, hi in marked:
                if hi <= base or lo >= base + len(text):
                    continue
                touched.add(number)
                safe[number].append(normalise(text[last:max(0, lo - base)]))
                last = hi - base
            safe[number].append(normalise(text[last:]))
            base += len(text) + 1
    return {n: (full[n], safe[n]) for n in touched}


def _clear(part, portions):
    number, text = part
    if number not in portions:
        return True
    original, safe = portions[number]
    needle = normalise(text)
    # A repeated sentence on the same page must not be mistaken for a safe copy.
    return bool(needle) and sum(p.count(needle) for p in original) == sum(p.count(needle) for p in safe) > 0


def directed(unit):
    """Also check the exact words as assembled, including a lead-in shared by lettered items."""
    return bool(suspect(unit.words) or len(unit.parts) > 1 and
                suspect(" ".join(text for _, text in unit.parts)))


def for_model(pages):
    """Drop whole units. Never stitch the words on either side of an omission into a new duty."""
    portions = _safe_ranges(pages)
    left, keep = set(portions), []
    for unit in reading.units(pages):
        if directed(unit) or not all(_clear(part, portions) for part in unit.parts):
            left.update(number for number, _ in unit.parts)
        else:
            keep.append(unit)
    return keep, sorted(left)
