"""Clipped record wording in reports and minutes: "Seen 26.03.2025.", "4/14 철근 12톤 반입.", "Pour planned 8 August: supplier
failed to deliver." Rules only, on top of ``timeline_occurrence`` and ``timeline_missed``, in the languages switched on for
``timeline_states``."""

import re

from . import (
    timeline_missed as missed, timeline_more_dates as more, timeline_occurrence as occurrence, timeline_states_ko as korean,
)
from .timeline_occurrence import EVENT, NOTHING, STATEMENT

# "is due to present on Friday", "was due to start": a plan, not a cause.
_DUE_TO_DO = re.compile(r"\b(?:is|are|was|were|be|been)\s+(?:due|meant|supposed)\s+to\s+(?!(?:the|a|an|my|our|his|her|their|its|your|this|that)\b)[a-z]+\b(?!\s+(?:in|of|from)\b)", re.I)
_COVER = re.compile(r"\b(?:guarantee|warranty|cover(?:age)?|policy|insurance|licen[cs]e|permit|term)\b[^.;]{0,40}\b(?:running|runs|ran|valid|lasting|lasts|extending|from)\b"
                    r"|\b(?:runs?|running)\s+from\b|보증\s*기간|유효\s*기간|하자\s*보수\s*기간|임기는", re.I)
_AHEAD = re.compile(
    r"\b(?:next|planned|scheduled|booked|due|proposed|target|forecast|expected|tbc|tba|pending|action|deadline|expires?|expiry|to\s+(?:be|do)|by)\b|"
    r"예정|계획|차기|다음|기한|마감|까지|목표|할\s*것|바람|요망|만료|유효|참조|기준|번호|제출\s*요|필요", re.I)
_DONE_EN = re.compile(r"\b[a-z]{3,}(?:ed|en|wn|nt)\b", re.I)
_SHORT_NOTE = re.compile(r"\W*(?:seen|met|paid|sent|left|fixed|closed|opened|tested|cleaned|moved|admitted|reviewed|examined)\b", re.I)
_LAST_DAY = re.compile(r"\b(?:last|final|closing|latest)\s+(?:day|date)\s+(?:for|to|on\s+which)\b|\bcut-?off\s+(?:date|is)\b", re.I)
_HAPPENING = re.compile(r"\b(?:damage|leak|fire|flood(?:ing)?|theft|break-?in|accident|collision|outage|injury|fall|spill|visit|inspection|meeting|call|delivery|complaint|incident)\b", re.I)
_ANY_VERB = re.compile(r"\b(?:is|are|am|was|were|be|has|have|had|do|does|did|will|can|could|would|should|not|no|please)\b|['’](?:s|ll|re|ve|m)\b|n['’]t\b", re.I)
_VERBAL_KO = re.compile(
    r"(?:반입|반출|방문|면담|점검|설치|교체|수리|철거|접수|발송|수령|지급|납부|입금|송금|완료|개최|통화|협의|회의|착공|준공|시공|타설|진료|수술|입원|퇴원|검사|"
    r"촬영|조사|측정|확인|발견|발생|신고|출동|체결|서명|해지|통보|승인|의결|가결|부결|선임|사임|퇴사|입사|이사|입주|퇴거|인도|인수|배송|도착|파손|고장|누수|"
    r"화재|사고|충돌|추락|부상|정전|침수|작동|가동|재개|중단|복구|보수|청소|교육|훈련|상담|심사|선고|제출|작성|호소|처방|봉합|결과|실시|진행|종료|시작|출석|참석|유입|파열|부임|취임|채용|위촉|임명|전보|퇴임|반출|선적|출고|입고|출하|회수|교부|휴관|재개관|폐쇄)"
    r"(?:함|됨|하였음|되었음|했음|됐음|받음|결과)?")
_NEG = re.compile(r"없|않|못|(?<![가-힣])미(?!끄|팅|리|터|용|술|국|세)[가-힣]{2}|불참|취소|연기|보류|안\s")

# ------------------------------------------------------------------ expected and not done

