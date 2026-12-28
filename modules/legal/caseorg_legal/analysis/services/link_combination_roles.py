"""Find candidate links between a Korean name, role and two separate records.

These are prompts for a second reading, never a basis for accepting a claim.
Only copy candidate terms that actually occur in both original texts.
"""

import re

from .link_combination_values import NOT_NAMES, people

_ROLES = re.compile(
    r"[가-힣]{0,5}(?:담당자|당직|관리자|대리인|책임자|조장|반장|대표|위원|직원|수상자|"
    r"회장|소장|실장|팀장|총괄|운전자|신청인|계약자|기사|발신인|수신인|수령인|신고자|"
    r"작성자|승인자|제출자|서명자|임대인|임차인|촬영자|제작자|소유자|조수|감독|통역|간사)"
)
_MARKER = re.compile(r"(?<!\d)\d{1,8}(?:번(?!째)|호(?!선))|왼쪽|오른쪽|동쪽|서쪽|남쪽|북쪽|앞면|뒷면")
_UNSAFE = re.compile(r"동명이인|같은 이름|이름이 같|가명|동명이|명의 도용|서명 위조|사칭")
_MARKED_NAME = re.compile(r"(?<![가-힣])([가-힣]{3})(?=(?:은|는|이|가|을|를|의|와|과|도|에게|한테)(?![가-힣]))")
_NAME_END = re.compile(r"(?<![가-힣])([가-힣]{3})(?=\s*(?:씨|님)|이었다|였다|입니다|였습니다|이다|이며|으로|에게|라고)")
_EXCLUDE = NOT_NAMES | frozenset("사람은 다르게 사실은 그대로 누구도 당사자 그날의 제출자 서명자 확인서 담당인".split())


def _names(text):
    # A bare three-syllable adjective such as 유일한 can begin with a
    # surname. Require an overt particle, honorific or copula on a name.
    candidates = set(_MARKED_NAME.findall(text)) & people(text)
    candidates.update(name for name in _NAME_END.findall(text) if name in people(name))
    return {name for name in candidates - _EXCLUDE if not _ROLES.fullmatch(name)}


def role_link(fact, rows):
    """Return possible shared labels for checking, without assigning a role by file order."""
    if len(rows) != 2:
        return ""
    left, right = (r[2] for r in rows)
    if any(_UNSAFE.search(t) for t in (fact, left, right)):
        return ""
    names = [_names(text) for text in (left, right)]
    shared = names[0] & names[1]
    targets = _names(fact) & (people(left) | people(right) | names[0] | names[1])
    labels = set()
    for pattern in (_ROLES, _MARKER):
        labels.update(set(pattern.findall(left)) & set(pattern.findall(right)))
    if not (shared or (targets and labels)):
        return ""
    return "두 기록에서 대조할 이름 또는 표지: " + ", ".join(sorted(shared | labels)[:8])


_TRANSFER = re.compile(r"(?<![가-힣])([가-힣]{2,8})[이가]\s+([가-힣]{2,8}(?:\s+직원)?)에게\s*(?:직접\s*)?(인계했|전달했|넘겼)")
_GIVER = re.compile(r"^([가-힣]{3})[이가]\s+(.{1,30}?)[을를]\s*(인계했|전달했|넘겼)다[.]?$")


def handover(fact, rows):
    """Check an active subject against a separate, explicit two-person roster."""
    claim = _GIVER.fullmatch(fact)
    if len(rows) != 2 or not claim or claim[1] not in people(claim[1]):
        return None
    if any(re.search(r"않|아니|대신|대행|예정|취소|변경|정정|동명이|계획|추정|라고", text) for _, _, text in rows):
        return None
    for (_, _, report), (_, _, roster) in (rows, rows[::-1]):
        links = _TRANSFER.findall(report)
        if len(links) != 1 or not report.startswith(claim[2]) or links[0][2] != claim[3]:
            continue
        giver, receiver, _ = links[0]
        if giver == receiver:
            continue
        def assigned(role):
            return re.findall(rf"(?<![가-힣]){re.escape(role)}[은는]\s*([가-힣]{{3}})(?=,|[.]|이었다|였다|이다|$)", roster)
        a, b = assigned(giver), assigned(receiver)
        if len(a) == len(b) == 1 and a != b and claim[1] in a + b and all(n in people(n) for n in a + b):
            return claim[1] == a[0]
    return None
