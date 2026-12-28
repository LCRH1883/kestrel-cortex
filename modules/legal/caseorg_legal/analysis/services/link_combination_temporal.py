"""Arithmetic notes for two independent Korean sources. A note never makes an offer."""

import re
from dataclasses import dataclass
from datetime import date

from .link_combination_order import _TIME, _UNCERTAIN, _minute
from .link_combination_reasoning import counted_days


@dataclass(frozen=True)
class Comparison:
    matches: bool
    detail: str
    ranked: bool = False
    triggered: bool = False
    completion: str = ""
    paraphrase: bool = False
    semantic: bool = False


_RANK = re.compile(r"(?<![가-힣])첫(?=\s|번째|째)|먼저|가장\s*일찍|최초|마지막|나중|늦게|최후")
_UNCLEAR = re.compile(r"아니|않|예정|계획|추정|취소|보류|변경|연장|유예|예외|무렵|쯤|미정|불명|다면|졌다면|거절|못했")
_ROLLOVER = re.compile(r"이튿날|다음\s*날|전날|자정|밤새|익일|각각의 날|시차|현지|전일")
_TOPIC = re.compile(r"(?<![가-힣A-Za-z0-9])([A-Za-z]|[가-힣A-Za-z0-9]{2,12}?)(?:\s+(?:일행|팀|조))?(?:은|는|이|가|의)?\s*(?:같은\s*날\s*)?$")
_PARTICLE = re.compile(r"(?:에서|으로|에만|에는|이다|였다|이었다|입니다|만|은|는|을|를|이|가|에|의|도)$")


def _subjects(log):
    """Read a list of named clock readings. Keep seconds and reject ties."""
    clocks = list(_TIME.finditer(log))
    if not 2 <= len(clocks) <= 6 or _UNCERTAIN.search(log) or _ROLLOVER.search(log):
        return None
    if len(_DAY.findall(log)) > 1 or re.search(r"\d+일\s*(?:후|전|뒤)|어제|내일", log):
        return None
    times = {}
    start = 0
    for clock in clocks:
        before = log[start:clock.start()]
        label = _TOPIC.search(re.sub(r"(?:낮|밤|새벽)\s*$", "", before))
        if not label or label[1] in times or label[1] in {"시각", "시간", "도착", "출발", "명단", "기록"}:
            return None
        minute = _minute(clock)
        if minute is None:
            if clock[1] or clock[3] or clock[5] or re.search(r"밤\s*$", before):
                return None
            if re.search(r"낮\s*$", before) and clock[2] == "12":
                minute = 720 + int(clock[4] or 0)
            elif re.search(r"오전|새벽", log[:clocks[0].start()]) and "오후" not in log and int(clock[2]) < 12:
                minute = int(clock[2]) * 60 + int(clock[4] or 0)
            else:
                return None
        second = re.match(r"\s*(?::(\d{2})|(\d{1,2})초)", log[clock.end():])
        seconds = int(second[1] or second[2]) if second else 0
        if seconds >= 60 or int(clock[3] or clock[4] or 0) >= 60:
            return None
        times[label[1]] = minute * 60 + seconds
        start = clock.end() + (second.end() if second else 0)
    if len(set(times.values())) == len(times):
        return times


def _terms(text):
    for token in re.findall(r"[가-힣0-9]+", text):
        word = _PARTICLE.sub("", token)
        if len(word) >= 2:
            yield word