_PLANNED_EN = re.compile(r"\b(?:planned|scheduled|booked|due|arranged|expected|set)\s+(?:for\s+|on\s+)?(?:the\s+)?(?:\w+day,?\s+)?$", re.I)
_FAILED_EN = re.compile(
    r"^\W*(?:\([^)]*\)\W*)?(?:at\s+[\d:.apm ]+\W*)?(?:(?:but|and)\s+)?(?:[\w'’-]+\s+){0,4}?(?P<how>failed\s+to|did\s*(?:not|n['’]t)|didnt|no[- ]?show|never|nobody|no\s+(?:one|\w+)\s+(?:came|arrived|attended|appeared|received|delivered)|"
    r"was\s*(?:not|n['’]t)|wasnt|absent|not\s+(?:delivered|received|paid|attended|held|carried\s+out|done|completed|collected|made|performed))\b(?P<rest>[^.;]*)", re.I)
_PLANNED_WORD = re.compile(r"\b(?:planned|scheduled|booked|due|arranged|expected)\b(?!\s+to\b)", re.I)
_FAILED_LATER = re.compile(r"[,;:–-]\s*(?:but\s+)?(?:\w+\s+)?(?:did\s*(?:not|n['’]t)|failed\s+to|never)\s+(?:arrive|appear|attend|show|come|turn\s+up|take\s+place|go\s+ahead|deliver|pay|happen|came|arrived|showed)\b", re.I)
_NONE_CAME = re.compile(r"\b(?:(?P<nobody>nobody|no\s*-?one)|no\s+(?!reply|answer|response|word|news)\w+(?:\s+\w+)?)\s+(?:turned\s+up|showed\s+up|attended|appeared|came\b(?!\s+(?:back|in\s+for)))", re.I)
_PROMISED = re.compile(r"\b(?:said|booked|ordered|supposed|expected|waited|arranged|due|promised|agreed|meant|scheduled|confirmed)\b", re.I)
# The next sentence says that it did not happen: "he was supposed to come friday. no show"
_THEN_NOT = re.compile(r"[.!?…]+\s+(?:(?:but|and|he|she|they|it|nobody|no\s*-?one|again)\s+){0,2}?(?:never\s+(?:came|showed|turned|arrived|appeared|did)|(?:did\s*n['’]?t|did\s+not|didnt)\s+(?:come|show|turn|attend|arrive|appear)|no[- ]?show|(?:nobody|no\s*-?one)\s+(?:came|showed|turned))[^.!?]{0,25}[.!?]*$", re.I)
_THEN_NOT_KO = re.compile(r"[.!?…]+\s+(?:근데\s*|그런데\s*|결국\s*|끝내\s*)*(?:안\s*(?:왔|옴|오[셨심])|오지\s*않|나타나지\s*않|노쇼|불참)[^.!?]{0,15}[.!?]*$")
_CLEFT_KO = re.compile(r"(?P<verb>[가-힣])\s*(?:것|건|날|때|시점)(?:은|는|이|가)?\s*(?:바로\s*)?$")
_IS_THAT_DAY_KO = re.compile(r"^\s*(?:\([^)]*\)\s*)?(?:이|입니다|이에요|예요|임|의\s*일|경|쯤|무렵|오전|오후|밤|새벽)")
_NOTE_END_KO = re.compile(rf"^\s*(?:부로|부|에|경|자로)?\s*(?:\S+\s+){{0,9}}?(?:\S*?)(?:{_VERBAL_KO.pattern})(?:\s*\([^)]*\))?\W*$")
_MISSED_KO = re.compile(r"(?:미도착|미납|미입금|미지급|미출석|미참석|불참|불출석|미배송|미납품|노쇼|결석|결근|무단\s*(?:결근|불참)|미입고|미수거|미실시|미방문|미이행|미진행|미개최|오지\s*않음|참석하지\s*않|출석하지\s*않|나타나지\s*않|나오지\s*않|도착하지\s*않|(?:안|못)\s*(?:왔|옴|오[심셨]|나옴|나오[심셨]|들어왔|나왔|나타났|받음|받았))")
_EXPECTED_KO = re.compile(r"예정|하기로|기로\s*(?:한|했|하였|되어)|약속|예약|일이었|일인데|잡힌|잡혀|출석해야|월급날|지급일|납부일|배송일|기일|잡았|기다[렸리]|소개팅|과외|레슨|수업|상담|면접|정기\s")
_KIND_KO = ((missed.PAYMENT, re.compile(r"미납|미입금|미지급|월급|급여|임금|월세|대금|잔금|할부금|입금|양육비|이자")),
            (missed.DELIVERY, re.compile(r"미배송|미납품|미입고|미수거|미실시|미방문|미이행|미진행|미개최|미도착|도착하지|배송|택배|납품|자재|레미콘|물건|제품|입고")))
