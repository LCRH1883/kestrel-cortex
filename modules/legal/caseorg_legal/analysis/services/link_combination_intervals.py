"""Calendar and elapsed-time constraints on pairs of Korean records.

A compatible distance cannot prove which event came first or who acted.
Use it only alongside readings of the original records.
"""

import re
from datetime import timedelta

from .link_combination_order import _event_time

_BOUND = re.compile(r"사이|이후|이전|까지|부터|무렵|전후|늦어도|빨라도|미정|수정|취소|변경|연기|당초|예정|계획|추정|대략|시차|현지|[~～]")
_DAY = re.compile(r"(?<!\d)(\d{1,2})일(?!간|째|\s*(?:전|뒤|후|이내|이상|미만))")
_SPAN = re.compile(r"(?<![\d.:,])(?:(\d{1,4})\s*(시간|분|일|주일)|하루|이틀|사흘|나흘|열흘|일주일|한 주|다음\s*날|이튿날|전날)")
_DAYS = {"하루": 1, "이틀": 2, "사흘": 3, "나흘": 4, "열흘": 10, "일주일": 7, "한주": 7}
_LIMIT = re.compile(r"이내|안에|미만|이상|이하|초과|적어도|최소|최대|넘지|넘게")
_WEEKDAY = re.compile(r"(첫|두|세|네)\s*번째\s*([월화수목금토일])요일")


# A shorter active interval need not finish first. Neither the clock check
# nor the model verifies the sum of active time and separate interruptions.
_RELATIVE = re.compile(r"먼저|나중|앞서|앞선|늦|빨리|빨랐|빠르|일찍|이전|이후|"
                       r"\b(?:earlier|later|first|last|before|after|sooner|faster)\b", re.I)
_INTERRUPTION = re.compile(r"휴식|쉬는\s*시간|중단|지연|대기|정지|정차|쉬었|멈췄|"
                           r"\b(?:breaks?|pauses?|wait(?:s|ed|ing)?|stops?|delays?|interruptions?|downtime)\b", re.I)
_ELAPSED = re.compile(
    r"(?<![\d.:])(?:\d+|(?<![가-힣])(?:[일이삼사오육칠팔구십백]{1,5}|한|두|세|네|다섯|여섯|일곱|여덟|아홉|열))"
    r"\s*(?:시간|분|초|hours?\b|minutes?\b|seconds?\b)", re.I)


def interrupted_comparison(fact, texts):
    """Leave ordering that may require combining several durations for human review."""
    if not _RELATIVE.search(fact):
        return False
    joined = "\n".join(texts)
    return bool(_INTERRUPTION.search(joined) and len(_ELAPSED.findall(joined)) >= 2)


def _stamp(row):
    _, on, text = row
    if _BOUND.search(text):
        return None
    text = text.replace("어젯밤", "어제 밤").replace("정오", "12:00")
    if re.search(r"그제|그저께", text):
        if not on or on.toordinal() <= 2 or re.search(r"\d일|오늘|어제|내일", text):
            return None
        text = re.sub(r"그저께|그제", (on - timedelta(days=2)).isoformat(), text)
    days = list(_DAY.finditer(text))
    if len(days) > 1:
        return None
    if days and not re.search(r"월|년|\d{4}-\d", text):
        # Only resolve a recent day in the same month as the record.
        day = int(days[0][1])
        if not on or not 1 <= day <= on.day or on.day - day > 14 or re.search(r"지난달|다음달|지난 달|다음 달", text):
            return None
        text = _DAY.sub(lambda m: f"{on.year}년 {on.month}월 {m[0]}", text)
    return _event_time(on, text)


def _fits(actual, expected, fact):
    limits = _LIMIT.findall(fact)
    if len(limits) > 1:
        return None
    if not limits:
        if re.search(r"지난 뒤에야|지난 후에야|지나서야", fact):
            return actual >= expected
        return actual == expected
    kind = limits[0]
    if kind in ("이내", "안에", "이하", "최대", "넘지"):
        return actual <= expected
    if kind in ("이상", "적어도", "최소"):
        return actual >= expected
    return actual < expected if kind == "미만" else actual > expected


