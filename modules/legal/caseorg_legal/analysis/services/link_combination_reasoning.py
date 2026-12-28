"""Explicit joins and calendar rules for a pair of independent Korean records."""

import re
from dataclasses import dataclass
from datetime import timedelta

from .link_combination_bridge import keys
from .link_combination_values import dates

_LIMIT = re.compile(r"(?<!\d)([1-9]\d?)\s*일\s*(?:이내|안에)")
_START = re.compile(r"당일(?:부터|을 포함)|다음\s*날부터|이튿날부터")
_SKIP = re.compile(r"토요일과 일요일만 (?:빼고|제외)|주말만 (?:빼고|제외)")
_COUNT = re.compile(r"주말(?:도|을)? 포함|토요일과 일요일(?:도|을)? 포함|달력일")
_AMBIGUOUS = re.compile(r"공휴일|휴일|연장|유예|영업일|시간|\d시|\d:\d|예정|철회|아니|않|취소|거절|계획|정정|예외")
_ACTIONS = tuple(re.compile(x) for x in (
    "반납|돌려줘|돌려줬|반환", "발송|보내야|보냈", "신청", "납부|내야|냈다|납입", "제출",
    "등록", "접수", "회수", "이체", "환불", "청구", "통보", "찾아가|찾아갔",
))


@dataclass(frozen=True)
class Deadline:
    rule: int
    start: str
    end: str
    completed: str
    within: bool

    def note(self, reverse):
        which = 3 - self.rule if reverse else self.rule
        return (f"기록 {which} 규칙: 첫 산입일 {self.start}, 마지막 허용일 {self.end}. "
                f"기록 {3-which} 실행일 {self.completed}. 같은 대상과 의무인지 원문으로 확인하세요.")


def counted_days(trigger, count, include_trigger, skip_weekends):
    """First and last counted days, only for explicit calendar or weekend rules."""
    if not 1 <= count <= 99:
        return None
    try:
        day = trigger if include_trigger else trigger + timedelta(days=1)
        for index in range(count):
            if index:
                day += timedelta(days=1)
            while skip_weekends and day.weekday() >= 5:
                day += timedelta(days=1)
            if index == 0:
                start = day
        return start, day
    except OverflowError:
        return None


def deadline(fact, rows):
    """Only compute a written rule with an explicit start and weekend convention."""
    if len(rows) != 2 or not re.search(r"기한 (?:안|내)|기한을 지켰|기한 이내", fact):
        return None
    if any(_AMBIGUOUS.search(t) for t in (fact, rows[0][2], rows[1][2])):
        return None
    for i, (_, on, rule) in enumerate(rows):
        _, other_day, actual = rows[1-i]
        limits, starts = list(_LIMIT.finditer(rule)), _START.findall(rule)
        if len(limits) != 1 or len(starts) != 1 or _LIMIT.search(actual):
            continue
        skip = bool(_SKIP.search(rule))
        if skip == bool(_COUNT.search(rule)):
            return None
        limit = limits[0]
        duty = rule[limit.end():]
        if not any(a.search(duty) and a.search(actual) for a in _ACTIONS):
            return None
        if not re.search(r"했|냈|줬|갔|완료|됐|하였", actual):
            return None
        # The name of the object must match, not just the verb.
        if not any(word in actual for word in re.findall(r"(?<![가-힣])([가-힣]{2,10})[을를](?![가-힣])", duty)):
            return None
        trigger, result = dates(rule, on), dates(actual, other_day)
        if len(trigger) != 1 or len(result) != 1 or trigger[0][0] != trigger[0][1] or result[0][0] != result[0][1]:
            return None
        day, completed = trigger[0][0], result[0][0]
        period = counted_days(day, int(limit[1]), starts[0].startswith("당일"), skip)
        if not period:
            return None
        start, day = period
        if completed < trigger[0][0]:
            return None
        return Deadline(i + 1, str(start), str(day), str(completed), completed <= day)
    return None


def shared_detail(fact, rows):
    """A repeated detail absent from the question can join the two sources."""
    if len(rows) != 2:
        return ""
    left, right = (row[2] for row in rows)
    # A shared location or description is enough to retrieve a candidate,
    # but not to retry a failed vote. Require an object or explicit label.
    # An object can be marked in one sentence and stand alone in a list in the other.
    def terms(text):
        return set(keys(text)) | set(re.findall(r"(?<![가-힣])[가-힣]{3,10}(?![가-힣])", text))

    common = terms(left) & terms(right)
    words = [word for word in common if word not in fact and (
        any(c.isdigit() for c in word)
        or re.search(rf"(?<![가-힣]){re.escape(word)}[을를](?![가-힣])", left + " " + right)
        or re.search(rf"[‘“「'\"]{re.escape(word)}[’”」'\"]", left + " " + right)
    )]
    if not words:
        return ""
    return "두 기록에 모두 있는 단서: " + ", ".join(sorted(words)[:4])


def stated_due_date(fact, rows):
    """Compare dates only for one completed act and one explicit calendar deadline for the same object."""
    if len(rows) != 2 or any(_AMBIGUOUS.search(t) for t in (fact, *(r[2] for r in rows))):
        return None, ""
    relation = re.search(r"(?:기한|마감일?)(?:을|를)?\s*(지켰|넘겼|당일|하루 전|(?:바로 )?다음 날|전이)(?:다|이다|었다)?[.]?$", fact)
    if not relation:
        return None, ""
    for i, (_, on, rule) in enumerate(rows):
        _, other, report = rows[1-i]
        match = re.search(r"([가-힣]{2,})\s*(제출|납부|반납|등록|신청)\s*(?:마감일|기한)(?:은|는|:|：)\s*", rule)
        if not match or not all(term in fact for term in match.groups()):
            continue
        if re.search(r"이후|이전|무렵|당초|연기|예상|취소|추정|(?:하루|이틀|\d+일)\s*(?:전|뒤|후)", report):
            continue
        if not re.search(rf"(?<![가-힣]){match[1]}[을를]?\s*(?:{match[2]}했|냈다)", report):
            continue
        if not re.fullmatch(r"(?:\d{4}년\s*)?\d{1,2}월\s*\d{1,2}일(?:이다|입니다)?[.]?\s*|\d{4}-\d{2}-\d{2}[.]?", rule[match.end():]):
            continue
        due, done = dates(rule, on), dates(report, other)
        if len(due) != 1 or len(done) != 1 or any(a != b for a, b in due + done):
            continue
        delta = (done[0][0] - due[0][0]).days
        ok = {"지켰": delta <= 0, "넘겼": delta > 0, "당일": delta == 0, "하루 전": delta == -1,
              "다음 날": delta == 1, "바로 다음 날": delta == 1, "전이": delta < 0}
        return ok[relation[1]], f"마감일 {due[0][0]}, 실행일 {done[0][0]}. 실행일에서 마감일을 뺀 값은 {delta}일."
    return None, ""
