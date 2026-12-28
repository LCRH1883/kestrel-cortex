"""Conservative text matching when a selected proposition has no reference."""

import re

from django.contrib.postgres.search import SearchQuery, SearchVectorExact, SearchVectorField
from django.db.models import F, Func, Q

from caseorg_core.extraction.pdf import normalize_for_search

RULE = "selected-claim-text-v1"
_MAX_TARGET = 160
_MAX_BLOCK = 64_000
_SENTENCE_END = re.compile(r"(?<=[.!?。！？])(?=\s|$)|\n[^\S\n]*\n")
_WORD = re.compile(r"[A-Za-z]+|[가-힣]+")
_HANGUL = re.compile(r"[가-힣]")
_COMMON = frozenset("""
    a an and are as at be been before by can could did do does for from had has have
    he her here him his i in is it its may might more must no not of on or our said
    she so some than that the their them then there these they this to too up us was
    we were what when where which who will with would you your
    affirm agree alleged alleges arrived confirm confirmed deny denied delivered
    event fact happened noted occurred paid received report reported sent statement
    그 그것 그때 그냥 그리고 네 다시 다음 대한 또한 모든 문제가 사실 아니 아직 오늘
    이것 이미 저희 정말 지금 확인 해당
""".split())
_VAGUE_START = re.compile(
    r"^(?:i|we|he|she|they|it|this|that|you)\b|"
    r"^(?:그것|이것|저것|그게|이게|저게|그분|이분|저분|제가|저는|나는|우리는|우리|당신)\S*(?:\s|$)"
)


def _assertion_text(text: str) -> str:
    return normalize_for_search(text).removesuffix(".").removesuffix("。").rstrip()


def needle(text: str) -> str | None:
    """Return one indexable literal for a single, sufficiently specific statement."""
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= _MAX_TARGET:
        return None
    literal = _assertion_text(text)
    if _SENTENCE_END.search(literal) or any(mark in literal for mark in "?!！？\n"):
        return None
    if (not literal or not literal[0].isalnum() or _VAGUE_START.search(literal)
            or not (literal[-1].isalnum() or literal[-1] in '"”’」』')):
        return None
    words = _WORD.findall(literal)
    distinct = set(words) - _COMMON
    hangul = _HANGUL.findall(literal)
    if hangul:
        specific = len(words) >= 4 and len(distinct) >= 3 and len(hangul) >= 12
    else:
        specific = len(literal) >= 22 and len(words) >= 5 and sum(len(word) >= 4 for word in distinct) >= 3
    return literal if specific else None


def needles(text: str, *, prepared=None) -> tuple[str, ...]:
    """Return the statement and recognized explicit counterparts for indexed lookup."""
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= _MAX_TARGET:
        return ()
    from .link_literal_direction import literal_counterparts

    variants = literal_counterparts(text, prepared=prepared)
    base = _assertion_text(text) if variants else needle(text)
    return tuple(dict.fromkeys((base, *map(_assertion_text, variants)))) if base else ()


def query(cues: tuple[str, ...]) -> Q:
    """Use the existing simple-config GIN expression and preserve correlated table aliases."""
    if not cues:
        return Q(pk__in=[])
    vector = Func(
        F("search_text"), template="to_tsvector('simple'::regconfig, %(expressions)s)",
        output_field=SearchVectorField(),
    )
    alternatives = SearchQuery(cues[0], config="simple")
    for cue in cues[1:]:
        alternatives |= SearchQuery(cue, config="simple")
    return Q(SearchVectorExact(vector, alternatives))


def passages(text: str, cues: tuple[str, ...] | str):
    """Yield original offsets when only one complete statement matches."""
    if isinstance(cues, str):
        cues = (cues,) if cues else ()
    if not cues or len(text) > _MAX_BLOCK:
        return
    normalized = normalize_for_search(text)
    if not any(cue in normalized for cue in cues):
        return
    spans = _spans(text, cues)
    first = next(spans, None)
    if first is not None and next(spans, None) is None:
        yield first


def _spans(text: str, cues: tuple[str, ...]):
    start = 0
    for boundary in _SENTENCE_END.finditer(text):
        yield from _matched_span(text, start, boundary.start(), cues)
        start = boundary.end()
    yield from _matched_span(text, start, len(text), cues)


def _matched_span(text: str, start: int, end: int, cues: tuple[str, ...]):
    passage = text[start:end]
    trimmed = passage.strip()
    if _assertion_text(trimmed) not in cues:
        return
    start += len(passage) - len(passage.lstrip())
    line_start = text.rfind("\n", 0, start) + 1
    prefix = text[:start]
    if (text[line_start:start].lstrip().startswith(">")
            or prefix.count('"') % 2 or prefix.rfind("“") > prefix.rfind("”")):
        return
    yield start, start + len(trimmed)
