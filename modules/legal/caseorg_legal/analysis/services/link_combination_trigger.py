"""Associate a Korean counting rule with the dated act that starts its clock."""

import re

from .link_combination_objects import alternatives, canonical, incompatible_medium, object_conflict
from .link_combination_performance import related_completion
from .link_combination_values import people
from .link_combination_reference import referenced_completion
from .link_combination_temporal import (
    Comparison, _DAY, _EXCLUDE, _INCLUDE, _LATE, _TIMELY, _calendar_day, _claimed_end, _period, has_length,
)

# Keep distinct stages distinct even when they refer to the same item.
_ACTIONS = {
    "교체": r"교체", "작성": r"작성", "배포": r"배포", "정산": r"정산",
    "선정": r"선정", "채취": r"채취", "지시": r"지시", "공지": r"공지(?![를을]?\s*게시)",
    "교정": r"교정(?!쇄)", "귀항": r"귀항", "환급": r"환급", "배부": r"배부",
    "폐장": r"폐장", "개점": r"개점", "발견": r"발견", "신고": r"신고",
    "업로드": r"업로드|올렸|올린|올립|올려야", "다운로드": r"다운로드|내려받", "전달": r"전달", "전송": r"전송",
    "발송": r"발송|발신|보냈|보낸|송부|부쳤|부친",
    "수령": r"수령(?!인)|수신(?!인)|(?<![가-힣])받(?:은|았|음|으신)|전달받|건네받",
    "도착": r"도착|도달",
    "배달": r"배달|배송\s*(?:완료|종료)",
    "접수": r"접수", "제출": r"제출", "신청": r"신청", "승인": r"승인|허가",
    "요청": r"요청", "등록": r"등록", "확정": r"확정", "계약": r"계약\s*체결",
    "발급": r"발급", "발행": r"발행", "통지": r"통지|통보|알렸|알린",
    "반송": r"반송", "발효": r"발효", "수리": r"수리",
    "납부": r"납부|납입", "결제": r"결제", "입금": r"입금|계좌[로에]\s*들어온", "지급": r"지급|송금",
    "반납": r"반납|반환|돌려줬|돌려준", "회신": r"회신|답변|응답", "환불": r"환불",
    "이수": r"교육\s*완료|이수", "착수": r"착수", "출발": r"출발", "출항": r"출항",
    "회수": r"회수", "예약": r"예약", "제작": r"제작", "반입": r"반입",
    "공개": r"공개", "보고": r"보고", "배정": r"배정", "결정": r"결정",
    "개시": r"개시|시작", "종료": r"종료|끝났|끝난|마쳤|마치고|마친", "준공": r"준공",
    "검수": r"검수", "검사": r"검사", "점검": r"점검", "인도": r"인도",
    "인수": r"인수", "입고": r"입고", "출고": r"출고", "대여": r"대여|빌렸|빌린",
    "설치": r"설치", "개통": r"개통", "게시": r"게시", "공고": r"공고",
    "입항": r"입항", "퇴원": r"퇴원", "수락": r"수락", "귀국": r"귀국",
    "철수": r"철수", "반출": r"반출", "개최": r"개최", "폐막": r"폐막", "입장": r"입장",
    "결재": r"결재", "서명": r"서명|날인", "발주": r"발주", "주문": r"주문", "확인": r"확인",
    "송달": r"송달", "개봉": r"개봉", "납품": r"납품", "발표": r"발표",
}
_PATTERNS = {name: re.compile(rf"(?:{pattern})(?!서[를는가에의]?\b|증|번호|양식|\s*보고서|\s*명단|\s*요청서)") for name, pattern in _ACTIONS.items()}

