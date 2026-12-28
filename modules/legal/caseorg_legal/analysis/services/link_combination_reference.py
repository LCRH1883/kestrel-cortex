"""Korean rules defining the reference day separately from the counting rule."""

import re

from .link_combination_objects import alternatives, canonical, object_conflict
from .link_combination_temporal import Comparison, _DAY, _LATE, _TIMELY, _period

_DEFINITION = re.compile(
    r"^([^.;\n]{2,60}?)(?:을|를|이|가|은|는)\s*(기준일|기산일)"
    r"(?:로\s*(?:삼|정|한|잡|보)|이(?:다|며|고|라|습니다))[^.;\n]{0,12}[.;\n]\s*")
# Keep the direction of each equivalence. Receipt of a request can start a
# response clock, whereas dispatch alone cannot establish that receipt.
_START = (
    (r"수령|인수|받은", r"수령|인수|받았|받음|건네받았"),
    (r"접수", r"접수|(?:요청|신청|주문|의뢰)(?:을|를)?\s*받았"),
    (r"종료|완료", r"종료|마쳤|완료|끝냈|끝났|폐막"),
    (r"확정|결정", r"확정|결정"),
    (r"개시|첫날", r"개시|시작|들어갔"),
    (r"반입", r"반입|들여왔"),
    (r"입고|도착", r"입고|도착|받았"),
    (r"설치", r"설치했|설치\s*완료"),
    (r"마감", r"마감"),
)
# Only use a completion expression in the context of its stated duty.
_FINISH = (
    (r"철거|제거", r"제거했|철거했|떼어냈|걷어냈"),
    (r"개시", r"시작했|열었|개시했"),
    (r"납부", r"납입했|납부했|요금을\s*냈"),
    (r"발송|송부|전송", r"발송했|송부했|전송했|보냈"),
    (r"전달|인도|납품", r"전달했|인도했|납품했|건넸|넘겼"),
    (r"게시|공개", r"게시했|공개했|올렸"),
    (r"회신", r"회신했|답장했|답장을\s*보냈"),
    (r"배포|배부", r"배포했|배부했|나눠\s*줬"),
    (r"반납|반환", r"반납했|반환했|돌려줬"),
    (r"조정", r"조정했|맞췄"),
    (r"점검|검사", r"점검했|검사했|검사를\s*마쳤"),
    (r"부착|설치", r"부착했|설치했|붙였|달았"),
    (r"기재|입력", r"기재했|입력했|기록했|써넣었"),
    (r"교체", r"교체했|갈았|갈아\s*끼웠"),
    (r"공지|통지", r"공지했|통지했|알렸"),
    (r"회수", r"회수했|거둬들였|가져갔"),
    (r"송금|지급", r"송금했|지급했|이체했"),
    (r"배송|배달", r"배송했|배달했"),
    (r"제출", r"제출했|(?<![가-힣])냈"),
)
_UNFINISHED = re.compile(r"기로\s*(?:했|결정)|예정|계획|미완|착수|준비|시작했|승인했|날짜를\s*정|일부만|에게만|대신|아직|못했")
_GROUP = re.compile(r"([가-힣]{2,8})\s+(?:팀|반|조)(?:이|은|는|에서|의)\s")


def _related(pairs, required, observed):
    return any(re.search(a, required) and re.search(b, observed) for a, b in pairs)


def _terms(text):
    # Adjacent syllables preserve shared nouns inside compounds despite case endings.
    words = re.findall(r"[가-힣]{2,}", text)
    return {word[i:i+2] for word in words for i in range(len(word)-1)} - {
        "했다", "었다", "였다", "한다", "에게", "에서", "으로", "하는", "일에", "일을", "졌다"}


_QUALIFIERS = (
    r"공식", r"홈페이지|누리집", r"내부", r"외부", r"원본", r"사본", r"최종본",
    r"번호", r"이름|성명", r"전원|전부|전체", r"지붕|옥상", r"앞면|전면", r"뒷면|후면",
)
_OBJECT = re.compile(r"([가-힣]{2,})[을를]\s*(?:새것으로\s*)?(?:교체|갈았|반납|반환|돌려줬)")
_REQUIRED = re.compile(r"([가-힣]{2,})\s+(?:교체|반납|반환)")


def _consistent(required, clause):
    for pattern in _QUALIFIERS:
        if re.search(pattern, required) and not re.search(pattern, clause):
            return False
    if re.search(r"반납|반환", required):
        nouns = re.findall(r"([가-힣]{2,})\s+(?:장비|기기|물품)\s*(?:반납|반환)", required)
        if nouns and not all(noun in clause for noun in nouns):
            return False
    item = _OBJECT.search(clause)
    target = _REQUIRED.search(required)
    if item and target and not (_terms(canonical(item[1])) & _terms(canonical(target[1]))):
        return False
    return True


def referenced_completion(rule, entries, fact):
    """Do not select among competing starts or infer performance from order alone."""
    definition = _DEFINITION.match(rule)
    if not definition or len(entries) != 2 or _DAY.search(fact):
        return None
    anchor, label = definition.groups()
    obligation = rule[definition.end():]
    if label not in obligation or re.search(r"하루|이틀|\d+\s*일|정확히|못했|아니|지키지|준수하지", fact):
        return None
    late = bool(_LATE.search(fact) or re.search(r"넘겨|지연됐다", fact))
    timely = bool(_TIMELY.search(fact))
    if late == timely:
        return None
    candidates = [(day, part) for day, _, part in entries if _related(_START, anchor, part)]
    if len(candidates) != 1:
        return None
    base, event = candidates[0]
    actual, _, clause = entries[1] if entries[0][2] == event else entries[0]
    if actual <= base or _UNFINISHED.search(clause):
        return Comparison(False, "")
    if not _related(_FINISH, obligation, clause):
        return None
    if object_conflict(fact + " " + obligation, clause) or not _consistent(obligation, clause):
        return Comparison(False, "")
    shared = _terms(clause) & (_terms(obligation) | _terms(fact))
    pairs = [] if shared else alternatives(obligation, clause)
    if not shared and not pairs:
        return Comparison(False, "")
    if len(set(_GROUP.findall(fact + " " + clause))) > 1:
        return Comparison(False, "")
    period = _period(obligation, base)
    if not period:
        return None
    first, end = period
    relation = "당일" if actual == end else ("후" if actual > end else "전")
    detail = (f"{label} 후보 {anchor} {base}, 첫 산입일 {first}, 마지막 허용일 {end}. "
              f"실행 후보 {actual} (마지막 허용일 {relation}). "
              "두 표현이 같은 행위인지, 주체·대상·수신처와 완료 여부가 일치하는지 원문으로 확인.")
    for required, recorded in pairs[:2]:
        detail += f" 대상 대조: 규칙 ‘{required}’, 기록 ‘{recorded}’. 수식어와 판본 확인."
    return Comparison((actual > end) == late, detail, triggered=True, completion="late" if late else "timely")
