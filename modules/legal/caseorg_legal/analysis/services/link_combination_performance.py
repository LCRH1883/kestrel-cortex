"""Pair different descriptions of completed actions with the objects they concern."""

import re

from .link_combination_objects import object_conflict
from .link_combination_temporal import Comparison, _DAY, _LATE, _TIMELY, _period

# One row describes an object family, its possible duty and explicit evidence
# of performance. Similar verbs alone do not identify the object. These
# matches are candidates for review in both orders, never proof by themselves.
_FAMILIES = (
    (r"도서|책|소설|서적", r"반납|반환|돌려", r"반납|반환했|돌려줬"),
    (r"열쇠|키카드|방문 키", r"반납|반환|돌려", r"반납|반환했|돌려줬"),
    (r"계약서|계약 문서", r"교부|전달|내줘|건네|건넸", r"교부|건넸|전달했"),
    (r"이용료|잔액|미사용분", r"환불|반환|환급|돌려", r"환불|환급|돌려줬"),
    (r"참가비|등록비|낸 돈", r"환불|반환|환급|돌려", r"환불|환급|돌려줬"),
    (r"보증금|예치금", r"수령|돌려받", r"수령했|입금됐|돌려받았"),
    (r"강연료|강의료|강사료|강연 사례비", r"지급|송금|이체|보냈", r"지급|송금|이체했"),
    (r"포상금|상금", r"지급|송금|보내|보냈", r"지급|송금|이체했"),
    (r"거주지|주소|거소", r"통지|신고|알렸|통보", r"신고했|통지했|알렸|통보했"),
    (r"출입증|출입 카드|출입 권한|사원증", r"무효화|정지|차단", r"차단했|무효화했|정지했"),
    (r"수료증|이수 증서|수료 확인서", r"발급|발행|교부", r"발행했|발급|교부했"),
    (r"간판|표지판|현수막", r"철거|내렸|떼어", r"철거|내렸|떼어냈"),
    (r"객실|방 번호|방이 바뀌", r"통지|안내|알렸|통보", r"알렸|통지했|통보했"),
    (r"명단|명부|목록", r"제출|내야|냈", r"제출|넘겼|냈다"),
    (r"필터|여과재|여과 카트리지", r"교환|교체|갈았", r"바꿨|갈았|교체|교환했"),
    (r"회의록|회의 기록", r"배포|배부|돌린|돌려", r"배포|배부|보냈"),
    (r"유실물|분실물|습득한", r"반환|인계|돌려", r"돌려줬|반환했|인계했"),
    (r"교과서|교과용 도서", r"나눠|배부|배포", r"지급했|나눠|배부"),
    (r"원본|보정 전|원판", r"전달|넘겼|보내|송부", r"전달했|보냈|송부했"),
    (r"계량기|검침값|표시값|사용량", r"보고|신고|알려", r"알려 줬|신고했|보고했"),
    (r"안내문|공지|공고|작업 안내|공사 안내", r"게시|부착|붙였", r"부착했|게시했|붙였"),
    (r"꽃다발|화환|꽃바구니", r"배송|배달|가져다", r"가져다줬|배송했|배달했"),
)
_STARTS = (
    (r"대출일|빌린 날", r"대출한|빌렸"),
    (r"접수|받은|수신", r"접수|받았|수신"),
    (r"확정", r"확정"), (r"결정", r"결정"),
    (r"출근", r"출근"), (r"이사", r"이사|새집으로 옮겼"),
    (r"반납|돌려준", r"반납|반환했|돌려줬"),
    (r"선발", r"선발"), (r"공표|발표", r"공표|발표"),
    (r"퇴실", r"퇴실"), (r"폐쇄|폐점", r"폐점|폐쇄"),
    (r"종료|끝난|마친", r"종료|이수|끝났|마쳤|폐막"),
    (r"확인", r"확인"), (r"전입|전학", r"전입|전학"),
    (r"검침|눈금을 읽은", r"검침"), (r"점등|켜진", r"점등|켜졌"),
)
_INCOMPLETE = re.compile(r"예정|계획|의뢰|신청만|요청|승인|예고|예약만|보류|준비|미완|않|실패|못했|착수|시작했|결정했|하려고|하기로|취소했|초안만")
_RELATIVE = re.compile(r"하루|이틀|\d+\s*일|정확히|못했|아니|않|지키지|준수하지|보다 일찍")


_RECIPIENTS = (
    r"주최\s*측|주관처|조직위원회|주최자", r"학교|교무실", r"인사팀|인사부",
    r"편집부|편집팀", r"수상자|입상자|당선자", r"심사위원|심사자",
    r"발주자|발주처|주문자|의뢰인|고객", r"본인|신규 입사자|새로 뽑힌 직원",
)


def _incompatible(fact, rule, clause):
    if re.search(r"(?:반환|환불|지급|발송|제출|인도)[을를]?\s*(?:승인|요청|허가|준비)|(?:붙일|게시할|보낼|제출할).{0,20}작성", rule):
        return True
    recipients = [{i for i, pattern in enumerate(_RECIPIENTS)
                   if re.search(rf"(?:{pattern})(?:에게|에|로|으로|한테)", text)}
                  for text in (fact, rule, clause)]
    stated = [names for names in recipients if names]
    if len(stated) > 1 and not set.intersection(*stated):
        return True
    for pattern in (r"사물함|보관함", r"방 열쇠|방문 키|객실 키"):
        if re.search(pattern, rule) and not re.search(pattern, clause + " " + fact):
            return True
    return False


def related_completion(fact, rule, entries):
    if len(entries) != 2 or _DAY.search(fact) or _RELATIVE.search(fact):
        return None
    late = bool(_LATE.search(fact) or re.search(r"넘겨|지나서|지연됐", fact))
    if late == bool(_TIMELY.search(fact)):
        return None
    pairs = []
    for base, actual in (entries, entries[::-1]):
        if base[0] >= actual[0]:
            continue
        if not any(re.search(a, rule) and re.search(b, base[2]) for a, b in _STARTS):
            continue
        for obj, duty, completed in _FAMILIES:
            actions = [re.search(duty, fact), re.search(duty, rule), re.search(completed, actual[2])]
            if not all(actions):
                continue
            objects = [re.search(obj, text) for text in (fact, rule, actual[2])]
            if not all(objects) or len({m[0] for m in objects}) == 1:
                continue
            pairs.append((base[0], actual[0], actual[2], objects, actions))
    if len(pairs) != 1:
        return None
    base, actual, clause, objects, actions = pairs[0]
    if (_INCOMPLETE.search(clause) or object_conflict(rule + " " + fact, clause)
            or _incompatible(fact, rule, clause)):
        return Comparison(False, "")
    period = _period(rule, base)
    if not period:
        return None
    first, end = period
    relation = "당일" if actual == end else ("후" if actual > end else "전")
    # Quote exact words in each source. Do not infer an object from the
    # other passage or feed a proposed Y/N answer to the model.
    terms = [f"‘{noun[0]}’ / ‘{verb[0]}’" for noun, verb in zip(objects, actions)]
    detail = (f"표현 대조: 주장 {terms[0]}, 규정 {terms[1]}, 기록 {terms[2]}. "
              f"기준일 {base}, 첫날 {first}, 기한 {end}, 실행일 {actual} (기한 {relation}).")
    return Comparison((actual > end) == late, detail, triggered=True, completion="late" if late else "timely",
                      paraphrase=True)
