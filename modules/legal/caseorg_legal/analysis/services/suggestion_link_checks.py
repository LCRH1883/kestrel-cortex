"""What might be wrong with a waiting evidence link: the checks that compare the fact with the words it rests on.

The comparing is done by rules the app already has: ``link_ai_direction_checks.objection`` (references, amounts,
addresses, people) and the date reader of the core checks. This module only turns their answers into sentences, and keeps
back an answer whose sentence would not be true: the rules may hold back a direction for a weak reason, but a warning must
be right. A rule that cannot tell gives no answer, and then nothing is said of it: not that it was compared, and not that
it was left out. Its answers about "on time" and about reported words are not used: measured, they were wrong too often or
found nothing (tests/fixtures/suggestion-checks/README.md).
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from datetime import date
from itertools import combinations

from caseorg_core.ai.services import date_wording, suggestion_dates
from caseorg_core.ai.services.suggestion_checks import WARNING, Result, Wording, found, nothing, plain_day
from caseorg_core.chats.models import ChatMessage
from caseorg_core.correspondence.models import CorrespondenceParticipant
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.models import SourceBlock

from . import link_ai_direction_checks as rules
from .language_switch import KOREAN, languages_of
from .link_email_statement import is_whole_text

REFERENCE = Wording("reference", 2, WARNING, "Different reference.",
                    "The reference number in these words is not the one in the fact.", "references")
AMOUNT = Wording("amount", 3, WARNING, "Different amount.",
                 "The amount in these words is not the one in the fact.", "amounts")
PLACE = Wording("place", 4, WARNING, "Different address.",
                "The unit or address in these words is not the one in the fact.", "places")
PERSON = Wording("person", 5, WARNING, "Maybe another person.",
                 "The fact is about {name}. These words were written by {writer}. Check that they are about the same person.")
DATE_DIFFERS = Wording("date_differs", 6, WARNING, "Different dates.",
                       "The fact says {fact}. These words say {words}. They may be about different things.", "dates")
QUESTION = Wording("question", 16, WARNING, "A question.",
                   "These words ask something. They do not say that it happened.")

CODES = tuple(w.code for w in (REFERENCE, AMOUNT, PLACE, PERSON, DATE_DIFFERS, QUESTION))
# (code, "en" or "ko"): not shown there until measured on a set by somebody who has not seen this code
# (tests/integration/qualify_suggestion_checks.py). A link in two languages needs both.
OFF: frozenset[tuple[str, str]] = frozenset({("amount", "ko"), ("place", "en")})

LIMIT = 200  # characters of a passage: they are not measured on longer ones
_COMPARED = ((REFERENCE, rules.references), (AMOUNT, rules.amounts), (PLACE, rules.places))
_OTHER_SCRIPT = re.compile(r"[\u0370-\u05ff\u0600-\u0eff\u3040-\u30ff\u4e00-\u9fff]")
_ASKS = re.compile(r"[?？][\s\"'”’)\]]*$")
# "..., right?" and "먹었는데?" say something.
_SAYS = re.compile(r"(?i),\s*(?:right|yes|no|yeah|ok(?:ay)?|correct|eh|huh|(?:is|was|did|does|do|has|have|had|are|were|ca|wo|could|would)n['’]t"
                   r"\s\w+)\s*[?？]|(?:는데|거든|잖아|잖아요|거든요|는데요)\s*[?？]")
_SHORT = {"en": 4, "ko": 2}  # words of a greeting before the question
_YOUR = re.compile(r"(?i)\byou(?:r|rs|rself)?\b|(?<![가-힣])(?:너|네|니|너희|자네|그쪽|본인)(?:가|는|의|도|를|한테|에게)?(?![가-힣])")
_HE_OR_SHE = re.compile(r"(?i)\b(?:he|she|him|her|his|hers|they|them|their|theirs)\b|(?<![가-힣])(?:걔|그\s?(?:사람|분|양반|친구|녀석|남자|여자|녀)|그(?=[는가의를] ))")
_NOT_NAMES = frozenset("a an no both there nobody no-one none all any each every some many most several few one two three it its this that "
                       "these those my our your his her their when after before during on in at by for from to only neither either".split())
# Words of three letters that begin like a family name.
_ROLES = frozenset("임대인 임차인 고소인 피고인 신청인 의뢰인 변호사 조합원 공무원 이사장 사무장 원고인 채권자 채무자 노동자 이용자 사용자 임직원 "
                   "고객사 시공사 도급인 수급인 양수인 양도인 매도인 매수인 상대방 관리인 대리인 보증인 증인은 강아지 자동차 보증금 계약서 주택은".split())
# "오빠가 보냈어", "사장님이": the fact's person may be meant.
_KNOWN_AS = re.compile(r"오빠|언니|누나|(?<![가-힣])형(?:이|은|한테|님)?(?![가-힣])|엄마|아빠|어머니|아버지|이모|삼촌|고모|할머니|할아버지|남편|아내|"
                       r"(?:사장|팀장|과장|부장|대표|원장|관장|선생|점주|판매자|기사|고객|손님)님|집주인|임대인|임차인|세입자")
_FAMILY_NAMES = ("김이박최정강조윤장임한오서신권황안송전홍유고문양손배백허남심노하곽성차주우구민류나진지엄채원천방공현함변염여추도소석선설"
                 "마길연위표명기반라왕금옥육인맹제모탁국어은편용예봉경사부가복태목형피두감음빈동온호범좌팽승간상시갈단견당")
_SENTENCES = re.compile(r"(?<=[.!?。！？])\s+|\n+")
_HAS_NAME = re.compile(r"[^\W\d_]{2}")  # a telephone number does not say who wrote it


def read(fact: str, passage: str, writer: str = "") -> list[Result]:
    """Every answer of the rules, also where a check is off: for measuring them. ``writer``: the known sender of a chat
    message or an email, else ""."""
    fact, passage, writer = fact.strip(), passage.strip(), writer.strip()
    if not fact or not passage or len(passage) > LIMIT or _OTHER_SCRIPT.search(fact + passage):
        return []
    results = []
    reason = rules.objection(fact, passage, writer)
    by_reason = {w.code: w for w in (REFERENCE, AMOUNT, PLACE)}
    if reason == AMOUNT.code and _worked_out(fact, passage):
        pass
    elif reason in by_reason:
        results.append(found(by_reason[reason]))
    elif reason == "person" and (name := _somebody_else(fact, passage, writer)):
        results.append(found(PERSON, name=name, writer=writer))
    if reason not in (REFERENCE.code, AMOUNT.code, PLACE.code):
        results += [nothing(wording) for wording, values in _COMPARED if values(fact) and values(passage)]
    results += _dates(fact, passage)
    if _only_asks(passage):
        results.append(found(QUESTION))
    return results


def checks(fact: str, passage: str, writer: str = "") -> list[Result]:
    """The answers of the checks that are on for the languages of the fact and the passage."""
    languages = languages_of(fact, passage)
    if all((code, language) in OFF for code in CODES for language in languages):
        return []
    return [r for r in read(fact, passage, writer) if not any((r.wording.code, language) in OFF for language in languages)]


def _somebody_else(fact: str, passage: str, writer: str) -> str:
    """The person or company the fact is about, when it is certain that it is one and nothing here points to it."""
    name = rules.subject(fact)
    if not name or not _HAS_NAME.search(writer) or _YOUR.search(passage) or _HE_OR_SHE.search(passage):
        return ""
    if KOREAN.search(name):
        # "배유경은 딸" is still 배유경. Companies and things cannot be told apart, so only a full name counts.
        first, *others = name.split()
        name = re.sub(r"^([가-힣]{3})(?:은|는|이|가)$", r"\1", first)
        if others and name == first:  # "여행사 물결투어"
            return ""
        if not re.fullmatch(r"[가-힣]{3}", name) or name[0] not in _FAMILY_NAMES or name in _ROLES or not fact.startswith(name):
            return ""
        here = f"{writer} {passage}"
        called = {name[1:], name[:2]} if name.endswith("이") else {name[1:]}  # "도윤이" may be 도윤
        return "" if _KNOWN_AS.search(passage) or any(short in here for short in called) else name
    first, *others = name.replace(".", "").split()
    if first.casefold() in _NOT_NAMES or not others:
        return ""
    return name


def _worked_out(fact: str, passage: str) -> bool:
    """The amount of the fact is the sum of two in the words, or the difference between them."""
    told, wanted = rules.amounts(passage), rules.amounts(fact)
    return any(abs(a - b) in wanted or a + b in wanted for a, b in combinations(told, 2))


def _only_asks(passage: str) -> bool:
    """The words end in a question, and before it there is no more than a greeting."""
    if not _ASKS.search(passage) or _SAYS.search(passage[-40:]):
        return False
    short = _SHORT[suggestion_dates.language(passage)]
    return all(_ASKS.search(s) or len(s.split()) <= short for s in filter(None, _SENTENCES.split(passage)))


def _full_days(text: str) -> list[date] | None:
    """The days written with their year. None when a date in the text can be read in two ways."""
    days = date_wording.read(date_wording.plain(text), date.today(), suggestion_dates.language(text) == "ko").days
    if any(not d.sure or len(d.readings) != 1 for d in days):
        return None
    return [date(*reading) for d in days for reading in d.readings if reading[0]]


def _dates(fact: str, passage: str) -> list[Result]:
    wanted, told = _full_days(fact), _full_days(passage)
    if not wanted or not told:
        return []
    says = {suggestion_dates.compare(day, passage)[0] for day in wanted}
    if suggestion_dates.GIVEN in says:
        return [nothing(DATE_DIFFERS)]
    if says != {suggestion_dates.ABSENT}:
        return []
    return [found(DATE_DIFFERS, fact=plain_day(wanted[0]), words=plain_day(told[0]))]


# ------------------------------------------------------------------ who wrote the words


def writers(anchors: Iterable) -> dict[int, str]:
    """Anchor -> the sender, for whole chat messages and whole sentences of an email's own text. A fixed number of
    queries. Others are left out: nothing is said of a writer the file does not name."""
    chats, emails = {}, defaultdict(list)
    for anchor in anchors:
        if anchor.version.kind == DocumentVersion.Kind.CHAT and len(anchor.segments) == 1:
            chats[anchor.pk] = anchor
        elif anchor.version.kind == DocumentVersion.Kind.EMAIL and anchor.run_id:
            emails[anchor.version_id].append(anchor)
    return _of_chats(chats) | _of_emails(emails)


def _of_chats(chats: dict) -> dict[int, str]:
    if not chats:
        return {}
    messages = {(run, block): (body, sender) for run, block, body, sender in ChatMessage.objects.filter(
        run_id__in={a.run_id for a in chats.values()}, block_id__in={a.segments[0].get("block_id") for a in chats.values()},
        kind=ChatMessage.Kind.TEXT, edited=False).values_list("run_id", "block_id", "body_text", "sender")}
    out = {}
    for pk, anchor in chats.items():
        body, sender = messages.get((anchor.run_id, anchor.segments[0].get("block_id")), (None, ""))
        if sender and body == anchor.quote:
            out[pk] = sender
    return out


def _of_emails(emails: dict) -> dict[int, str]:
    if not emails:
        return {}
    senders, sections = defaultdict(list), defaultdict(list)
    for version, name in CorrespondenceParticipant.objects.filter(
            role=CorrespondenceParticipant.Role.FROM, correspondence__email__native_version__in=emails,
    ).values_list("correspondence__email__native_version_id", "display_name"):
        senders[version].append(name)
    for run, kind, text in SourceBlock.objects.filter(
            run_id__in={a.run_id for found_here in emails.values() for a in found_here}, page__isnull=True,
    ).values_list("run_id", "block_type", "text"):
        sections[run].append((kind, text))
    out = {}
    for version, anchors in emails.items():
        if len(senders[version]) != 1 or not senders[version][0]:
            continue
        for anchor in anchors:
            holding = [(kind, text) for kind, text in sections[anchor.run_id] if anchor.quote in text]
            # Quoted or forwarded words belong to somebody else.
            if len(holding) == 1 and holding[0][0] == "body" and is_whole_text(holding[0][1], anchor.quote):
                out[anchor.pk] = senders[version][0]
    return out