_UNSURE_KO = re.compile(r"아직|현재|기준|까지|않으면|못하면|경우|겠|예정이나|예정임|[?？]|이후|부터")
_REPLY_KO = re.compile(r"연락(?!\s*(?:없이|두절))|답변|회신|답장|전화")


_THEN_ASKS_KO = re.compile(r"(?:는데요?|은데요?|던데요?|(?:습니다|어요|아요|에요|해요|예요|데요|네요|거든요|나요(?=\s+지금))|(?<=[있렸했됐왔])으니(?=\s)|(?<=[가-힣])(?=[;~ㅠㅜㅋㅎ!]))(?P<stop>[.~!;,ㅠㅜㅋㅎ?]*)\s+")
_THEN_ASKS_EN = re.compile(r"[,.;!]\s+(?=(?:so\s+|and\s+)?(?:can|could|would|will|did|do|does|is|are|was|when|where|what|why|how|who|please|have)\b)|\s+(?:and|so|but)\s+(?=(?:can|could|would|will|did|do|does|when|where|what|why|how)\s+(?:you|we|i|the|it|they)\b)", re.I)
_ASKING_KO = re.compile(r"[?？]|(?:주세요|주십시오|바랍니다|부탁\S*|나요|까요|가요|지요|는지)\W*$")
_NOT_A_DENIAL = (("못 쓰게", "완파되게"), ("못쓰게", "부서지"), ("안 좋", "나 쁘"))
_NOT_A_DENIAL_EN = ((" with no ", " with my "), (" no.)", " nr.)"))
_SAID_THAT_KO = re.compile(r"다는\s*(?:뜻|의사|취지|말씀?|내용|입장|통보|통지|연락|의견)")
_NOBODY_KO = re.compile(r"(?:아무도|한\s*(?:명|사람)도|누구도)\s*(?:[가-힣]+\s+)?(?:접속|참석|출석|참여|오|나오|나타나|입장)(?:하)?지\s*(?:도\s*)?(?:않|못)")
_MEETS_KO = re.compile(r"(?:회의|총회|면담|미팅|상담|재판|조정|교육|수업|점검|행사|심문|모임|기일|협의)(?:에|에는|에서)")
_NOT_HELD_KO = re.compile(r"(?:열리지|개최되지|개최하지|진행되지|이루어지지|성사되지|실시되지)\s*(?:않|못)|무산")
_HEAD_KO = re.compile(r"(?:방문|점검|검사|사고|발생|조사|접수|진료|측정|촬영|면담|실사)\s*(?:일자|일시|일)\s*[:：]\s*$")
_LIMIT_KO = ((re.compile(r"^\s*(?:이|가)?\s*(?:되기|오기)\s*(?:한참\s*)?전"), "before"), (re.compile(r"^\s*(?:이|을)?\s*(?:지난|지나고|넘은|넘긴)\s*(?:뒤|후|다음|이후|나서)"), "after"),
             (re.compile(r"^\s*(?:이|을)\s*(?:지나서|넘겨서)"), "after"))


def _nominal(rest):
    """A verb made into a noun at the end of a chat line or a minute: "도둑맞음", "부르심"."""
    last = re.search(r"([가-힣])([가-힣])[\W\sㅋㅎㅠㅜ]*$", re.split(r"[.!?~]+\s", rest)[0])
    return bool(last and (ord(last[2]) - 0xAC00) % 28 == 16 and last[2] not in "임름람점험침감담금염품림힘" and last[1] + last[2] not in ("있음", "없음", "아님", "다음", "처음", "마음", "모임", "웃음"))