# These alternatives describe performance, not necessarily the event starting
# a clock. In particular 내다 needs an object to separate filing from payment.
_PHRASES = {
    "게시": r"게재|게시판에\s*붙였",
    "전송": r"송신|이메일로\s*보냈|메일로\s*보냈",
    "배달": r"배송을\s*마쳤|가져다\s*줬",
    "제출": r"제출처에\s*냈|제출함에\s*넣었",
    "공지": r"공고했|알렸|알린|알려야",
    "수거": r"수거|거둬들였|거두어들였",
    "회수": r"거둬들였|돌려받았",
    "회신": r"답장|답신|회답|답(?:을|변을)\s*(?:보냈|보낸|보내|줬|주었|했다|드렸)",
    "반납": r"돌려주었|돌려주는|돌려줘야|돌려드린|되돌려\s*(?:줬|준|주었)|돌려드렸|반납함에\s*넣었",
    "전달": r"건넸|건넨|건네는|건네야|전해줬|건네줬|건네주었|전해\s*(?:줬|준|주었|드렸)|넘겨줬",
    "발송": r"보내었|보냄|보내야|보내는|발송함|우송|우편으로\s*보냈",
    "배포": r"나눠\s*(?:줬|준|주었)|나누어\s*주었|배부",
    "교체": r"갈아\s*(?:끼웠|끼운|줬)|바꿔\s*(?:달았|끼웠)|새것으로\s*바꿨",
    "삭제": r"삭제|지웠|지운|지움",
    "서명": r"사인했|서명을\s*마쳤|서명란에\s*이름을\s*썼",
    "이수": r"수료|교육을\s*(?:다\s*)?(?:마쳤|끝냈)",
    "철거": r"철거|뜯어냈|해체했",
    "환불": r"환급|돈을\s*돌려줬|대금을\s*돌려줬",
    "입금": r"계좌에\s*(?:돈을\s*)?넣었|계좌에\s*들어왔",
    "지급": r"이체했|송금했|지불했",
    "업로드": r"올려\s*놓았|올려뒀|올려놓은",
    "다운로드": r"다운받|다운\s*받",
}
_OBJECTS = {
    "납부": r"금|료|비|세|요금|대금|회비|벌금|과태료",
    "제출": r"서|명부|목록|서류|원고|자료|명단|문서|과제|초안|최종본|증빙|사본|도면|양식|내역|신청서|배치도|보고서|계획서|표",
    "게시": r"게시판|누리집|홈페이지|공지란|게시물",
}
_ALTERNATIVES = {name: re.compile(pattern) for name, pattern in _PHRASES.items()}
_GIVE = re.compile(r"(?<![가-힣])(?:냈|낸|냄|내었|내는|내야|내세|내십)")
_POST = re.compile(r"올렸|올린|올려\s*놓았|올려야")


def _alternative(name, text):
    if name in _OBJECTS:
        if not re.search(rf"(?:{_OBJECTS[name]})(?:을|를|은|는|에|이|가)?(?=\s|$)", text):
            return _ALTERNATIVES.get(name)
        if name == "게시":
            return _POST if _POST.search(text) else _ALTERNATIVES[name]
        return _GIVE if _GIVE.search(text) else _ALTERNATIVES.get(name)
    return _ALTERNATIVES.get(name)


def _duties(text):
    found = _actions(text)
    for name in _ALTERNATIVES.keys() | _OBJECTS.keys():
        alt = _alternative(name, text)
        if alt and alt.search(text):
            found.add(name)
    return found


_BREAK = re.compile(r"[.;,/。\n|ㆍ→]|(?<=마치고)\s+(?=\d)|(?<=[했였됐었았냈왔줬쳤])(?:고|으며)\s+|(?:하였으며|하고|되고|한 뒤|한 후)\s+")
_UNRESOLVED = re.compile(r"(?<!공)연장|예외|공휴일.{0,6}(?:제외|빼|쉬)|영업일|휴무|이월|유예|단서|변경된|다만|별도|\d\s*시(?=\s|[에부까경쯤분.]|\d|$)|\d:\d")
_PENDING = re.compile(r"예정|예상|미완료|미제출|미납|미처리|못했|못하|실패|불발|준비\s*중|진행\s*중|할\s*(?:계획|것|예정)|검토\s*중|"
                       r"계획(?!서|\s*제출)|접수증|반려|정정|무효|보류|철회|거부|"
                       r"다시|재발송|재접수|추정|취소(?![가를]?\s*(?:공지|의결|신청|결정|통지|승인|확정|[·]))|미정|않|아니|거절|"
                       r"경우|해야|하기로|하겠|무렵|이전|이후|전날|다음\s*날|이튿날")
_CLAIM = re.compile(r"제때|제시간에|기한|마감|시한|마지막\s*날|만료|기간|늦|지켰|넘겼|준수")


def _actions(text):
    return {name for name, pattern in _PATTERNS.items() if pattern.search(text)}


