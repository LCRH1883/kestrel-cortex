"""One bounded second search from permitted English or Korean record text.

An object, quoted label or reference from a matching record may identify a
record with no words from the claim. A shared term only retrieves a candidate.
"""

import re

from django.db.models import Case, IntegerField, Q, Value, When

from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_core.extraction.pdf import normalize_for_search

from .language_switch import KOREAN
from .link_combination_cover import covers, share
from .link_combination_sources import DOCUMENT_KINDS, MAX_HOPS, _messages, _NOTES
from .link_combination_values import people
from .link_combination_windows import _fits
from .link_literal_direction import instruction_content

_OBJECT = re.compile(r"(?<![가-힣])([가-힣]{2,10}?)(?:을|를|으로|에게|에서는|에서|의|에는|이|가|은|는)(?![가-힣])")
_QUOTED = re.compile(r"[‘“「'\"]([가-힣0-9A-Za-z ]{2,24})[’”」'\"]")
_CODE = re.compile(r"(?<![\w-])(?:[A-Za-z가-힣]{1,6}-?\d{1,8}|\d{2,8}(?:번|호)(?!째))")
_UNIT = re.compile(r"\b(?:Studio|Room|Unit|Suite|Lot|Building|Warehouse|Platform) [A-Z]\b")
# A name given after a topic, as in "숙소는 은하 여관이었다".
_NAMED = re.compile(r"[은는]\s+([가-힣]{2,8}(?:\s+[가-힣]{2,8})?)(?:이었다|입니다|였다|이다)(?![가-힣])")
_SKIP = set("오늘 어제 다음 당일 이후 이전 사람 시간 날짜 기록 번호 담당자 해당 내용 확인 경우 이후 기한 처리 처음 마지막 사실 당사자".split())
_MAX_TERMS = 12
_MAX_RUNS = 6


def keys(text):
    """Keep the strongest terms first. Bound both query size and follow-up reads."""
    words = [*_CODE.findall(text), *_QUOTED.findall(text), *_OBJECT.findall(text)]
    return tuple(dict.fromkeys(w for w in words if w not in _SKIP and w.strip() == w))


def _document(turn):
    if not turn.source or not turn.text or turn.reply_to is not None:
        return False
    return turn.source.run.version.kind not in (DocumentVersion.Kind.CHAT, DocumentVersion.Kind.EMAIL)


def _terms(text):
    """Keep new search terms separate from the clues used in confidence checks."""
    for key in keys(text):
        if not _CODE.fullmatch(key) or _matches(key, text):
            yield key
    yield from _UNIT.findall(text)
    yield from _NAMED.findall(text)
    for name in sorted(people(text)):
        if " " in name and len(name) <= 40 and not name.startswith(("The ", "This ", "That ")):
            yield name


def _exact(key):
    # These terms can have Korean particles after them. Reject longer Latin
    # identifiers before applying the database's limit on follow-up documents.
    return bool(_CODE.fullmatch(key) or re.search("[a-zA-Z]", key))


def _pattern(key):
    return rf"(?<![\w-]){re.escape(normalize_for_search(key))}(?![a-z0-9_-])"


def _matches(key, text):
    if _exact(key):
        return bool(re.search(_pattern(key), normalize_for_search(text)))
    return key in text


def _strength(key):
    return 3 if _CODE.fullmatch(key) else 2 if len(key) >= 3 else 1


def focused_pairs(fact, turns):
    """Recover a pair crowded out by generic matches in a large Korean case.

    Only use already permitted passages. A label repeated in three records
    does not select which two belong together. Never split a conversation.
    """
    if not re.search("[가-힣]", fact.text):
        return []
    codes = {code for code in _CODE.findall(fact.text) if _matches(code, fact.text)}
    # Topic particles 은/는 can also end a verb. Only recover such a subject
    # at the start of the claim, and check its full form in both records.
    topic = re.match(r"([가-힣]{3,10})[은는](?=\s)", fact.text)
    subjects = {need.label for need in fact.needs if need.kind == "word"
                and (not need.event or (topic and need.label == topic[1]))
                and re.fullmatch("[가-힣]{3,10}", need.label) and need.label not in _SKIP}
    if not (codes or subjects):
        return []
    by_key = {}
    held = {}
    for turn in turns:
        if not _document(turn) or turn.source.run.version.kind == DocumentVersion.Kind.MAILBOX:
            continue
        found = covers(fact.needs, turn)
        labels = {need.label for need in found if need.label in subjects and re.search(
            rf"(?<!\w){need.label}(?:에서|으로|에게|까지|부터|에|이|가|도|은|는|을|를|의)?(?!\w)", turn.text
        )}
        labels.update(code for code in codes if _matches(code, turn.text))
        if labels:
            held[turn] = found
            for key in sorted(labels):
                by_key.setdefault(key, []).append(turn)

    ranked = {}
    for key, pair in by_key.items():
        if len(pair) != 2:
            continue
        a, b = pair
        if a.source.run.pk == b.source.run.pk or a.text == b.text or len(_fits(pair)) != 2:
            continue
        coverage = held[a] | held[b]
        if key not in codes and len(coverage) < 2:
            continue
        ranked[tuple(pair)] = max(ranked.get(tuple(pair), ()), (key in codes, share(coverage, fact.needs)))
    return sorted(ranked, key=ranked.get, reverse=True)