def joined(clauses, text):
    """The sentences of a block. One that names a plan is kept with a short next one that says it did not happen."""
    rows = list(clauses)
    at = 0
    while at < len(rows):
        start, end, part = rows[at]
        if at + 1 < len(rows) and more.on(part):
            both = text[start:rows[at + 1][1]]
            planned, then = (_EXPECTED_KO, _THEN_NOT_KO) if occurrence.korean(part) else (_PROMISED, _THEN_NOT)
            if "\n" not in both and len(both) <= 500 and planned.search(part) and then.search(both[len(part) - 1:]):
                yield start, rows[at + 1][1], both
                at += 2
                continue
        yield start, end, part
        at += 1


def separate(passage, end, start, *, verb=True):
    """``timeline_occurrence.separate``, and two clauses that each begin with their day: "... on May 3, and on May 6 I ..."."""
    if occurrence.separate(passage, end, start, verb=verb):
        return True
    if not more.on(passage) or occurrence.korean(passage):
        return False
    return bool(re.fullmatch(r"\s*[,;]?\s*(?:and|then|;|,|but)?\s*(?:then\s+)?(?:again\s+)?(?:on|in|by)\s+(?:the\s+)?", passage[end:start], re.I)
                and occurrence.PAST_EN.search(passage[:end]) and occurrence.PAST_EN.search(passage[start:]))


def is_note(rest):
    """True for the few words left beside a date in a record: "Seen", "납부 완료"."""
    return more.on(rest) and bool(_SHORT_NOTE.match(rest) or (_VERBAL_KO.search(rest) and not _AHEAD.search(rest) and not _NEG.search(rest)))


def stated(passage, last):
    """The passage up to a question or a request that follows the last date: "10일에 돈을 보냈는데 영수증은 나오나요?".

    Only the end is cut, and a few set phrases get other letters of the same length, so every position stays the same.
    """
    if not more.on(passage):
        return passage
    if occurrence.korean(passage):
        cuts = [found for found in _THEN_ASKS_KO.finditer(passage, last) if _ASKING_KO.search(passage[found.end():])]
        if cuts:
            passage = passage[:cuts[-1].start("stop")]
        for words, others in _NOT_A_DENIAL:
            passage = passage.replace(words, others)
        return passage
    for words, others in _NOT_A_DENIAL_EN:
        passage = passage.replace(words, others)
    for found in _THEN_ASKS_EN.finditer(passage, last):
        tail = passage[found.end():]
        if "?" in tail or re.match(r"(?:so\s+|and\s+)?please\b", tail, re.I):
            return passage[:found.start()]
    return passage


def boundary(passage, end, value):
    """"5월 1일이 되기 전에", "6월 1일이 지난 뒤": before or after the day. Otherwise None."""
    if not more.on(passage) or value.get("date_end") or value["precision"] == "unknown":
        return None
    return next(({**value, "date_qualifier": word} for words, word in _LIMIT_KO if words.match(passage[end:])), None)