def ranking(fact, texts):
    """Identify a unique property in the clause for one timed participant."""
    rank = _RANK.findall(fact)
    if len(rank) != 1 or len(texts) != 2 or any(_UNCLEAR.search(t) for t in (fact, *texts)):
        return None
    if re.search(r"없|미만|이상|이하|초과|넘었|보다|빼고|제외|가장 적|가장 많", fact):
        return None
    for log, account in (texts, texts[::-1]):
        if _TIME.search(account) or not (times := _subjects(log)):
            continue
        # Ignore a heading or a shared verb. Only a distinctive attribute
        # in a clause that explicitly names its owner can identify a winner.
        clauses = re.split(r"[,.;。\n]", account)
        terms = [word for word in _terms(fact) if word not in log
                 and not word.endswith(("다", "한", "된", "던", "어"))]
        # A topic can introduce an entire list. Prefer the last distinctive
        # value in the claim and require it to occur in just one clause.
        parts = [set(_terms(part)) for part in clauses]
        unique = [word for word in terms if sum(word in part for part in parts) == 1]
        if not unique:
            return None
        target = next(part for part, words in zip(clauses, parts) if unique[-1] in words)
        linked = {name for name in times if re.search(
            rf"(?<![가-힣A-Za-z0-9]){name}(?:은|는|이|가|의|로|으로|에만|만|에게|에서|와|과|였고|였다|이다|에는)?(?![가-힣A-Za-z0-9])", target)}
        if len(linked) != 1:
            return None
        ordered = sorted(times, key=times.get)
        first = rank[0].startswith(("첫", "먼저", "가장", "최초"))
        winner = ordered[0 if first else -1]
        detail = "시각순(빠른 순): " + " → ".join(
            f"{name} {times[name]//3600:02}:{times[name]//60%60:02}:{times[name]%60:02}" for name in ordered)
        return Comparison(winner in linked, detail + ". 다른 기록에서 해당 대상의 속성을 확인하세요.", ranked=True)
    return None


_DAY = re.compile(r"(?:\d{4}년\s*)?\d{1,2}월\s*\d{1,2}일|\d{4}-\d\d-\d\d")
_LENGTH = re.compile(r"(?<!\d)([1-9]\d?)\s*(?:달력|역)?일\s*(?:이내|안에|째(?:까지|가|에|\s|$)|차(?:가|에|까지)|동안|내에|간(?=이|은|을|\b))")
_INCLUDE = re.compile(
    r"(?:당일|그날|해당일)(?:부터|[을도은]?\s*포함|[을은]?\s*(?:첫날|제?1일|하루))"
    r"|(?:날|일)[을은도이]\s*(?:첫날|하루로|제?1일(?:째|\s*차|로)|포함|산입(?!하지)|넣어)|초일\s*(?:산입|포함)")
_EXCLUDE = re.compile(
    r"(?:다음\s*날|이튿날|익일)(?:을 시작으로|을 기산일로|부터|[을이]\s*(?:첫날|제?1일|하루))|초일\s*불산입"
    r"|(?:일|날)[을은]\s*(?:세지\s*않고|산입하지\s*않고|빼고|제외(?:하고|한|해))")
_WEEKENDS = re.compile(
    r"(?:주말|토요일과?\s*일요일|토[·ㆍ, ]일(?:요일)?)(?:만|은|을|에만|에 한해)?\s*(?:계산에서|일수에서|날짜 계산에서)?\s*(?:빼|제외|세지|뺀|뺍|빠진다|건너뛰|건너뛸|건너뛴|건너뜁|쉽니|계산을\s*멈)"
    r"|(?:제외하는 날은|제외\s*요일은|넣지\s*않는\s*날은)\s*토요일과\s*일요일(?:로\s*한정|뿐)"
    r"|월(?:요일부터\s*금요일까지|[~∼]금)(?:의\s*날짜)?만\s*(?:세|센)")
_CALENDAR = re.compile(
    r"달력|역일|휴일 구분 없이|휴일도 빠짐없이 센다|휴일도 모두 포함|주말까지 모두 합쳐|(?:주말|토요일과?\s*일요일|토[·ㆍ, ]일(?:요일)?|공휴일)(?:까지|도|을|에도)?\s*(?:모두\s*)?(?:포함|센다|세며|세어|세고|(?:대여\s*)?기간에\s*(?:넣|포함)|하루씩\s*세|(?:대여\s*)?일수에\s*들어)")
_LATE = re.compile(r"넘겼|넘긴|지난|지났|늦었|늦게|초과|기한\s*후|마감\s*후|이미\s*끝")
_TIMELY = re.compile(r"지켰|맞췄|제때|(?:기한|기간|마감일?)\s*(?:이?내|안)|늦지\s*않|넘기지\s*않")
_LIMIT_DAY = re.compile(r"기한|까지|마감|만료|유효")
_COMMON = {"기한", "기간", "당일", "다음", "오늘", "올해", "그해", "주말", "제외", "포함", "마감", "제출", "완료", "접수", "납부", "반납"}


