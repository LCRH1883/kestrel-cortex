"""Cross-check explicit Korean event order and named roles in independent records.

A comparison can veto a reading or qualify it for further review. It never proves
the rest of a claim or supplies the positions to cite.
"""

import re
from datetime import timedelta

from .link_combination_values import NOT_NAMES, dates, people

_SEQUENCE = re.compile(r"\s+(이전|전|이후|후|뒤|다음|나서)(?:에도|부터|까지|에는|에|인|의|으로)?(?=\s)")
_RELATIVE = re.compile(r"(?<![가-힣])(오늘|금일|어제|전날|내일|다음날)(?![가-힣])")
_TIME = re.compile(
    r"(?<![\d:])(?:(오전|오후)\s*)?(\d{1,2})(?::(\d{2})|\s*시(?!간)(?:\s*(\d{1,2})\s*분|\s*(반))?)"
)
_UNCERTAIN = re.compile(r"예정|계획|예상|추정|않았|아니었|무렵|[시분]경|쯤|시간대|현지\s*시|표준시|UTC|GMT|[~～]"
    r"|\d:\d\d[:+-]|\d(?:시|분|:\d\d)\s*(?:이후|이전|전후|정도|부터|까지)|\d+시\s*[가-힣]+\s*분")
_ACTIONS = tuple(re.compile(pattern) for pattern in (
    r"통지|통보|고지|알렸|알린|알려|전달|(?<![가-힣])전했", r"송출|방영|방송했|내보냈|내보낸",
    r"계약.{0,8}(?:체결|맺)", r"교체|바꿨", r"승인|허가|허락|동의", r"입금|송금|이체|계좌에 들어|계좌로 보내|통장에 .{0,8}찍",
    r"반환(?!증)|돌려받|돌려줬|돌려드|환급|환불", r"발송|발신|송신|보냈|보낸", r"수령|수신|인수했|받았",
    r"신청|접수", r"확정", r"요청", r"결제|지급|지불|치렀|치르|구매|구입|표를 산", r"확인", r"점검|검사",
    r"철거", r"주문", r"의결|가결", r"철회", r"출고", r"거절", r"배정", r"말소",
    r"도착|도달|입항", r"출발|출항|떠났", r"인도|납품", r"반출", r"조사", r"납부|납입", r"확보", r"공개", r"예약", r"재개", r"귀환|복귀",
    r"분리", r"인쇄", r"입고", r"제안|제시", r"개회", r"삭제", r"중단|중지", r"반납", r"게시",
    r"철수", r"조회", r"취소", r"제출", r"등록", r"촬영|사진으로 남",
    r"누른|눌렀", r"지시", r"차단", r"발급", r"운송", r"통화", r"신고|보고했",
    r"퇴거|비웠|비우기", r"착수|시작|개시", r"종료|완료|끝났|끝난|끝나|마쳤|마친",
    r"경보|알람", r"연결", r"퇴장|빠져나", r"입장|들어왔", r"개봉", r"봉인", r"해제",
))


_HOURS = "한 두 세 네 다섯 여섯 일곱 여덟 아홉 열 열한 열두".split()
_WORD_HOUR = re.compile(r"(오전|오후)\s*(" + "|".join(_HOURS) + r")\s*시(?!간)")
_DAY_SHIFT = re.compile(r"(?:하루|이틀|사흘|며칠|\d+일)\s*(?:뒤|후|전)(?![가-힣])")
_ALREADY = re.compile(r"^(.+?)\s+때(?:에|에는)?\s+(.{0,60}?이미.+)$")
_COMPARISON = re.compile(r"^(.+?)보다\s+(.+?)\s+먼저(?:\s|[.])")


