"""The Korean rules for ``timeline_states``: what goes on, what had not happened yet, and documents named by date."""

import re

from . import timeline_occurrence as occurrence

ONGOING, NOTYET, DOCUMENT = "ongoing", "notyet", "document"

_JOINED = re.compile(r"(?P<about>경|쯤|무렵)?\s*(?:에\s*)?(?:부터|이후로?|이래로?)$")  # the date wording may already hold it
_FROM = re.compile(r"^\s*(?:\([^)]{1,6}\)\s*)?(?:자\s*)?(?:(?:새벽|아침|오전|오후|저녁|밤)\s*)?(?:(?P<about>경|쯤|무렵|께)\s*)?(?:에\s*)?"
                   r"(?:부터|이후로?|이래로?|뒤로|후로|부로|들어서?)(?:는|도|쭉|줄곧|계속)?(?=[\s,])")
_SINCE_THING = re.compile(r"^\s*(?:에\s*)?(?:[가-힣]+\s+){0,3}?[가-힣]+\s*(?:이후로?|이래로?|뒤로|후로)(?:는|도)?(?=[\s,])")
_GOES_ON = re.compile(
    r"고\s*(?:있(?!었)|계시|계십)|지\s*(?:를|도|는)?\s*(?:않|못하|못)(?:고|은|는)?\s*(?:있(?!었)|상태|중)|(?<![가-힣])중(?=\s*(?:이(?!었)|임|입|인|\W*$))|"
    r"상태(?!였|이었)(?:라|이|임|입|로|다|\W*$)|계속(?!\s*(?:될|할))|지속|여전히|아직|방치|줄곧|내내|현재까지|지금까지|지금껏|미복구|아직\s*안\s*끝|진행\s*중|지금도|오늘까지|미해결|연체|체납|미납|별거|휴직|입원\s*중|공실|이어지고|"
    r"(?:중지|정지|중단|결원|고장|누수|정전|단수|폐쇄|휴업|휴무|통제|두절|미가동|불량|부재|마비|공석|끊김|끊겨|멈춤|안\s*됨|안\s*돼|두절|장애)(?=\s*(?:[.,]|$|상태|중))")
_LACKS = re.compile(r"없(?!었|앴|애)|(?<![가-힣])(?:안|못)\s*(?!것)[가-힣]+(?<![았었했됐왔갔났났])(?:\s|\W*$)|[가-힣]지\s*(?:를|도|는)?\s*(?:않(?!았)|못(?!했))|불가|불능|불통|먹통|중단")
_CLOSED = re.compile(r"(?:일|월|년|요일|주말|초|말|중순|저녁|오전|오후|\d\.)\s*까지(?!도)|(?:복구|해결|수리|완납|재개|종료|해소|퇴원|복직)(?:하였|했|되었|됐|됨|함|완료)|(?:였|었)다가|멈췄|그쳤|끝났")
_STILL_NOW = re.compile(r"(?:지금|현재|오늘|여태|이때|이\s*시각)\s*까지(?:도|는)?|지금껏|여태껏")
STANDING = re.compile(
    r"영업(?:하|해|합|한|중|을\s*[하해합])|운영(?:하|해|합|한|되|중)|회원|매년|해마다|단골|이\s*자리|임기|효력|유효|적용|보증|시행|가입|발효|설립|창립|창업|판매하|제공하|취급하|개방|거래해|인증|등록되어|보험(?:은|이)|납품하")
_BEGAN = re.compile(r"시작(?:되|돼|하|했|됐|된)|발생(?:하|했|한)|고장\s*(?:이\s*)?나")
_PRESENT = re.compile(r"(?:[가-힣](?:ㅂ니다|습니다|니다|아요|어요|해요|아|어|해|다|네|네요|음|임|프다|파)|아파|야)[ㅠㅜ.!~\s]*$")