def interval(fact, rows):
    """Return (compatibility, arithmetic for review), abstaining on ambiguous units."""
    if len(rows) != 2 or re.search(r"영업일|근무일|공휴일|않|아니|제외|쯤|약\s*\d|겹|날짜변경선|시차|\d\s*월\s*\d|\d시(?!간)|\d:\d", fact):
        return None, ""
    stamps = [_stamp(row) for row in rows]
    if not all(stamps):
        return _ambiguous_limit(fact, rows)
    return _compare(fact, stamps)


def _compare(fact, stamps):
    (a, m), (b, n) = stamps
    days = abs((b - a).days)
    note = f"기록 1의 날짜 {a}, 기록 2의 날짜 {b}. 날짜 차이 {days}일."
    if match := _WEEKDAY.search(fact):
        if not re.search(r"뒤|이후|다음", fact):
            return None, ""
        rank = ("첫", "두", "세", "네").index(match[1]) + 1
        weekday = "월화수목금토일".index(match[2])
        ok = max(a, b).weekday() == weekday and (rank - 1) * 7 < days <= rank * 7
        return ok, note + f" 나중 날짜의 요일은 {'월화수목금토일'[max(a, b).weekday()]}요일."
    if re.search(r"다음\s*달|이듬달", fact):
        return abs((b.year - a.year) * 12 + b.month - a.month) == 1, note
    if re.search(r"같은\s*날|날이 같다|당일에", fact):
        return days == 0, note
    spans = list(_SPAN.finditer(fact))
    if len(spans) == 2 and spans[0][0] == "전날" and "전날까지" in fact:
        spans = spans[1:]
    if (len(spans) == 2 and spans[0][2] == "시간" and spans[1][2] == "분"
            and not fact[spans[0].end():spans[1].start()].strip()):
        if m is None or n is None or int(spans[1][1]) >= 60 or re.search(r"분\s*반|초간|분의|분기|[0-9]\s*초", fact):
            return None, ""
        minutes = abs((b - a).days * 1440 + n - m)
        expected = int(spans[0][1]) * 60 + int(spans[1][1])
        return _fits(minutes, expected, fact), note + f" 시각 {m//60:02}:{m%60:02}, {n//60:02}:{n%60:02}. 차이 {minutes}분, 기준 {expected}분."
    if len(spans) != 1:
        return None, ""
    span = spans[0]
    if span[2] in ("분", "시간"):
        if m is None or n is None or re.search(r"시간\s*반|\d분의|\d분기", fact):
            return None, ""
        minutes = abs((b - a).days * 1440 + n - m)
        expected = int(span[1]) * (60 if span[2] == "시간" else 1)
        return _fits(minutes, expected, fact), note + f" 시각 {m//60:02}:{m%60:02}, {n//60:02}:{n%60:02}. 차이 {minutes}분."
    if not re.search(r"전날|이튿날|다음\s*날|뒤|후|앞|이내|일\s*전|모두 세|양일 포함|지났|날짜.{0,12}차이|일 차이", fact):
        return None, ""
    if re.search(r"적어도|최소|최대|이내|미만|이상|이하|초과", fact) and (m is not None or n is not None):
        return None, ""  # elapsed days can differ from calendar days
    expected = int(span[1]) * (7 if span[2] == "주일" else 1) if span[1] else _DAYS.get(span[0].replace(" ", ""), 1)
    if re.search(r"모두 세|양일 포함", fact):
        days += 1
        note += f" 양 끝을 포함하면 {days}일."
    return _fits(days, expected, fact), note


def _ambiguous_limit(fact, rows):
    """A bare 10시 could be morning or evening. Only veto if *both* violate the stated bound."""
    if not _LIMIT.search(fact) or not re.search(r"\d\s*(?:시간|분)", fact):
        return None, ""
    clock = re.compile(r"(?<!\d)(?:[1-9]|1[0-2])시\s*\d{1,2}분")
    if sum(len(clock.findall(text)) for _, _, text in rows) != 1:
        return None, ""
    for i, (author, on, text) in enumerate(rows):
        if not clock.search(text) or re.search("오전|오후|새벽|밤|아침|저녁|낮", text):
            continue
        for period in ("오전 ", "오후 "):
            trial = list(rows)
            trial[i] = (author, on, clock.sub(lambda match: period + match[0], text))
            stamps = [_stamp(row) for row in trial]
            if not all(stamps) or _compare(fact, stamps)[0] is not False:
                return None, ""
        return False, ""
    return None, ""