def _event_time(on, text):
    """One date and optional minute, never a document timestamp by default."""
    # A relative offset is not the written base date. Abstain when it is ambiguous.
    if _UNCERTAIN.search(text) or _DAY_SHIFT.search(text):
        return None
    text = _WORD_HOUR.sub(lambda m: f"{m[1]} {_HOURS.index(m[2]) + 1}시", text)
    if re.search(r"(?:오전|오후)\s*[가-힣]+\s*시", text):
        return None
    text = re.sub(r"밤\s*(?=(?:[6789]|10|11)시)", "오후 ", text)
    text = re.sub(r"새벽\s*(?=[1-6]시)", "오전 ", text)
    written = dates(text, on)
    relative = _RELATIVE.findall(text)
    if len(written) + len(relative) != 1:
        return None
    if written:
        day, end = written[0]
        if day != end:
            return None
    elif on and relative[0] in ("오늘", "금일", "어제", "내일"):
        try:
            day = on + timedelta(days={"어제": -1, "내일": 1}.get(relative[0], 0))
        except OverflowError:
            return None
    else:
        return None
    clocks = list(_TIME.finditer(text))
    if not clocks:
        return day, None
    if len(clocks) != 1:
        return None
    minute = _minute(clocks[0])
    if minute is None or re.match(r"\s*(?:\d|초|부터|까지)", text[clocks[0].end():]):
        return None
    return day, minute


def _minute(clock):
    meridian, hour, colon, minutes, half = clock.groups()
    hour, minute = int(hour), int(colon or minutes or (30 if half else 0))
    if meridian and 1 <= hour <= 12:
        hour = hour % 12 + (12 if meridian == "오후" else 0)
    elif meridian or hour > 23 or (not colon and not clock[2].startswith("0") and 1 <= hour <= 12):
        return None
    return hour * 60 + minute if minute < 60 else None


_FINAL_ORDER = re.compile(r"^(.+?)\s+(?:것은|시점은|시각은|때는)\s+(.+?)\s+(전|후|뒤)이(?:다|었다)[. ]*$")
_CLAUSE = re.compile(r"(?:이고|이며|[했였었졌됐쳤났](?:고|으며)|했지만|[.;]),?\s+")


def _when(row, actions, first):
    """Prefer a dated clause tied to the event over an unrelated second date."""
    _, on, text = row
    pieces = _CLAUSE.split(text)
    linked = [piece for piece in pieces if any(action.search(piece) for action in actions)]
    if len(pieces) > 1 and linked:
        if len(linked) > 1:
            if not first or not re.search(r"첫 |처음|최초", linked[0]):
                return None
        return _event_time(on, linked[0])
    return _event_time(on, text)


def _overlapping_bounds(bounded, point):
    """A latest finish and a still-in-progress time leave the middle unresolved."""
    text, other = bounded[2], point[2]
    if not (re.search(r"늦어도|아무리 늦어도", text) and re.search(r"까지.*(?:진행|계속|아직)", text)):
        return False
    days = [re.findall(r"(?<!\d)(\d{1,2})일", part) for part in (text, other)]
    if days[0] != days[1] or len(days[0]) != 1:
        return False
    months = {int(m) for part in (text, other) for m in re.findall(r"(\d{1,2})월", part)}
    years = {int(y) for part in (text, other) for y in re.findall(r"(\d{4})년", part)}
    if len(months) > 1 or len(years) > 1:
        return False
    limits, times = [[_minute(c) for c in _TIME.finditer(part)] for part in (text, other)]
    if len(limits) != 2 or len(times) != 1 or None in limits + times:
        return False
    return min(limits) <= times[0] <= max(limits)


def event_order(fact, chosen):
    """True or False only for two distinct, uniquely attributable events, otherwise None."""
    if final := _FINAL_ORDER.fullmatch(fact):
        parts = (final[2], final[3], final[1])
    elif span := re.fullmatch(r"(.+?)(?:시점)?부터\s+(.+?)(?:시점)?까지\s+.*\d+\s*(?:분|시간).*", fact):
        parts = (span[1], "후", span[2])
    elif comparison := re.fullmatch(r"(.+?)보다\s+(.+?)\s+(앞선다|늦다)[. ]*", fact):
        parts = (comparison[1], "전" if comparison[3] == "앞선다" else "후", comparison[2])
    elif prior := _ALREADY.fullmatch(fact) or _COMPARISON.match(fact):
        # "When A happened, B had already happened" and "B earlier than A".
        parts = (prior[1], "전", prior[2])
    else:
        parts = _SEQUENCE.split(fact)
    if len(parts) != 3 or len(chosen) != 2 or re.search(r"않|아니|못했|없었", fact):
        return None
    left, relation, right = parts
    events = []
    for clause, other in ((left, right), (right, left)):
        actions = [action for action in _ACTIONS if action.search(clause) and not action.search(other)]
        matches = [i for i, (_, _, text) in enumerate(chosen) if any(a.search(text) for a in actions)]
        if len(matches) != 1:
            return None
        events.append((matches[0], actions, bool(re.search(r"처음|첫 |최초", clause))))
    if events[0][0] == events[1][0]:
        return None
    if relation in ("전", "이전"):
        events.reverse()
    if _overlapping_bounds(*chosen) or _overlapping_bounds(*reversed(chosen)):
        # Veto a strict order claim without asserting the opposite order.
        return False
    earlier, later = (_when(chosen[i], actions, first) for i, actions, first in events)
    if not earlier or not later:
        return None
    if earlier[0] != later[0]:
        return earlier[0] < later[0]
    if earlier[1] is None or later[1] is None or earlier[1] == later[1]:
        return None
    return earlier[1] < later[1]