_CHECKED = re.compile(r"^\s*(?:\([^)]{1,6}\)\s*)?(?:(?:오전|오후|저녁|아침)\s*|(?:업무|영업|근무)\s*(?:종료|마감)\s*|(?:자정|정오|퇴근|점심|마감)\s*(?:무렵|시간|때)?\s*)?(?:\d{1,2}\s*시(?:\s*\d{1,2}\s*분)?\s*|\d{1,2}:\d{2}\s*)?(?:현재|기준|시점|당시|자\s*기준|까지(?!\s*(?:은|는)?\s*(?:지급|납부)하기로))(?:까지|까지도|에는|에도|에서|으로|도|는|에)?(?=[\s,:.])")
# These words name a day of checking, whatever was expected for that day.
CHECKING = re.compile(r"^\s*(?:\([^)]{1,6}\)\s*)?(?:\S*\d\S*\s*)?(?:현재|기준|당시|시점|까지도)")
_THAT_DAY = re.compile(r"^\s*(?:\([^)]{1,6}\)\s*)?(?:에도|에는|에|날|,|:)?\s")
_YET = re.compile(r"아직|여전히|여태")
_NEG = re.compile(
    r"지\s*(?:도|는|를)?\s*(?:않|못|아니)|(?<![가-힣])(?:안|못)\s*(?!것)[가-힣]|없|(?<![가-힣])미(?!리|터|팅|안[하합]|국|래|술|용[실사]|수금|세|만|성년|혼|디어|니|군)[가-힣]{1,2}(?![가-힣]{3})|불이행|(?:발급|지급|승인|완료|설치|개통|착공|시작)\s*전(?=이|임|입)|감감무소식")
_NOT_AHEAD = re.compile(r"다면|않으면|못하면|없으면|않을\s*경우|못할\s*경우|않는\s*경우|경우|하여야|해야|바랍니다|주십시오|주세요|예정|겠|(?:할|될|을)\s*(?:것|수)|더\s*이상|말\s*것|금지|불가")

_NOUN = (
    r"(?:[가-힣]*(?:계약서?|합의서?|약정서?|협약서?|각서|확인서|동의서|신청서|통지서?|통보서?|고지서|안내문|청구서|견적서|명세서|계산서|보고서|소견서|진단서|감정서|평가서|"
    r"결정문?|판결문?|판결서|명령서?|처분서?|회의록|의사록|유언장|진술서|답변서|준비서면|소장|허가서|승인서|증명서?|차용증|영수증|송장|발주서|주문서|도면|시방서|공문|서신|서한|편지|서면|"
    r"내용증명|이메일|메일|문자|메시지|문서|공고문?|결의서?|제안서|사직서|경고장|독촉장|최고장|고소장|기록|일지|처방전|조서|등기|각서|규약|계획서|내역서|약관|차용증서|통고서))")
_NAMED = re.compile(rf"^\s*자(?!\s*로\s)(?:의|로\s*된|로\s*작성된|로\s*체결된)?\s*[)\]]?\s*(?:[「『\"“'‘]\s*)?(?:(?!및)[가-힣A-Za-z0-9()]+\s+){{0,4}}?[「『\"“'‘]?{_NOUN}")
# "12월 30일자 인보이스": 자 before a noun names a thing by its date. Decisions about people take effect on theirs.
_ANY_NAME = re.compile(r"^\s*자\s+(?!로|(?:[가-힣]+\s+)?(?:퇴사|퇴직|입사|해고|발령|시행|사직|휴직|전입|전출|인사|취소|방문|회의(?!자료)|출고|입고|배송))[가-힣A-Za-z]+")
_IN_BRACKETS = (re.compile(rf"{_NOUN}\s*[(\[]\s*(?:작성일\s*[:：]?\s*)?$"), re.compile(r"^\s*(?:자|작성|일자)?\s*[)\]]"))
_BY_IT = re.compile(r"(?:서면|서신|서한|공문|내용증명|이메일|메일|문자|메시지|통지서?|통보서?|편지|답변서|경고장|독촉장|최고장)(?:으로|로|에서|에|을\s*통해|를\s*통해|을\s*통하여|를\s*통하여)(?=[\s,])")
_SENT = re.compile(r"(?:을|를)\s*(?:[가-힣]+\s+){0,3}?(?:보냈|보내\s*드렸|발송|송부|통지|통보|제출하였|제출했|교부|전달|작성하였|작성했|체결하였|체결했|서명)")
_WILL_BE = re.compile(r"예정|작성(?:될|할)")