_NUMBER = {word: i for i, word in enumerate("첫 두 세 네 다섯 여섯 일곱 여덟 아홉 열".split(), 1)}
_NTH = re.compile(rf"(?<![가-힣])({'|'.join(_NUMBER)})\s*(?:번째\s*(?:평일|날)|째\s*날)")
_COUNTS = {word: i for i, word in enumerate("하루 이틀 사흘 나흘 닷새 엿새 이레 여드레 아흐레 열흘".split(), 1)}
_NUMBERED_DAY = re.compile(r"제\s*([1-9]\d?)\s*일(?=까지|이|로|에|$)")
_ORDINAL = re.compile(rf"(?<![가-힣0-9])({'|'.join(_COUNTS)})(?=째|간|입니다|이다|\s*(?:이내|안에|동안))")


def has_length(rule):
    return "일주일" in rule or any(pattern.search(rule) for pattern in (_LENGTH, _NUMBERED_DAY, _ORDINAL, _NTH))


def _period(rule, day):
    lengths = [int(n) for n in _LENGTH.findall(_DAY.sub("", rule))]
    count_text = _INCLUDE.sub("", _EXCLUDE.sub("", rule))
    lengths.extend(int(n) for n in _NUMBERED_DAY.findall(count_text))
    lengths.extend(_COUNTS[word] for word in _ORDINAL.findall(rule))
    lengths.extend(_NUMBER[word] for word in _NTH.findall(rule))
    if not lengths and "일주일" in rule:
        lengths.append(7)
    if not lengths:
        if _EXCLUDE.search(rule) or _INCLUDE.search(rule) or re.search(r"\d+일\s*차|며칠|주일|영업일", rule):
            return None
        if _LIMIT_DAY.search(rule) and not re.search(r"\d+\s*일\s*(?:전|후|뒤)|이전|이후|부터", rule):
            return day, day
        return None
    if len(lengths) != 1:
        return None
    start_rule = _CALENDAR.sub("", _WEEKENDS.sub("", rule))
    following = _EXCLUDE.search(start_rule)
    inclusive = _INCLUDE.search(_EXCLUDE.sub("", start_rule))
    skip = bool(_WEEKENDS.search(rule))
    if bool(following) == bool(inclusive) or skip == bool(_CALENDAR.search(rule)):
        return None
    return counted_days(day, lengths[0], bool(inclusive), skip)


def _calendar_day(stamp):
    parts = [int(n) for n in re.findall(r"\d+", stamp)]
    return date(*parts) if len(parts) == 3 else date(2001, *parts)


def _cutoff(rule, act):
    """Minute precision only, with both clocks fully specified or both absent."""
    clocks = [list(_TIME.finditer(t)) for t in (rule, act)]
    if any(re.search(r"정오|자정|새벽|시간대|현지|오전|오후", t) and not group
           for t, group in zip((rule, act), clocks)):
        return None
    if not any(clocks):
        return ()
    if any(len(group) != 1 for group in clocks):
        return None
    if any(_UNCERTAIN.search(t.replace("까지", "")) or re.search(r"\d\s*초|자정|낮|밤|새벽|이후|이전|시차", t)
           for t in (rule, act)):
        return None
    minutes = tuple(_minute(group[0]) for group in clocks)
    return minutes if None not in minutes else None


def _claimed_end(fact, rows):
    """One record defines a period, another dates the trigger, the claim states the end."""
    targets = _DAY.findall(fact)
    if len(targets) != 1 or re.search(r"이전|이후|늦어|연장|당겨|요일|앞당", fact) or not re.search(r"마감|기한|마지막\s*날|만료", fact):
        return None
    if any(_UNCLEAR.search(_EXCLUDE.sub("", t)) or _TIME.search(t) for t in (fact, *(r[2] for r in rows))):
        return None
    for (_, _, rule), (_, _, report) in (rows, rows[::-1]):
        stamps = _DAY.findall(report)
        if len(stamps) != 1 or _DAY.search(rule) or not has_length(rule):
            continue
        if re.search(r"영업일|공휴일.{0,5}(?:제외|빼|쉬)|연휴.{0,5}제외|주말에\s*해당|연기", rule):
            continue
        explicit = bool(re.match(r"\d{4}", stamps[0]))
        if re.search(r"예상|하기로|겠|해야|이전|이후|무렵|자정", report):
            continue
        if not explicit and (_WEEKENDS.search(rule) or re.match(r"\d{4}", targets[0])):
            continue
        # Require an exact shared subject, allowing 날짜 labels such as
        # '폐막일' to refer to the reported action '폐막했다'.
        words = set(_terms(_DAY.sub("", rule))) - _COMMON
        stems = {word.removesuffix("일") for word in words}
        if not any(re.search(rf"(?<![가-힣]){w}(?:일|했|하|을|를|이|가|은|는|의|에|\b)", report)
                   for w in stems if len(w) >= 2 and w.isalpha()):
            continue
        try:
            trigger = _calendar_day(stamps[0])
            target = _calendar_day(targets[0])
        except ValueError:
            continue
        period = _period(rule, trigger)
        if not period:
            continue
        start, end = period
        if not explicit and trigger.month <= 2 < end.month:
            continue
        matches = (target.month, target.day) == (end.month, end.day)
        if re.match(r"\d{4}", targets[0]):
            matches = target == end
        if "다음 해" in fact:
            matches = matches and end.year == trigger.year + 1
        fmt = "%Y-%m-%d" if explicit else "%m월 %d일"
        return Comparison(matches, f"첫 산입일 {start.strftime(fmt)}, 마지막 날 {end.strftime(fmt)}. 기산 근거를 확인하세요.")
    return None