_ROLE = re.compile(
    r"(?<![가-힣])(수령인|수취인|발신인|송금인|서명자|인수자|담당자|신청인|승인자|계약자|선장|기사|대표자|작성자|사람|분)"
    r"(?:(?:은|는|이|가)\s*([가-힣]{3})(?=\s*(?:씨|님|입니다|이며|였다|이었다|이다|라고|으로|로 확인|[.,]|$))"
    r"|[:：]\s*([가-힣]{3})(?=\s|씨|님|입니다|[.,]|$))"
)


def named_roles(fact, chosen):
    """Distinguish explicit role assignments from incidental mentions and author names."""
    def assignments(text):
        result = set()
        for match in _ROLE.finditer(text):
            # A subject followed by a three-syllable noun is not a role assignment.
            role, name = match[1], match[2] or match[3]
            if name in people(name):
                result.add((role, name))
        return result

    if any(re.search(r"아니|아닌|않|정정|변경|다른 사람|동명이인", text) for text in (fact, *(row[2] for row in chosen))):
        return None
    stated = assignments(fact)
    by_record = [assignments(row[2]) for row in chosen]
    observed = set().union(*by_record)
    if re.search(r"동일인|같은 사람", fact) and len(chosen) == 2 and all(len(roles) == 1 for roles in by_record):
        first, second = (next(iter(roles))[1] for roles in by_record)
        return first == second
    for role, name in stated:
        names = {person for title, person in observed if title == role}
        if names and name not in names:
            return False
    if len(chosen) == 2 and len(observed) == 1:
        title, name = next(iter(observed))
        if title in {"사람", "분"}:
            return None
        if all(name in people(row[2]) or any(who == name for _, who in roles)
               for row, roles in zip(chosen, by_record)):
            return True
    return None


_PERSON = re.compile(
    r"(?<![가-힣])([가-힣]{3})(?=\s*(?:씨|님)|(?:은|는|이|가|을|를|의|에게|한테|와|과|도|으로|로|입니다|이다|이며|이었다|였다)(?![가-힣]))"
)


def shared_name(chosen):
    """A full name in both original texts can trigger rechecking, never acceptance on its own."""
    if len(chosen) != 2:
        return False
    left, right = (_PERSON.findall(text) for _, _, text in chosen)
    names = set(left).intersection(right)
    return any(name in people(name) for name in names - NOT_NAMES)


_TITLE = re.compile(
    r"(?<![가-힣])(기관장|선장|위원장|대표자|팀장|반장|관리자|책임자|작성자|검토자|승인자|결재자|"
    r"제출자|신청인|발신인|수령인|수취인|송금인|신고자|운전자|서명자|촬영자|대리인|임차인|임대인)"
    r"(?=[이가은는도만의]|[^가-힣]|$)"
)
_ASSIGNED = re.compile(r"(?:[은는이가]\s*|\s*[:：]\s*|\s+)([가-힣]{3})(?=\s|[.,]|씨|님|과|와|입니다|이다|이며|이었다|였다|$)")
_ACTOR = re.compile(r"(?:사람|분|직원|이)[은는]\s*([가-힣]{3})(?=\s*(?:한 명|뿐|씨|님|입니다|이다|이었다|였다|[.,]|$))")