def _trigger(rule):
    """Find the action directly qualified by 'on that day' or 'the following day'."""
    rule = re.sub(r"배송이\s*끝난", "배송 완료", rule)
    quoted = re.findall(r"""[‘“「'"]([가-힣0-9 ]{2,30})[’”」'"]\s*(?=당일|다음\s*날|이튿날|익일)""", rule)
    if quoted:
        return quoted[0] if len(quoted) == 1 else None
    starts = []
    for marker in (*_INCLUDE.finditer(rule), *_EXCLUDE.finditer(rule)):
        before = rule[:marker.start()].rstrip()
        before = re.sub(r"(?:날의|당일은|일은|당일을)\s*$", "", before)
        for name, pattern in _PATTERNS.items():
            for match in pattern.finditer(before):
                tail = before[match.end():]
                # In "검수를 마친", the specific completed act is inspection.
                # Do not also count the auxiliary verb as an unrelated end.
                if match[0] == "마친" and any(
                    re.search(rf"{specific.pattern}[을를]?\s*$", before[:match.start()])
                    for specific in _PATTERNS.values()
                ):
                    continue
                if re.fullmatch(r"(?:을|를|이|가)?\s*(?:하|하신|한|된|완료|완료된|완료한|을?\s*마친|하면|으신|은)?\s*(?:날짜|날|일)?", tail):
                    starts.append(name)
    return starts[0] if len(set(starts)) == 1 else None


def _log(text, trigger):
    """Do not attach a date across a clause boundary or select among repeated acts."""
    entries = []
    for part in _BREAK.split(text):
        stamps = _DAY.findall(part)
        if not stamps:
            continue
        if len(stamps) != 1 or _PENDING.search(part):
            return []
        try:
            stamp = stamps[0]
            if not re.match(r"\d{4}", stamp):
                # A later month/day may inherit the year only inside one
                # same-year log. Never guess across a possible New Year.
                if not entries or len({d.year for d, _, _ in entries}) != 1:
                    return []
                stamp = f"{entries[0][0].year}년 {stamp}"
                if abs((_calendar_day(stamp) - entries[0][0]).days) > 180:
                    return []
            day = _calendar_day(stamp)
        except ValueError:
            return []
        actions = _actions(part)
        if trigger and re.search(rf"(?<![가-힣0-9]){re.escape(trigger)}(?:일|은|는|을|를|에|이|가)?(?![가-힣0-9])", part):
            actions.add(trigger)
        entries.append((day, actions, part))
    return entries


_YMD = re.compile(r"(?<!\d)(\d{4})\s*([./])\s*(\d{1,2})\s*\2\s*(\d{1,2})(?!\d)(?:\.(?=에|로|[ \t]+[가-힣]))?")


def _date_text(text):
    """Protect separators inside numeric dates before splitting log entries."""
    return _YMD.sub(lambda m: f"{m[1]}-{int(m[3]):02}-{int(m[4]):02}", text)


def _log_dates(text):
    """Resolve short day entries only after a full date in the same month."""
    # A dotted month/day must start a log entry.
    text = re.sub(r"(?:(?<=[→;\n])|(?<=\. ))(\d{1,2})[.]\s*(\d{1,2})[.]\s+(?=[가-힣])",
                  r"\1월 \2일 ", text)
    first = _DAY.search(text)
    if not first or not re.match(r"\d{4}", first[0]):
        return text
    try:
        anchor = _calendar_day(first[0])
    except ValueError:
        return text
    seen = _DAY.findall(text)
    if len(seen) != 1 or re.search(r"지난|다가오는|내달|다음\s*달|익월|전월|이듬해|이전|이후", text):
        return text
    rest = text[first.end():]

    def expand(match):
        n = int(match[1])
        if anchor.day <= n <= 31:
            return f"{anchor.year}년 {anchor.month}월 {n}일"
        return match[0]

    rest = re.sub(r"(?:(?<=\. )|(?<=, )|(?<=\n)|(?<=뒤인 )|(?<=→ ))(\d{1,2})일(?=에?\s+[가-힣])(?!에?\s+(?:동안|후|전|뒤|이내|내에|간|째|차례))", expand, rest)
    return text[:first.end()] + rest