def verdict(passage, start, end, found):
    """The judgement of ``timeline_occurrence``, corrected for record style."""
    if not more.on(passage) or occurrence.doubtful(passage, start, end):
        return found
    if re.search(r"\b(?:to|will|shall)\s+be\s+dated\s+(?:the\s+)?$", passage[:start], re.I):
        return NOTHING
    if _COVER.search(passage) and not occurrence.PAST_EN.search(re.sub(r"\b(?:insured|covered)\b", "", passage)):
        return NOTHING
    if occurrence.korean(passage) and re.match(r"\s*(?:부터|이래)", passage[end:]) and korean.STANDING.search(passage[end:]) and not occurrence.reports_past(passage[end:]):
        return NOTHING
    if found == STATEMENT and (said := _SAID_THAT_KO.search(passage, end)) and occurrence.reports_past(passage[said.end():]):
        return EVENT
    if found == NOTHING and _HEAD_KO.search(passage[:start]):
        return EVENT
    if found == EVENT and _DUE_TO_DO.search(passage[:start]):
        return STATEMENT
    korean_text = occurrence.korean(passage)
    if korean_text and found != EVENT and (cleft := _CLEFT_KO.search(passage[:start])) and (ord(cleft["verb"]) - 0xAC00) % 28 == 4 and _IS_THAT_DAY_KO.match(
            passage[end:]) and not _NEG.search(passage) and not _AHEAD.search(passage[:start]):
        return EVENT
    if not korean_text and _LAST_DAY.search(passage[:start]):
        return NOTHING
    first = re.split(r"(?<=[가-힣])[.!?~]+\s", passage[end:])[0]
    if found != EVENT and korean_text and not _AHEAD.search(passage[:end] + first) and not _NEG.search(passage[:end] + first) and (
            _NOTE_END_KO.match(first) or (found == NOTHING and _nominal(first))):
        return EVENT
    if found == NOTHING and not korean_text and not _AHEAD.search(passage) and _HAPPENING.search(passage[:start]) and not _ANY_VERB.search(passage):
        return EVENT
    if found != NOTHING or passage[:start].strip(" -•*·([") or _AHEAD.search(passage):
        return found
    rest = passage[end:]
    if occurrence.korean(passage):
        return EVENT if _VERBAL_KO.search(rest) and not _NEG.search(rest.split(".")[0]) else found
    return EVENT if _DONE_EN.search(rest) and not re.search(r"\b(?:not|no|never)\b", rest, re.I) else found


def missed_kind(passage, start, end):
    """``timeline_missed.missed`` and the same in record style."""
    kind = missed.missed(passage, start, end)
    if kind or not more.on(passage) or occurrence.doubtful(passage, start, end):
        return kind
    if occurrence.korean(passage):
        rest = passage[start:]
        if _EXPECTED_KO.search(passage) and _THEN_NOT_KO.search(passage):
            return missed.ATTENDANCE
        if _NOBODY_KO.search(passage, end) and _MEETS_KO.search(passage) and occurrence.reports_past(rest) and not _UNSURE_KO.search(rest):
            return missed.ATTENDANCE
        if (off := _NOT_HELD_KO.search(passage, end)) and re.search(r"예정|잡", passage[:off.start()]) and not _UNSURE_KO.search(rest):
            return missed.PLANNED
        failed = _MISSED_KO.search(passage, end) or (_MISSED_KO.search(passage) if re.search(r"예정(?:된|이던|이었던)", rest[:14]) else None)
        if not failed or not _EXPECTED_KO.search(passage) or _UNSURE_KO.search(rest) or _REPLY_KO.search(passage[end:failed.start()]):
            return None
        return next((name for name, words in _KIND_KO if words.search(passage)), missed.ATTENDANCE)
    if (none := _NONE_CAME.search(passage)) and not re.search(r"\b(?:yet|still|until|if|since|before|after)\b", passage, re.I) and (
            not none["nobody"] or _PROMISED.search(passage)):
        return missed.ATTENDANCE
    two = _THEN_NOT.search(passage) if _PROMISED.search(passage[:end]) else None
    if two:
        return missed.PAYMENT if re.search(r"\bpay|\bpaid|\brent\b", passage, re.I) else missed.ATTENDANCE
    failed = _FAILED_EN.match(passage[end:]) if _PLANNED_EN.search(passage[:start]) else None
    if not failed and (planned := _PLANNED_WORD.search(passage)):
        failed = _FAILED_LATER.search(passage, planned.end())
    if not failed or re.search(r"\b(?:yet|still|until|if)\b", passage, re.I):
        return None
    said = passage[:start] + failed[0]
    if re.search(r"\bpa(?:y|id|yment)|\brent\b|\binstal", said, re.I):
        return missed.PAYMENT
    return missed.DELIVERY if re.search(r"\bdeliver|\bsupplier\b|\bshipment\b|\bparcel\b|\barrived?\b", said, re.I) else missed.ATTENDANCE if re.search(
        r"\battend|\bshow|\bcame?\b|\bcome\b|\bappear|\babsent|\bmeet|\bvisit|\binspect|\bappointment", said, re.I) else missed.PLANNED