def role_actor(fact, chosen):
    """Compare a named actor in one record with a title in a separate roster."""
    titles = _TITLE.findall(fact)
    if len(titles) != 1 or len(chosen) != 2:
        return None
    if any(re.search(r"정정|변경|아니|아닌|않|동명이인|대신|대행|예정|추정", t)
           for t in (fact, chosen[0][2], chosen[1][2])):
        return None
    title = titles[0]
    for (_, _, roster), (_, _, report) in (chosen, chosen[::-1]):
        positions = [m for m in _TITLE.finditer(roster) if m[1] == title]
        actors = _ACTOR.findall(report)
        if len(positions) != 1 or len(actors) != 1 or title in report:
            continue
        match = _ASSIGNED.match(roster, positions[0].end())
        if not match or match[1] not in people(match[1]) or actors[0] not in people(actors[0]):
            continue
        if any(a.search(fact) and a.search(report[:_ACTOR.search(report).start()]) for a in _ACTIONS):
            return match[1] == actors[0]
    return None


# These checks can only withhold an otherwise positive reading. Matching the
# time or the date does not establish the identity of an item or its owner.
_COVERED = re.compile(r"(?:보증|유효|계약|사용)\s*기간\s*(?:안|내)|(?:기한|만료일?)\s*(?:안|내|전)")
_FINISHED = re.compile(r"마[쳤치친]|끝[냈났난내]|완료|완수")
_WRITTEN_DAY = re.compile(r"(?:\d{4}년\s*)?\d{1,2}월\s*\d{1,2}일|\d{4}-\d\d-\d\d")
_RANK = re.compile(r"(먼저|처음|일찍|마지막|나중|늦게)\s*(?:으로\s*)?(?:도착|출발|들어|나간|퇴장|입장|출근|퇴근|접수)")


def _completion_in_time(texts):
    """Use the date attached to completion, never an earlier intake or request."""
    for rule, log in (texts, texts[::-1]):
        if not re.search(r"보증|유효|기한|만료", rule) or not _FINISHED.search(log):
            continue
        limits = dates(rule)
        if len(limits) != 1 or not re.search(r"까지|만료|마감|기한", rule):
            return False
        limit = limits[0][1]
        written = list(_WRITTEN_DAY.finditer(log))
        if not written or len(_FINISHED.findall(log)) != 1:
            return False
        for i, stamp in enumerate(written):
            end = written[i + 1].start() if i + 1 < len(written) else len(log)
            if _FINISHED.search(log[stamp.end():end]):
                days = dates(stamp[0], limit)
                return len(days) == 1 and days[0][1] <= limit
        return False
    return True


def _rank_matches(fact, rank, log, account, clocks):
    """Require the named subject at the requested time to occur in the action sentence."""
    if len(clocks) != 2 or _UNCERTAIN.search(log) or re.search(r"다음\s*날|이튿날|전날|자정", log):
        return False
    minutes = [_minute(clock) for clock in clocks]
    if None in minutes or minutes[0] == minutes[1]:
        return False
    # Only compare explicit same-day times, without guessing a rollover.
    days = dates(log)
    if len(days) > 1 or (not days and "같은 날" not in log) or any(a != b for a, b in days):
        return False
    names = []
    start = 0
    for clock in clocks:
        topic = re.search(r"([가-힣A-Za-z0-9]{2,})(?:\s+(?:일행|팀|조))?(?:은|는|이|가)\s*(?:같은\s*날\s*)?$",
                          log[start:clock.start()])
        if not topic:
            return False
        names.append(topic[1])
        start = clock.end()
    earliest = rank[1] in ("먼저", "처음", "일찍")
    expected = minutes.index((min if earliest else max)(minutes))
    words = re.findall(r"[가-힣]{2,}", fact[rank.end():])
    if words and words[0].endswith(("은", "는", "이", "가")):
        words = words[1:]
    actors = set()
    for sentence in re.split(r"[.!?。\n]", account):
        if any(word[:2] in sentence for word in words):
            actors.update(i for i, name in enumerate(names) if name in sentence)
    return actors == {expected}


def time_conflict(fact, texts):
    if len(texts) != 2:
        return False
    if _COVERED.search(fact) and _FINISHED.search(fact) and not _completion_in_time(texts):
        return True
    # The two-subject check cannot identify a winner among three or more
    # candidates. A confident answer can still be comparing just two of them.
    if re.search(r"(?:가장|제일|맨)\s*(?:먼저|늦게|일찍|나중|마지막)|최초|최후", fact):
        if any(len(_TIME.findall(text)) > 2 for text in texts):
            return True
    if rank := _RANK.search(fact):
        for log, account in (texts, texts[::-1]):
            clocks = list(_TIME.finditer(log))
            if len(clocks) > 1 and not _rank_matches(fact, rank, log, account, clocks):
                return True
    return False