def triggered_deadline(fact, rows, *, interpret=None):
    """Cross-check two documents with one explicit rule and a multi-date activity log."""
    fact = _date_text(fact)
    if len(rows) != 2 or not (_CLAIM.search(fact) or _DAY.search(fact)) or _UNRESOLVED.search(fact):
        return None
    for (_, _, rule), (_, _, report) in (rows, rows[::-1]):
        report = _log_dates(_date_text(report))
        rule = _date_text(rule)
        dates = _DAY.findall(report)
        if _DAY.search(rule) or not 1 <= len(dates) <= 8:
            continue
        if not has_length(rule):
            continue
        if incompatible_medium(fact, report):
            return Comparison(False, "")
        if len(dates) == 2 and not _UNRESOLVED.search(rule + " " + report):
            candidate = related_completion(fact, rule, _log(report, ""))
            if candidate is not None:
                return candidate
        trigger = _trigger(rule)
        if not trigger:
            if (len(dates) == 2 and not _UNRESOLVED.search(rule + " " + report)
                    and ("기준일" in rule or "기산일" in rule)):
                return referenced_completion(rule, _log(report, ""), fact)
            continue
        if len(dates) == 1:
            # The single-date reader also checks the object. Do not let a
            # common object turn a dispatch day into a day of receipt.
            observed = _actions(report)
            if trigger not in observed:
                if trigger == "수령" and observed & {"인도", "배달", "도착", "인수"}:
                    continue
                if observed:
                    return Comparison(False, "")
                continue
            if _PENDING.search(report):
                return Comparison(False, "")
            if result := _claimed_end(fact, rows):
                return result
            continue
        exceptions = re.sub(r"연장(?:하지\s*않|은?\s*없|하는\s*일은\s*없)", "", rule)
        if _UNRESOLVED.search(exceptions) or _UNRESOLVED.search(report):
            return Comparison(False, "")
        # An unbound day could belong to a different action in the same clause.
        if re.search(r"(?<!\d)\d{1,2}일(?:에)?\s", _DAY.sub("", report)):
            return Comparison(False, "")
        entries = _log(report, trigger)
        days = [day for day, actions, _ in entries if trigger in actions]
        if not days and len(entries) == 2 and interpret:
            # Absence from the action dictionary is not a contradiction.
            # Repeated, cancelled or ambiguous entries remain excluded.
            return interpret(fact, rows) or Comparison(False, "")
        if len(days) != 1:
            return Comparison(False, "")
        period = _period(rule, days[0])
        if not period:
            return Comparison(False, "")
        start, end = period
        detail = f"기준 사건 {trigger} {days[0]}, 첫 산입일 {start}, 마지막 날 {end}."
        targets = _DAY.findall(fact)
        if targets:
            if len(targets) != 1 or re.search(r"이전|이후|넘겼|늦(?!어도)|요일|실제|아니|않", fact):
                return None
            try:
                target = _calendar_day(targets[0])
            except ValueError:
                return Comparison(False, "")
            explicit_year = re.match(r"\d{4}", targets[0])
            matches = end == target if explicit_year else (end.month, end.day) == (target.month, target.day)
            if "다음 해" in fact or "이듬해" in fact:
                matches = matches and end.year == days[0].year + 1
            return Comparison(matches, detail, triggered=True)
        late = bool(_LATE.search(fact) or re.search(r"기한을?\s*어겼|지연됐다|넘겨|지나서", fact))
        timely = bool(_TIMELY.search(fact) or re.search(r"지킨|준수했|제시간에|마감에\s*맞았|기한에\s*맞게|시한\s*(?:내|안)", fact))
        if late == timely or re.search(r"하루|이틀|\d+\s*일|정확히|못했|아니|지키지|준수하지|늦지(?!\s*않게)", fact):
            return None
        duties = (_actions(fact) & _actions(rule)) - {trigger}
        if not duties:
            duties = (_duties(fact) & _duties(rule)) - {trigger}
        if "접수" in duties and re.search(r"(?:신청|요청).{0,20}접수", rule):
            duties -= {"신청", "요청"}
        # A nominal verb with the same stem in all three places can also
        # identify the duty, e.g. 예약해야 / 예약한 / 예약했다.
        predicates = {v for v in re.findall(r"(?<![가-힣])([가-힣]{2,8})(?:해야|할\s*수\s*있는)", rule)
                      if re.search(rf"(?<![가-힣]){v}(?:한|했|하|은|이|을|\b)", fact)}
        if len(predicates) == 1:
            duty = predicates.pop()
        elif len(duties) == 1:
            duty = duties.pop()
        else:
            return None
        completed = [(day, part) for day, actions, part in entries
                     if trigger not in actions and _duty_hits(duty, part)]
        if not completed and len(entries) == 2 and interpret and days[0] == min(day for day, _, _ in entries):
            return interpret(fact, rows) or Comparison(False, "")
        if len(completed) != 1:
            return Comparison(False, "")
        actual, clause = completed[0]
        if object_conflict(fact + " " + rule, clause):
            return Comparison(False, "")
        if actual < days[0] or not _completed(duty, clause, rule, fact):
            return Comparison(False, "")
        offset = (actual - end).days
        for required, recorded in alternatives(rule, clause)[:2]:
            detail += f" 대상 대조: 규칙 ‘{required}’, 기록 ‘{recorded}’. 수식어와 판본 확인."
        # When the log uses a different expression, point to the exact words.
        # The reader still has to verify the object and stage in both sources.
        hit = _duty_hits(duty, clause)[0]
        if duty in _ALTERNATIVES or duty in _OBJECTS:
            if duty not in hit[0] and not (duty in _PATTERNS and _PATTERNS[duty].search(hit[0])):
                detail += f" 규칙의 {duty}와 기록의 ‘{hit[0]}’가 같은 대상의 같은 행위인지 대조."

        # An exact quoted event label already ties the log to the rule.
        # Preserve the original numeric comparison for overdue labelled entries.
        if late and re.search(rf"""[‘“「'"]{re.escape(trigger)}[’”」'"]""", rule):
            detail += f" 실제 {duty} {actual} ({offset:+d}일)."
            return Comparison(offset > 0, detail, triggered=True)
        relation = "마지막 허용일 당일" if offset == 0 else f"마지막 허용일 {abs(offset)}일 {'후' if offset > 0 else '전'}"
        detail += f" 실행 기록: {duty} {actual}, {relation}."
        return Comparison((offset > 0) == late, detail, triggered=True, completion="late" if late else "timely")
    return None


