"""Ephemeral matching features from the exact current proposition text."""

import re
from dataclasses import dataclass
from datetime import datetime

from caseorg_core.extraction.pdf import normalize_for_search
from caseorg_core.search.service import DASH_CLASS

from .link_literal_direction import LiteralAssertion, parse_assertion, retrieval_terms

REFERENCE = re.compile(
    rf"(?<!\w)(?<!{DASH_CLASS})[A-Z][A-Z0-9]{{0,23}}{DASH_CLASS}[0-9]{{2,24}}(?!\w|{DASH_CLASS})",
    re.I,
)
_CREDIT_TIME = r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::00)?(?:Z|[+-]\d{2}:\d{2})"
_CREDIT = re.compile(
    rf"Account (?P<account>[\w][\w .-]{{1,90}}) was first credited for (?:transfer )?"
    rf"(?P<reference>[A-Z][A-Z0-9]{{0,23}}-\d{{2,24}}) (?P<relation>before|by) (?P<deadline>{_CREDIT_TIME})\.?"
)
_EN_WORD = re.compile(r"[a-z][a-z0-9'-]{2,}")
_KO_WORD = re.compile(r"[가-힣]{2,}")
_KO_PARTICLES = (
    "에서는", "으로는", "에게는", "부터는", "까지는", "이라는", "라고",
    "에서", "으로", "에게", "부터", "까지", "보다", "처럼", "하고", "이며", "이나",
    "은", "는", "이", "가", "을", "를", "의", "에", "도", "만", "로", "와", "과",
)
_EN_STOP = frozenset("""
    about above after again against also among another around because been before being
    below between both could does doing done down during each either else ever every
    from further have having here hers herself himself into itself just least less
    like make made many might more most much must neither never none once only onto
    other ours ourselves over same shall should since some such than that their theirs
    them themselves then there these they this those through under until upon very
    were what when where whether which while whom whose will with within without would
    your yours yourself yourselves said told stated claimed alleged noted reported
    fact event matter case document record statement amount date time party parties
    plaintiff defendant respondent claimant applicant transfer payment
""".split())
_KO_STOP = frozenset("""
    그것 이것 저것 그때 그냥 그리고 다시 다음 대한 또한 모든 사실 아니 아직 오늘
    이미 저희 정말 지금 확인 해당 있다 없다 했다 하였다 되었다 됐다 위해 통해 따라
    대해 관련 경우 이후 이전 원고 피고 신청인 피신청인 당사자 말했 진술했 주장했
""".split())
_BARE_AMOUNT = re.compile(r"(?:[A-Z]{3})?[\d\s,.$€£₩:/-]+(?:[A-Z]{3}|원)?", re.I)


@dataclass(frozen=True)
class CreditAssertion:
    account: str
    reference: str
    relation: str
    deadline: datetime


@dataclass(frozen=True)
class MatchingTarget:
    references: frozenset[str]
    assertion: LiteralAssertion | None
    credit: CreditAssertion | None
    related_terms: tuple[str, tuple[str, ...]] | None
    general_terms: tuple[str, ...] = ()


def references(text: str) -> frozenset[str]:
    return frozenset(normalize_for_search(match[0]) for match in REFERENCE.finditer(text))


def _strip_korean_particle(token: str) -> str:
    for suffix in _KO_PARTICLES:
        if token.endswith(suffix) and len(token) - len(suffix) >= 2:
            return token[: -len(suffix)]
    return token


def extract_general_terms(text: str, *, exclude_refs: frozenset[str] = frozenset()) -> tuple[str, ...]:
    """Extract distinctive EN/KO content terms for general-language lexical & multi-passage matching."""
    stripped = text.strip()
    if not 1 <= len(stripped) <= 1000 or any(mark in stripped for mark in "?？"):
        return ()
    if _BARE_AMOUNT.fullmatch(stripped):
        return ()
    normalized = normalize_for_search(stripped)
    for ref in exclude_refs:
        normalized = normalized.replace(ref, " ")
    terms: list[str] = []
    seen: set[str] = set()
    for word in _EN_WORD.findall(normalized):
        clean = word.strip("'-")
        if len(clean) >= 4 and clean not in _EN_STOP and clean not in seen and not clean.isdigit():
            seen.add(clean)
            terms.append(clean)
    for word in _KO_WORD.findall(normalized):
        stem = _strip_korean_particle(word)
        if len(stem) >= 2 and stem not in _KO_STOP and stem not in seen:
            seen.add(stem)
            terms.append(stem)
    if len(terms) < 3:
        return ()
    if len(terms) > 12:
        # Keep the 12 most specific (longest) terms while preserving appearance order.
        top = set(sorted(terms, key=lambda t: (-len(t), terms.index(t)))[:12])
        terms = [t for t in terms if t in top]
    return tuple(terms)


def credit_assertion(text: str) -> CreditAssertion | None:
    match = _CREDIT.fullmatch(text.strip())
    if match is None:
        return None
    try:
        deadline = datetime.fromisoformat(match["deadline"])
    except ValueError:
        return None
    return CreditAssertion(match["account"], match["reference"], match["relation"], deadline)


def matching_target(text: str) -> MatchingTarget:
    refs = references(text)
    assertion = parse_assertion(text.strip())
    credit = credit_assertion(text) if assertion is None else None
    related = retrieval_terms(text, prepared=assertion) if assertion else None
    general = extract_general_terms(text, exclude_refs=refs)
    return MatchingTarget(refs, assertion, credit, related, general)