def _anchors(fact, turns, supplement):
    ranked = []
    strongest = 0.0
    for turn in turns:
        if not _document(turn):
            continue
        matched = covers(fact.needs, turn)
        if not matched:
            continue
        weight = share(matched, fact.needs)
        strongest = max(strongest, weight)
        for key in _terms(turn.text):
            if _matches(key, fact.text):
                continue
            # An existing group already covers part of this claim. In that
            # case use only explicit labels, objects and specific terms.
            if supplement and _strength(key) == 1 and not re.search(
                rf"(?<![가-힣]){re.escape(key)}[을를](?![가-힣])", turn.text
            ):
                continue
            ranked.append((weight, _strength(key), key, turn))
    seeds = {}
    for weight, strength, key, turn in sorted(ranked, key=lambda item: item[:2], reverse=True):
        if supplement and weight < strongest and strength < 3:
            continue
        # Case and spacing variants of one label use one slot.
        seeds.setdefault(normalize_for_search(key) if _exact(key) else key, turn)
        if len(seeds) == _MAX_TERMS:
            break
    return seeds


def bridge(fact, turns, current, excluded, permitted_blocks, *, supplement=False):
    """Return pairs only between independent documents. Recheck every candidate's permissions."""
    seeds = _anchors(fact, turns, supplement)
    if not seeds:
        return []
    runs = set(current.values())
    if len(runs) < 2:
        return []
    query = Q()
    score = Value(0)
    for key, seed in seeds.items():
        # Another document can be both a starting point for one term and
        # the destination for another. Exclude the source per term only.
        match = Q(search_text__contains=normalize_for_search(key)) & ~Q(run_id=seed.source.run.pk)
        if _exact(key):
            match &= Q(search_text__regex=_pattern(key))
        query |= match
        score += Case(When(match, then=Value(_strength(key))), default=Value(0), output_field=IntegerField())
    hits = (SourceBlock.objects.filter(query, run_id__in=runs)
            .exclude(block_type__in=_NOTES).exclude(run__version__evidence_item__label__in=excluded)
            .exclude(run__version__kind__in=(DocumentVersion.Kind.EMAIL, DocumentVersion.Kind.CHAT))
            .order_by(-score, "run_id", "order").values_list("run_id", "order")[:MAX_HOPS])
    orders = {}
    for pk, position in hits:
        if pk in orders or len(orders) < _MAX_RUNS:
            orders.setdefault(pk, []).append(position)
    pairs = {}
    for run in ExtractionRun.objects.filter(pk__in=orders).select_related("version__evidence_item").order_by("pk"):
        for other in _messages(run, orders[run.pk], permitted_blocks):
            if not _document(other) or instruction_content(other.text):
                continue
            for key, seed in seeds.items():
                if run.pk == seed.source.run.pk or seed.text == other.text or not _matches(key, other.text):
                    continue
                pair = (seed, other)
                if len(_fits(list(pair))) == 2:
                    pairs[pair] = pairs.get(pair, 0) + _strength(key)
    return sorted(pairs, key=pairs.get, reverse=True)[:3]


def complementary_pair(fact, windows, translated):
    """Pair a translated hit with a stronger Korean subject from an earlier result.

    All candidates have already passed the scope and policy filters. Never
    separate a conversation, displace a result or extend a search recursively.
    """
    if not KOREAN.search(fact.text):
        return None
    # A final predicate can identify the destination ("...은 도서관이었다").
    # Use whole words here so a shared two-syllable prefix cannot win.
    ending = re.search(r"(?<![가-힣])([가-힣]{2,10}?)(?:이었다|였다|이다|입니다|이었습니다)[.!?]?$", fact.text)
    terms = {n.label for n in fact.needs if n.kind == "word" and n.label not in _SKIP
             and re.fullmatch("[가-힣]{2,10}", n.label)}
    if ending and ending[1] not in _SKIP:
        terms.discard(ending[0].rstrip(".!?"))
        terms.add(ending[1])
    if not terms:
        return None
    pattern = re.compile(r"(?<![가-힣])(" + "|".join(sorted(terms, key=len, reverse=True))
                         + r")(?:에서|으로|에게|까지|부터|에|이|가|도|은|는|을|를|의|이었다|였다|이다|입니다|이었습니다)?(?![가-힣])")

    def weight(turn):
        words = set(pattern.findall(turn.text))
        return len(words) + (2 if ending and ending[1] in words else 0)

    def eligible(turn):
        return _document(turn) and turn.source.run.version.kind in DOCUMENT_KINDS

    alternatives = [t for group in windows for t in group if eligible(t) and KOREAN.search(t.text)]
    if not alternatives:
        return None
    other = max(alternatives, key=weight)
    if weight(other) < 2:
        return None
    for pair in translated:
        if not all(eligible(t) for t in pair) or sum(bool(KOREAN.search(t.text)) for t in pair) != 1:
            continue
        original, english = sorted(pair, key=lambda t: not KOREAN.search(t.text))
        if weight(other) <= weight(original):
            continue
        a, b = english.source.run.version, other.source.run.version
        if (a.evidence_item_id == b.evidence_item_id or a.blob_id == b.blob_id
                or len(_fits([english, other])) != 2):
            continue
        if not any({english.source, other.source} <= {t.source for t in group} for group in windows):
            return tuple(sorted((english, other), key=lambda t: t.source.run.pk))
    return None