def _duty_hits(duty, text):
    stem = _PATTERNS.get(duty) or re.compile(rf"(?<![가-힣]){re.escape(duty)}(?=한|했|하|됨|완료|일|은|이|을|를|\b)")
    hits = list(stem.finditer(text))
    other = _alternative(duty, text)
    if other:
        hits.extend(m for m in other.finditer(text)
                    if all(m.end() <= h.start() or h.end() <= m.start() for h in hits))
    return hits


def _completed(duty, clause, rule, fact):
    """A dated request or an action on another object is not performance."""
    hits = _duty_hits(duty, clause)
    if len(hits) != 1:
        return False
    hit = hits[0]
    if re.search(r"(?:작성|준비|검토|발송|전송|제출|반납|접수)\s*(?:요청|대기|예고|준비|지시|예정|전\b)|(?:초안|가안)\s*(?:작성|저장)", clause[hit.start():]):
        return False
    if re.search(r"미실행|미발송|미회신|미반납|안\s*(?:냈|보냈|했|줬)|못\s*(?:냈|보냈|했|줬)|초안만|작성만", clause):
        return False
    if re.match(r"(?:을|를|이|가)?\s*(?:요청|지시|계획|준비|기한|마감|독촉|대기|여부|필요|예고|권고|시도|중단|취소|안내|예정|대상|촉구|약속|용|전\b|할|하기)", clause[hit.end():]):
        return False

    def subjects(text):
        names = people(text)
        return {name for name in names if re.search(rf"{re.escape(name)}(?:씨|님)?[이가은는]\s", text)}

    groups = re.compile(r"(?<![가-힣])([가-힣0-9]{1,8}(?:반|조|팀|부서|지점|분관))[이가은는]\s")
    claimed_groups, recorded_groups = set(groups.findall(fact)), set(groups.findall(clause))
    if claimed_groups and recorded_groups and claimed_groups.isdisjoint(recorded_groups):
        return False
    claimed, recorded = subjects(fact), subjects(clause)
    if claimed and recorded and claimed.isdisjoint(recorded):
        return False
    # Compare explicit direct objects immediately before the verb. Ignore
    # omitted objects and leave paraphrases without particles to the reader.
    objects = set()
    for text in (clause, rule, fact):
        for verb in _duty_hits(duty, text):
            before = _DAY.sub("", text[:verb.start()])
            obj = re.search(r"([가-힣A-Za-z0-9]+)[을를]\s*(?:에\s*)?(?:제때|기한\s*(?:내|안|후)에?)?\s*$", before)
            if obj and obj[1] not in {"기한", "마감", "기간", "날", "당일"}:
                objects.add(canonical(obj[1]))
    return len(objects) <= 1
