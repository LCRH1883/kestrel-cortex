"""Court dates and deadlines in one Korean sentence, read by plain rules: no AI, no database.

The AI only points at a sentence (``deadline_finder``); the day and the time always come from here. Each date of the
sentence is judged by the words right beside it, so "3월 1일자 신청서에 대한 답변서를 3월 12일까지 제출" gives the second
date and never the first. A date is left out for certain when it has no year, is counted from a day nobody wrote down, is
a letter's own date, tells what has already happened, or was cancelled or replaced. Whether what remains matters to the
case ("1회: 2030. 3. 29. 금 1,000만 원") is for the AI to say, so it is offered with the heading it stands under.

``tests/integration/qualify_deadlines.py`` measures it. Any change to the rules needs a new set by somebody who has not
seen this file (tests/fixtures/deadlines/README.md).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from .deadline_dates_ko import HANGUL, HOURS, Written, dates, time_of

_WEEKDAY = re.compile(r"\s*,?\s*(?:[(\[]?\s*[월화수목금토일](?:요일)?\s*[)\]]|[월화수목금토일]요일)")

_COUNT_WORDS = {"하루": 1, "이틀": 2, "사흘": 3, "나흘": 4, "닷새": 5, "엿새": 6, "이레": 7, "열흘": 10, "보름": 15, "일주일": 7,
                "한 주": 7, "두 주": 14, "세 주": 21, "네 주": 28, "이 주일": 14, "이주일": 14, "삼 주": 21}
_COUNT = (r"(?:만\s*|총\s*|최대\s*|늦어도\s*)?(?:(?P<n>\d{1,3})\s*(?P<u>일|주일|주)|(?P<w>" + "|".join(sorted(_COUNT_WORDS, key=len, reverse=True)) + r"))"
          r"\s*(?:\([^)]{1,12}\)\s*)?(?:이내|안에|안으로|내로|내에|내(?=\s)|이\s*되는\s*날|되는\s*날|까지|후까지|뒤까지)")
_FROM = r"\s*(?:을|를)?\s*(?:기산일로\s*하여|기준으로|기준|(?:으로|로)?\s*부터|이후|후|뒤)\s*,?\s*"
_THIS = (r"(?:본|이|이번|금번)\s*(?:이메일|전자우편|메일|편지|서신|서한|서면|통지서|통지|통보|공문|내용증명(?:\s*우편)?|안내문|안내|문서|최고서|"
         r"통고서|통고|요청서|레터|문자|메시지)(?:을|를|의|이)?")
_SENT = r"(?:발송|발신|작성|송부|전송|보낸|보내는|보내드린|보내\s*드리는|쓴)"
_FROM_THIS = re.compile(
    rf"(?:{_THIS}\s*(?:{_SENT}\s*(?:된\s*|한\s*|하는\s*)?)?(?:일자|일|날짜|날|시점|당일)?|(?:^|[,(]\s*){_SENT}\s*(?:일자|일|날)|오늘|금일){_FROM}{_COUNT}")
# "2031. 3. 1.부터 14일", "2031. 3. 1. 송달받은 날부터 14일": the day itself, or one word for what happened on it.
_FROM_DAY = re.compile(rf"^\s*\)?\s*(?:에\s*)?(?:[가-힣]{{1,6}}\s?(?:날|일))?{_FROM}{_COUNT}")
_MONTHS_OR_WORKING = re.compile(r"영업일|근무일|평일\s*기준|업무일|개월|달\s*(?:이내|안|내)|공휴일\s*제외|주말\s*제외")

_TODAY = re.compile(r"(?:오늘|금일|당일)\s*(?P<rest>[^.\d가-힣]{0,3}(?:(?:오전|오후|저녁|밤|낮)\s*)?(?:\d{1,2}\s*(?::\s*\d\d|시(?:\s*\d{1,2}\s*분|\s*반)?)|정오|자정|업무\s*시간|영업\s*시간)?\s*(?:전|내|중)?\s*(?:으로)?\s*까지|\s*중(?:으로|에))")
_LONGER = re.compile(r"^\s*\)?\s*(?:으로|로)?\s*부터\s*(?:(?P<n>\d{1,3})\s*(?P<u>일|주일|주)|(?P<w>" + "|".join(sorted(_COUNT_WORDS, key=len, reverse=True)) + r"))\s*(?:간|을|를)?\s*(?:더\s*)?(?:연장|늘)")

_EVENT = re.compile(
    r"기일|공판|재판|변론|심문|심리(?!적|상담)|조정|중재|선고|출석|출두|신문|청문|컨퍼런스|콘퍼런스|회의|히어링|트라이얼|"
    r"디포지션|데포지션|증언\s*녹취|미디에이션|검증|현장\s*조사|집행|경매|\b(?:hearing|trial|mediation|conference|deposition|depo|discovery)\b", re.I)
_LIMIT_WORD = r"(?:기한|마감일?|만료일|시한|납기일?|종기|데드라인|deadline|due(?: date)?)"
_DUTY = re.compile(
    r"제출|송달|납부|지급|지불|입금|송금|결제|회신|답변|답신|답장|회답|보내|송부|발송|제공|전달|이의|신청|항소|상고|항고|접수|완료|완납|작성|서명|날인|"
    r"반환|연락|알려|교환|통지|통보|이행|퇴거|인도|명도|비워|비우|확인|참석|출석|출두|보정|소명|공탁|상환|변제|갚|검토|등록|선임|제시|공개|개시|제기|"
    r"주시|주세요|주십|주셔|바랍|바라|부탁|요청|하여야|해야|하십시오|하세요|할 것|하기로|마쳐|마치|내야|내셔|내시|내면|내 주|내주|넘겨|넘기|올려|"
    r"\b(?:file|serve|submit|pay|respond|reply)\b", re.I)
_MUST = re.compile(r"하여야|해야|야\s*(?:합|하|한|됩|돼)|바랍|바라|하십시오|하세요|주세요|주십시오|주시|할\s*것|하기로|부탁|요청|예정|명(?:합|함|한다)|합니다|하라|겠습니다")
_DUTY_LABEL = re.compile(rf"(?:{_DUTY.pattern})[^.\d]{{0,6}}[::|(–\-]\s*$", re.I)
_DONE = re.compile(r"완료(?!\s*(?:전|예정|하|후|해|될|된\s*후))|완납|불성립|종결|불송치|(?:제출|납부|접수|발송|지급|입금|진행|개최|송달)\s*(?:함|됨|필|완료)(?![가-힣])|진행\s*\(|"
                   r"일부승|승소|패소|기각|각하|(?:입금|송금|납부)\s*확인(?:\s*$|됨|함|\))")

# Right after the date (weekday and time taken off).
_OF_THAT_DAY = re.compile(r"^\s*(?:일자|자)(?:(?![가-힣])|(?=[로의였이입인]))|^\s*(?:부|付)\s")
_UNTIL = re.compile(r"^\s*\)?\s*(?:[가-힣]+\s*(?:시간|종료|마감)\s*)?(?:전\s*까지|까지|이내|내로|안으로|이전|한(?=\s|$)|전에)")
_STARTS = re.compile(r"^\s*\)?\s*(?:(?:으로|로)?부터|이후|후(?=\s|에)|~|∼|〜|－|–|-\s*\d)")
_MOVED_TO = re.compile(r"^\s*\)?\s*(?:에\s*)?(?:까지)?(?:으로|로)\s*[^.\d]{0,20}?(?:변경|연기|연장|미뤄|미루|옮|바뀌|바꾸|바꿔|조정|늦춰|늦추|늘려|늘어|늘리|앞당|당겨|순연|재지정)")
_REPLACED = re.compile(r"^\s*\)?\s*(?:→|->|=>|⇒|에서\s*$|(?:까지)?(?:였던|이었던|이던|던)(?=\s)|(?:에|으로|로)?\s*(?:예정|지정|잡|정해|통지|안내)[가-힣]{0,4}던(?=\s)|"
                       r"(?:이|가)?\s*(?:아니(?:라|고)|아닌)|말고)")
_BEFORE_EVENT = re.compile(r"^\s*\)?\s*[가-힣]{0,6}\s*(?:\d{1,3}\s*(?:영업)?(?:일|주일?|개월|달)|일주일|하루|이틀|사흘|열흘|보름|한\s*달)\s*(?:이)?\s*전")
_OLD = re.compile(r"(?:기존|당초|종전|원래|변경\s*전|이전\s*기일|구\s*기일|애초)(?:의|에|엔|에는)?[^.\d]{0,18}$|(?:지난|저번|앞선|직전)(?:번)?[^.\d]{0,12}$|\bnot\s*$", re.I)
_CALLED_OFF = re.compile(r"취소|철회|무산|추후\s*지정|추정|(?:열리|진행되|진행하|하|개최되|개최하)지\s*(?:않(?:습니다|아요|기로|음|는다(?!면))|아니(?:합|한다|함))|없던\s*일|"
                         r"^[^.,!?]{0,15}(?:어렵|곤란|불가|힘들|(?<!면\s)안\s*(?:됩|돼|되))")
_PUT_OFF = re.compile(r"연기|변경|미뤄|미루|바뀌|옮겨|순연")
_HAPPENED = re.compile(
    r"^\s*\)?\s*(?:에\s*|경\s*)?(?:(?!까지)[가-힣]+(?:에게|에서|으로|로|가|이|을|를|께|에)?\s+){0,3}?(?:(?:접수|송달|제출|발송|발신|작성|체결|개최|발행|발급|진행|선고|"
    r"통지|고지|수령|수신|전송|송부|납부|지급|입금|신청|신고|촬영|발생|등록|결정|명령)(?:받은|받으신|된|되었던|한|하신|했던|하였던)|열린|열렸던|보낸|보내신|"
    r"보내주신|보내 주신|받은|받으신|있었던|있던|드린|냈던|낸|고소한|고소하신|말씀하신)(?=\s)")
_AT_THE_EVENT = re.compile(r"(?:기일|공판|재판|심문|조정|회의|변론)\s*(?:에서(?:는|도|의)?|당시|때|이후|후|직후|조서|결과|에\s*이어)(?=\s|$|[가-힣,])")
# The day a paper was written or something came about, when its label stands before it.
_OWN_DATE = re.compile(r"(?:작성|통지|통보|발송|발신|발행|발급|시행|접수|수신|수령|등록|출력|신청|계약|체결|사고|발생|입사|퇴사|해지|송달|결정|생년월)\s*일자?\s*\W*$|(?:기간|period)\W*$", re.I)
_PAST = re.compile(r"([가-힣]+?)\s?(?:하였|했|되었|됐|받았|드렸|았|었|였|렸|쳤|졌|왔|갔|냈|섰|뒀|봤|났|잤|혔|셨)(?:습니다|다|음|고|으며|는데|지만|으나|던|으므로|기에|어요|네요|죠|지요|거든요)")
# These say in the past tense what is still to come: "기일이 지정되었습니다", "제출하라고 하셨습니다".
_ANNOUNCED = re.compile(r"지정|예정|확정|변경|연기|연장|조정|통지|통보|안내|고지|명|지시|요청|요구|부탁|말씀|부여|허가|정해|정하|잡|바뀌|옮|미뤄|늘려|늘어|앞당|당겨|"
                        r"기로|알려|전해|라고|다고|도록|주셨|공지|재지정|적혀|기재|쓰여|나와|나왔")
_ATTENDED = re.compile(r"기일에\s*(?:직접\s*)?(?:출석|참석)(?:하여|해서|해|하고)\s")
_GOES_ON = re.compile(r"(?:하고|이고|되고|으며|하며|이며|지만|는데|드리고|[가-힣]고|니),?\s|[.!?]\s")
_CLAUSE_END = re.compile(r"(?:하고|하며|이고|이며|으며|되고|되며|하여|하되|이니|드리고|주시고|바라며|바랍니다|,|;)\s")
_LABEL_ONLY = re.compile(r"^\W*(?:(?:\d{1,2}|[가-힣])\s*[.)]\s*)?(?P<label>[가-힣]{0,4}\s*일\s*시|날\s*짜|기\s*일|일\s*자|일자\s*및\s*시간|날짜\s*및\s*시간)?\s*[::|]?\s*$")
_HANJA = str.maketrans("年月日時分午前後辯論期限審問公判裁宣告", "년월일시분오전후변론기한심문공판재선고")


@dataclass(frozen=True)
class Found:
    day: str
    time: str  # "" when none is written, or when the hour can be read two ways
    unclear_time: bool
    worked_out: str
    due: bool  # something to do by that day, rather than something that takes place on it
    words: str  # the part of the sentence about this date
    until: bool = False  # "by" that day in so many words
    sure: bool = True  # its own words name a court date or something to do; otherwise only the AI says that it matters
    under_heading: bool = False  # the words start with the line above that says what the day is for


def _counted(m: re.Match, base: str) -> tuple[str, str]:
    n = _COUNT_WORDS[m["w"]] if m["w"] else int(m["n"]) * (1 if m["u"] == "일" else 7)
    return (date.fromisoformat(base) + timedelta(days=n)).isoformat(), f"{n} calendar days after {base}"


def _over(after: str) -> bool:
    """The words after the date, up to where the sentence turns to something else, tell of what has already happened."""
    m = _PAST.search(after)
    turn = None if _ATTENDED.search(after[:40]) else _GOES_ON.search(after)
    if m and turn and turn.start() < m.start():
        m = None
    return bool(m) and not _ANNOUNCED.search(after[:m.end()][-16:])


def _own(before: str, after: str, written: str) -> str:
    """The words about one date: from the last break before it to the first break after it."""
    cut = [m.end() for m in _CLAUSE_END.finditer(before)]
    end = _CLAUSE_END.search(after)
    return f"{before[cut[-1] if cut else 0:]}{written}{after[:end.end()] if end else after}".strip()


def read(sentence: str, sent_day: str | None = None, heading: str = "") -> list[Found]:
    """Every court date and deadline the sentence may give. ``sent_day``: when this very message was sent. ``heading``:
    the lines above, nearest last, for a line that only gives the day ("일시: 2031. 4. 2. 14:00")."""
    if "\n" not in sentence:
        return _read(sentence, sent_day, heading)
    # The page may have cut a word or a number in two: read it both ways and keep the fuller reading.
    figures = re.sub(r"(?<=\d)\n(?=\d)(?!\d{4}\s*[.년/-])", "", sentence)
    spaced, joined = _read(figures, sent_day, heading), _read(figures.replace("\n", ""), sent_day, heading)
    return joined if len(joined) > len(spaced) else spaced


def _read(sentence: str, sent_day: str | None, heading: str) -> list[Found]:
    text = re.sub(r"\s+", " ", sentence).strip().translate(_HANJA)
    if not HANGUL.search(text + heading):
        return []
    written = dates(text)
    out = _from_this_message(text, written, sent_day)
    for i, d in enumerate(written):
        before = text[written[i - 1].end if i else 0:d.start]
        if i and _REPLACED.match(before):
            before = text[:d.start]  # "기일은 4월 2일이 아닌 4월 9일": named before the day that is not meant
        end = written[i + 1].start if i + 1 < len(written) else len(text)
        if d.day and (found := _one(d, before, text[d.end:end], text[d.end:], written[i + 1:], text, heading)):
            out.append(found)
    if any(f.sure for f in out):  # beside a plain court date, another day needs more than being there
        out = [f for f in out if f.sure or f.time or f.until]
    return list({(f.day, f.words): f for f in out}.values())


def _from_this_message(text: str, written: list[Written], sent_day: str | None) -> list[Found]:
    if not sent_day:
        return []
    if m := _TODAY.search(text):
        if _over(text[m.end():]):
            return []
        time, unclear = time_of(m["rest"], True)
        return [Found(sent_day, time, unclear, f"the day of the message, {sent_day}", True, text, until=True)]
    m = _FROM_THIS.search(text)
    if not m or re.search(r"영업|근무", m[0]) or _MONTHS_OR_WORKING.search(text[m.start():m.end() + 12]):
        return []
    # "7일 이내인 2031년 3월 11일까지": the day itself is written, and read above.
    if any(0 <= d.start - m.end() <= 12 for d in written) or _over(text[m.end():]):
        return []
    day, worked_out = _counted(m, sent_day)
    time, unclear = time_of(text[m.end():][:20], True)
    return [Found(day, time, unclear, worked_out, True, text[m.start():], until=True)]


def _after_that_day(d: Written, before: str, after: str, beside: str, later: list[Written], text: str) -> list[Found] | None:
    """A day counted from a written one. None when there is no count, an empty list when it cannot be told."""
    if m := _LONGER.match(beside):
        return [Found(*_counted(m, d.day)[:1], "", False, _counted(m, d.day)[1], True, _own(text[:d.start], after, text[d.start:d.end]), until=True)]
    m = _FROM_DAY.match(beside)
    if not m:
        return None
    if _MONTHS_OR_WORKING.search(beside[:m.end() + 12]) or not _DUTY.search(before + beside[m.end():]) and not _MUST.search(beside[m.end():]):
        return []
    if _over(beside[m.end():]) or later and later[0].day and re.match(r"^\s*(?:인|인\s*날|즉|\()\s*$", beside[m.end():]):
        return []  # over, or the day it comes to is written next and read there
    day, worked_out = _counted(m, d.day)
    time, unclear = time_of(beside[m.end():][:20], True)
    return [Found(day, time, unclear, worked_out, True, _own(before, after, text[d.start:d.end]), until=True)]


def _ruled_out(d: Written, before: str, after: str, beside: str, rest: str, later: list[Written], text: str, moved: bool) -> bool:
    if _HAPPENED.match(beside) or _REPLACED.match(beside) or _CALLED_OFF.search(after) or _OWN_DATE.search(before):
        return True
    if not moved:
        if _OLD.search(before) or _PUT_OFF.search(after) and not re.search(r"(?:변경|연기|연장)(?:된|한|하신)?\s*$", before):
            return True
        if later:
            after_next = text[later[0].end:]
            after_next = after_next[m.end():] if (m := _WEEKDAY.match(after_next)) else after_next
            if _MOVED_TO.match(HOURS.sub(" ", after_next, count=1)):
                return True  # the day it was moved from
    return _over(rest) or bool(_DONE.search(rest if _STARTS.match(beside) else after))


def _one(d: Written, before: str, after: str, rest: str, later: list[Written], text: str, heading: str) -> Found | None:
    written = text[d.start:d.end]
    for part in (r"^\s*\.", _WEEKDAY.pattern):  # "9. 30 .까지", "3. 12.(수)"
        if m := re.match(part, after):
            after, rest = after[m.end():], rest[m.end():]
    beside = HOURS.sub(" ", after, count=1)
    if beside != after:  # "9:30부터": it begins at that time, on that day
        beside = re.sub(r"^\s*부터", " ", beside)
    if _OF_THAT_DAY.match(beside) or _BEFORE_EVENT.match(beside):
        return None
    if (counted := _after_that_day(d, before, after, beside, later, text)) is not None:
        return counted[0] if counted else None
    moved = bool(_MOVED_TO.match(beside))
    if _ruled_out(d, before, after, beside, rest, later, text, moved):
        return None
    until = bool(_UNTIL.match(beside))
    # "재판: 9월 15일부터 5일간" takes place from that day; "3월 12일부터 의견서를 낼 수 있습니다" gives no day to act by.
    if _STARTS.match(beside) and (not _EVENT.search(before) or _DUTY.search(after)):
        return None
    if moved:
        before = text[:d.start]  # what was moved is named before the day it was moved from
    limit = bool(re.search(_LIMIT_WORD if moved else rf"{_LIMIT_WORD}[^.\d]{{0,14}}$", before, re.I)
                 or re.match(rf"^\s*(?:이|가|은|는|,)?\s*[^.\d]{{0,14}}{_LIMIT_WORD}", beside, re.I))
    asked = bool(_DUTY.search(before + " " + beside) or _MUST.search(beside))
    if re.search(r"(?:[~∼〜–-]|부터)\s*$", before) and not (until and asked):
        return None  # the end of a period
    above = heading.split("\n") if heading else []
    label = _LABEL_ONLY.match(before)
    bare = bool(label) and not re.sub(r"[\W_]", "", beside)
    headed = ""
    if not limit and label and above and re.search(rf"{_LIMIT_WORD}\W*$", above[-1], re.I):
        limit, headed = True, above[-1]
    time, unclear = time_of(after, until or limit)
    event = not (until or limit) and bool(_EVENT.search(before + " " + after))
    if bare and not (event or limit):
        # A day alone on its line needs the lines above. Under a letter's title or at its end it is the letter's own day.
        labelled = label["label"] or (above and re.fullmatch(r"\W*[가-힣]{0,4}\s*일\s*시\W*", above[-1]))
        named = [line for line in above if _EVENT.search(line)] if labelled else [line for line in above[-1:] if re.search(r"기일\W*$", line)]
        if not named and not (labelled and time):
            return None
        event, headed = bool(named), named[-1] if named else ""
    if event and _AT_THE_EVENT.search(after):
        return None
    sure = event or limit or until and asked or bool(_DUTY_LABEL.search(before)) or bool(_DUTY.search(after) and _MUST.search(after))
    if not sure:
        if not (until or time or unclear or re.search(r"[::|]\s*$", before) or before.strip() and not after.strip(" .")):
            return None
        headed = next((line for line in reversed(above) if _EVENT.search(line) or _DUTY.search(line)), "")
    words = _own(f"{headed}: {before}" if headed else before, after, written)
    return Found(d.day, time, unclear, "", until or limit or not (event or time or unclear), words, until, sure, bool(headed))