def calendar(fact, rows):
    """Compare one written limit and one recorded act for a shared subject."""
    if len(rows) != 2:
        return None
    if _DAY.search(fact):
        return _claimed_end(fact, rows)
    if not re.search(r"마감|기한|기간", fact):
        return None
    late, timely = bool(_LATE.search(fact)), bool(_TIMELY.search(fact))
    if late == timely or re.search(r"\d|하루|이틀|당일|정확히|못했|아니", fact):
        return None
    for (_, _, rule), (_, _, act) in (rows, rows[::-1]):
        if any(_UNCLEAR.search(t) for t in (rule, act)):
            continue
        if re.search(r"영업일|휴무|공휴일(?!\s*(?:을\s*)?포함)|평일|근무일|이월|자정|정오", rule):
            continue
        if not re.search(r"시각은|했|완료|냈|하였|됐다|받았|왔|줬|도착했다|었다|되었|갔다", act):
            continue
        if _LENGTH.search(act) or re.search(r"하기로|할\s*것|해야|예상|다가오|겠", act):
            continue
        # A date, a generic action or the question alone cannot join sources.
        common = set(_terms(_DAY.sub("", rule))) & set(_terms(_DAY.sub("", act)))
        if not any(word not in _COMMON and not re.search(r"\d", word) for word in common):
            continue
        if len(_DAY.findall(rule)) != 1 or len(_DAY.findall(act)) != 1:
            continue
        pair = [_DAY.search(text)[0] for text in (rule, act)]
        explicit = all(re.match(r"\d{4}", stamp) for stamp in pair)
        if not explicit and any(re.match(r"\d{4}", stamp) for stamp in pair):
            continue
        # A yearless comparison must be independent of the year. Never
        # infer a weekday or leap day from the file creation timestamp.
        try:
            day, done = (_calendar_day(stamp) for stamp in pair)
        except ValueError:
            continue
        period = _period(rule, day)
        counted = has_length(_DAY.sub("", rule))
        if _WEEKENDS.search(rule) and not re.search(r"\d{4}(?:년|-)", rule):
            continue
        clocks = _cutoff(rule, act)
        if clocks is None or not period or (counted and (done < day or clocks)):
            continue
        start, end = period
        if not explicit:
            first, last = min(day, done), max(day, done, end)
            if first.month <= 2 < last.month or last.year != first.year or (last-first).days > 180:
                continue
        fmt = "%Y-%m-%d" if explicit else "%m월 %d일"
        deadline, completed = end.strftime(fmt), done.strftime(fmt)
        exceeded = done > end
        if clocks:
            cutoff, actual = clocks
            deadline += f" {cutoff//60:02}:{cutoff%60:02}"
            completed += f" {actual//60:02}:{actual%60:02}"
            exceeded = (done, actual) > (end, cutoff)
        relation = "마감 이내" if not exceeded else "기한 초과"
        detail = f"마감 {deadline}, 실행 {completed}, {relation}. 동일한 대상과 의무인지 확인하세요."
        if counted:
            detail = f"첫 산입일 {start.strftime(fmt)}. " + detail
        return Comparison(exceeded == late, detail)
    return None