def about(after):
    found = _FROM.match(after)
    return bool(found and found["about"])


def _sentence(passage, end):
    stop = re.search(r"(?<=[가-힣ㅠㅜ])[.!?。](?=\s|$)", passage[end:])
    return passage[end:end + stop.start()] if stop else passage[end:]


def _ongoing(passage, start, end):
    after = _sentence(passage, end)
    joint = _FROM.match(after) or (_JOINED.search(passage[start:end]) and re.match("", after))
    thing = None if joint else _SINCE_THING.match(after)
    rest = after[(joint or thing).end():] if joint or thing else after
    plain = _STILL_NOW.sub(" 계속 ", rest)
    said = passage[:start] + " " + plain
    if _CLOSED.search(plain) or STANDING.search(said) or occurrence.CONDITION_KO.search(rest) or re.search(r"예정|(?<!미치)(?<!죽)겠|(?:할|될)\s*것", rest):
        return None
    if joint and joint[0].strip().startswith("부로") and not re.search(r"지금|현재|계속|여태|아직", rest):
        return None
    if joint or thing:
        if _GOES_ON.search(plain) or _LACKS.search(plain):
            return ONGOING
        whole = passage[end + (joint or thing).end():]
        if _GOES_ON.search(whole) and joint and not occurrence.reports_past(rest):
            return ONGOING
        return ONGOING if joint and not occurrence.reports_past(rest) and _PRESENT.search(rest) else None
    began = _BEGAN.search(rest)
    return ONGOING if began and re.search(r"계속|지속|미복구|아직\s*안|끝나지\s*않|진행\s*중|멈추지\s*않|그치지\s*않|이어지고", _STILL_NOW.sub(" 계속 ", passage[end:])[began.end():]) else None


def _notyet(passage, start, end):
    after = _sentence(passage, end)
    lacking = _NEG.search(after)
    if not lacking or _NOT_AHEAD.search(after[:lacking.end() + 8]):
        return None
    if checked := _CHECKED.match(after):
        lead = after[checked.end():lacking.start()] if lacking.start() >= checked.end() else ""
        return None if occurrence.reports_past(lead) else NOTYET
    if not _THAT_DAY.match(after) or not (yet := _YET.search(after)):
        return None
    # "5월 11일에 메일을 드렸는데 아직 답이 없습니다": the day of the mail.
    lead = re.sub(r"확인(?:한\s*결과|해\s*보니|했을\s*때도?|하였을\s*때도?|하였으나|했으나|했지만|차)|방문(?:했을\s*때|하였을\s*때|해\s*보니|하였으나|했으나)|(?:가|찾아가)\s*보니", " ", after[:yet.start()])
    return None if occurrence.reports_past(lead) else NOTYET


def _document(passage, start, end, alone):
    after = passage[end:]
    named = _NAMED.match(after)
    if not named:
        # A cancelled booking can carry 일자 without naming a dated document.
        if re.match(r"^\s*자\s+(?:[가-힣]+\s+){0,4}(?:주문|예약|행사|면담|상담)(?:은|는|이|가)?\s*(?:취소|연기)", after):
            return None
        named = _ANY_NAME.match(after)
    if not named and not (_IN_BRACKETS[0].search(passage[:start]) and _IN_BRACKETS[1].match(after)):
        return None
    if _WILL_BE.search(_sentence(passage, end)):
        return None
    if alone and named:
        rest = _sentence(passage, end)
        by_it = _BY_IT.search(rest[:named.end() + 6])
        told = by_it and re.match(r"\s*(?:\S+\s+){0,2}?\S*(?:하신|한|된|신|던|있는|적힌|나온)\s", rest[by_it.end():])
        by_it = by_it and not told
        if (by_it or _SENT.match(rest[named.end():])) and occurrence.judge(passage, start, end) == occurrence.EVENT:
            return None
    return DOCUMENT


def read(passage, start, end, alone):
    """What the day at ``passage[start:end]`` is, or None. ``alone``: the passage has no other date."""
    if kind := None if occurrence.asks(passage, start, end) else _document(passage, start, end, alone):
        return kind
    if occurrence.doubtful(passage, start, end):
        return None
    return _ongoing(passage, start, end) or _notyet(passage, start, end)
