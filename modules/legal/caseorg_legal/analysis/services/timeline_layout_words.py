"""Record wording: what a column heading or a field label says about its date, and whether an entry says something happened.

A log is terse. "Voicemail full" in a call log and "앞니 부러짐" in an accident book report something without a full sentence, so
an entry under a date counts unless it is a plan, a question, a request, cancelled or empty.
"""

import re

from . import timeline_occurrence as occurrence

# ------------------------------------------------------------------ dates that are never the day of an event

NOT_EVENT_DAY = re.compile(
    r"\b(?:due|booked|expir\w*|expiry|ends?|valid|until|next|review|renew\w*|deadline|target|planned|scheduled|expected|proposed|forecast|estimated|eta|"
    r"born|birth|d\.?o\.?b|cut-?off|closing|follow-?up|printed|print|version|revised|revision|edition|issued?|invoice\s+date|date\s+of\s+(?:issue|report|"
    r"this)|report\s+date|dated|booster|period|term|cover|start(?:s|ing)?|commenc\w*|notice|rent|best\s+before|mot|warranty|guarantee|appointments?|"
    r"from|usual|new|normal|original|back\s+by|to\s+be|by|before|not\s+later|no\s+later|return\s+by|reply\s+by)\b"
    r"|예정|기한|만료|만기|마감|유효|다음|차기|까지|생년월일|출생|(?<!발)생일|작성|발행|출력|인쇄|개정|납기|기간|약속|희망|청구일|보고일|개강|종강|입실|퇴실|권장|목표|"
    r"보존|갱신|시행|계획|제정|발급|견적|반납\s*(?:일|예정)$|되는\s*날$", re.I)
_DONE_DAY = re.compile(
    r"\b(?:rang|rung|held|made|drawn|taken|given|back|went|came|done|in|passed|paid|payment\s+(?:received|made|date)|received|delivered|delivery|collected|returned|signed|sent|filed|served|submitted|applied|granted|"
    r"approved|refused|rejected|ordered|dispatched|shipped|installed|fitted|repaired|fixed|inspected|visited|seen|examined|tested|vaccinated|"
    r"completed|finished|opened|closed|reported|logged|lent|out|borrowed|admitted|discharged|attended|called|refunded|cancelled|withdrawn|"
    r"started|began|joined|left|handed\s+over|transferred|deposited|cashed|posted|arrived|departed|sold|bought|purchased|treated)\b"
    r"|(?:지급|입금|납부|송금|수령|접수|신청|제출|발주|주문|입고|출고|배송|납품|인도|인수|설치|수리|정비|작업|시공|완료|실시|채수|수료|이수|승인|허가|반려|발송|"
    r"통보|통지|서명|체결|계약|해지|환불|결제|퇴원|입원|진료|검사|접종|처방|방문|출동|신고|회수|반환|반품|발견|목격|통화|면담|촬영|가입|탈퇴|전입|퇴거|해고|수술|시술|퇴사|입사|사직|사망|혼인|이혼|등록|송달|선고|결정|대출|대여|교환|구입|구매|판매|처리|조치|교체|답변|회신|도착)"
    r"(?:\s*완료)?\s*(?:일자?|일시|날|날짜)?$|(?:빌린|돌려준|받은|보낸|산|낸|준|맡긴|찾은|고친|온|간)\s*날", re.I)
_PLAIN_DAY = re.compile(
    r"\b(?:date|day|when|dt|month)\b|^on$|일자|날짜|월일|일시|시기|언제|발생일|상담일|방문일|통화일|회의일|점검일|사고일|면담일|근무일|운행일|기록일|훈련일|수업일|"
    r"^일$|^날$", re.I)
EVENT_NOUN = re.compile(
    r"\b(?:incident|accident|loss|damage|visit|work|job|inspection|call|contact|meeting|treatment|service|repair|event|occurrence|theft|injury|"
    r"examination|test|appointment\s+kept|hearing)\b|사고|발생|점검|방문|상담|통화|회의|면담|작업|정비|수리|진료|검사|분실|피해|도난|시술|치료|조사|현장", re.I)


def day_label(label):
    """What a heading or a label says about its date: "event", "done" (the label itself is what happened), "not" or None."""
    text = " ".join(label.split()).strip(" :：*-•")
    if not text or len(text) > 60:
        return None
    done = _DONE_DAY.search(text)
    if re.search(r"\b(?:payment|paid|received|delivered|returned|started)\b", text, re.I) and done and not re.search(
            r"\b(?:due|by|before|until|next|expected|target|planned|to\s+be)\b", text, re.I):
        return "done"
    if done and re.search(r"완료일|수령일|입금일|지급일|수료일", text) and not re.search(r"예정|기한|다음|만료", text):
        return "done"
    if NOT_EVENT_DAY.search(text):
        return "not"
    if verb := re.search(r"([가-힣])\s*(?:날|날짜|일시)$", text):  # 넘긴 날, 돌아온 날; 돌아올 날
        last = (ord(verb[1]) - 0xAC00) % 28
        if last == 8:
            return "not"
        done = done or (last == 4 and verb[1] not in "는번")
    done = done or re.search(r"\b\w{3,}ed(?:\s+(?:on|at|in|up|back))?$", text, re.I)
    if EVENT_NOUN.search(text) and (_PLAIN_DAY.search(text) or re.search(r"\b(?:on|carried\s+out|done|of)\b|일자?$|일시$", text, re.I)):
        return "event"
    if done:
        return "done"
    return "event" if _PLAIN_DAY.search(text) else None


# ------------------------------------------------------------------ what the other columns and labels hold

TOLD = re.compile(
    r"\b(?:what\s+(?:happened|was\s+done|we\s+did)|descriptions?|details?|notes?|observations?|outcome|entry|event|action|work(?:\s+(?:done|carried\s+out))?|"
    r"comments?|remarks?|findings?|incident|summary|decision|result|fault|problem|issue|task|goods|activity|particulars|complaint|treatment|message|subject|goods|items?|article|course|job|scan|narrative|proposal|cause|account|saw|did|"
    r"books?|title|product|equipment|tools?|asset|step|stage|movement|matter|points?(?:\s+covered)?|for)\b"
    r"|내용|경위|개요|특이\s*사항|비고|결과|조치|기록|사항|고장|증상|안건|상태|처리|메모|내역|품목|한\s*일|있었던\s*일|요지|단계|이야기|반응|치료|공종|과목|용무|손본|적요|공구|물건|이력|우편물|대여품|하자|민원|구분|소리|책|도서|제품|상품|교재|장비|비품|약품", re.I)
TOLD_FIRST = re.compile(
    r"\bwhat\s+(?:happened|was\s+done|we\s+did)\b|\bdescriptions?\b|\bwork\s+(?:done|carried)\b|\bobservations?\b|\bnotes?\b|\bdetails\b|\bfault\b|"
    r"\bevent\b|\bentry\b|\boutcome\b|\bnarrative\b|\bfindings?\b|\bmessage\b|\bwhat\s+i\b|\bremarks\b|\bscan\b|\bgoods\b|요지|단계|있었던|한\s*일|소리|이야기|경위|개요|내용|고장|특이\s*사항|기록|안건", re.I)
WHO = re.compile(
    r"\b(?:who|names?|worker|carer|staff|engineer|officer|by|from|to|driver|reported\s+by|handler|whom|supplier|provider|depot|caller|holder|earner|mentor|owner|customer|weather|units?|initials|present|apologies|place|location|inspector|client|room|flat|block|shift|time|type|no\.?|"
    r"number|ref(?:erence)?|vote|amount|price|cost|mark|tried)\b|^#$|이름|성명|담당|보호사|처리자|조치자|상대|받은\s*사람|참석|번호|순번|호실|시간|시각|금액|"
    r"수량|방법|구분|거래처|대상|이용자|^조$|사람|간병인|보호자|환자|손님|받는\s*집|장소|성함|맡은|교사|기사|위치|주소|구역|세대|호수|날씨|요일|어떻게|회차|부서|직위|정비소|잔액|주행거리|확인$|벌통|작업자|결석", re.I)
NUMBERING = re.compile(r"^(?:no\.?|ref\.?|#|id|.*\bno\.|case|grn|(?:case|job|lab|order)\s*(?:no|ref|number|id|#).*|관리번호|^회$|(?:cheque|check|ticket|item|serial)\s+no\.?|번호|순번|연번)$", re.I)
TIME_HEADING = re.compile(r"\btime\b|시간|시각", re.I)
STATUS = re.compile(r"\b(?:status|progress|state|position)\b|상태|진행", re.I)
FORM_TOLD = re.compile(
    r"^(?:what\s+(?:happened|was\s+done)|descriptions?(?:\s+of\s+\w+)?|details?(?:\s+of\s+\w+)?|work(?:\s+(?:done|carried\s+out|completed))?|findings?|"
    r"incident|summary|circumstances|account|action\s+taken|treatment|services?|job|(?:short|brief)\s+account|cause|damage|injury|loss|problem|points?\s+covered|what\s+we\s+did|notes?\s+of\s+\w+|decisions?|reason\s+for\s+\w+)$"
    r"|(?:발생|사고)\s*(?:경위|내용|개요)|^경위$|^무엇을$|^(?:사고|고장)?\s*원인$|^사유$|(?:결정|의결)\s*(?:사항|내용)$|(?<!납품)\s*내용$", re.I)
TOLD_ABOUT = re.compile(r"(?:내용|경위|방법|조치|명)$|\b(?:how|details?|account|description)\b", re.I)
FORM_ALSO = re.compile(r"^(?:\w+['’]s\s+(?:remarks?|notes?|comments?)|being|article|in\s+respect\s+of|for|results?|outcome|condition|goods|items?|remarks?|notes?|comments?|order)$|결과|특이\s*사항|품목|상태|비고|조치|증상|과정명|내역", re.I)

# ------------------------------------------------------------------ titles over a list of things to come

_TO_COME_TITLE = re.compile(
    r"\b(?:rota|roster|timetable|planned|upcoming|forthcoming|appointments|dates\s+for\s+(?:your|the)\s+diary|schedule\s+of\s+(?:works|visits|payments)|programme|plan\s+for|"
    r"booking|bookings|reservation|calendar|proposed|cover|fixtures|tariff|price\s+list|changes\s+to)\b|근무표|배차표|일정표|준비\s*일정|가격표|요금표|일정\W*$|시간표|예약|계획|예정|안내|모집|당번표|편성표", re.I)
_RECORD_TITLE = re.compile(r"\b(?:record|log|register|report|diary|notes|done|completed|history)\b|일지|기록|대장|경과|내역|이력|결과|현황", re.I)
DIARY_TITLE = re.compile(r"\b(?:diary|log|log\s*book|notebook|journal|notes|kept|day\s*book)\b|일기|일지|수첩|메모|기록|노트|적어\s*둔", re.I)


def to_come(title):
    return bool(_TO_COME_TITLE.search(title) and not _RECORD_TITLE.search(re.sub(r"\bfor\s+(?:your|the)\s+diary\b", " ", title, flags=re.I)))


# ------------------------------------------------------------------ one entry

_EMPTY = re.compile(r"^\W*(?:nil|none|n/?a|void|entry\s+void|blank|tb[ac]|unknown|(?:별일\s*|특이\s*사항\s*)?없음|해당\s*없음|미정|결번|미통화|공란|이상\s*무)?\W*$", re.I)
_ONLY_A_TERM = re.compile(r"^[^.!?]{0,30}(?:만료일?|만기일?|마감일?|기한|(?<!발)생일)\W*$|^(?:\w+\s+){0,4}(?:expires|due|deadline|expiry)\W*$", re.I)
_OFF_EN = re.compile(
    r"\bcancel+ed\W*$|\b(?:visit|appointment|meeting|session|class|lesson|delivery)\s+(?:was\s+)?cancel+ed\b|^\W*(?:cancel+ed|postponed|booked|scheduled|planned|expected|awaited|awaiting|waiting|called\s+off|dropped|to\s*do|pending|provisional|reserved|to\s+be|to\s+come|due|no\s+cover)\b"
    r"|\b(?:to\s+be\s+(?:confirmed|arranged|agreed|done|decided|fixed|fitted|sent|paid)|still\s+(?:to|awaited|waiting|outstanding)|not\s+(?:\w+\s+)?yet|not\s+(?:done|started)|"
    r"yet\s+to|tb[ac]|eta|if\s+(?:possible|stable|needed|dry|fine)|only\s+if|unless|booked|called\s+off|(?<!as\s)planned|provisional(?:ly)?)\b", re.I)
_TO_DO_EN = re.compile(
    r"\bto\s+(?:be|do|get|go|come|send|call|ring|phone|check|order|fix|bring|buy|pay|book|arrange|confirm|follow|review|see|ask|write|find|return|"
    r"replace|repair|update|chase|raise|report|submit|attend|sail|meet|decide|discuss|provide|install|fit|cut|agree|sort|collect|deliver|start|finish|"
    r"complete|clean|paint|look|visit|inspect|test|move|sign|file|apply|speak|talk|try|make|take|give|keep|hold|remove|consider|reply|contact|email|let|help)\b"
    r"|\b(?:will|shall|must|should|needs?\s+to|has\s+to|have\s+to|going\s+to|intend|hoping|due|tomorrow|next\s+(?:week|month|year|visit|session|mon|tue|wed|thu|fri|sat|sun))\b|['’]ll\b", re.I)
_ORDER_EN = re.compile(
    r"^\W*(?:please|must|remember|don['’]?t|do\s+not|ask|send|ring|call|phone|check|bring|buy|find|get|keep|see|return|register|contact|email|write|tell|"
    r"chase|follow|swaps?|make\s+sure|use|collect|book|note|speak|pay|order)\b(?!\s+(?:from|with|out|centre|to\s+[A-Z]))", re.I)
_PRESENT_REPORT = re.compile(r"\b(?:reports?|says?|states?|complains?|refuses?|denies|claims?|asks?|admits?|describes?|tells?|appears?|feels?)\b", re.I)
_OFF_KO = re.compile(
    r"예정|계획(?!서)|취소(?:됨|함|했음)?\W*$|^취소|(?:으로|로)\s*잡힘|보류|대기(?:\s*중)?\W*\)?$|(?:준비|심사|확인|검토|진행|협의|고르는|기다리는|알아보는)\s*중\W*$|기다림\W*$|"
    r"예약(?:됨|함)?\W*\)?$|(?:예약|약속)\s*잡|예약해\s*[둠놓]|잡혀\s*있|(?:한|할|는)\s*날\W*$|휴강|결강|휴무|아직|^다음\s+(?:외래|진료|예약|방문|상담|회의|모임)|예약은\s|하기로\W*$|기로\W*$|기로\s*한\s*날|할\s*것|[낼걸갈볼할줄둘물올릴]\s*것\W*$|것\W*$|미정|요망|(?:[기]|길)\s*바람\W*$|바랍니다|부탁|주세요|주십시오|"
    r"(?:해|가|와|내|봐|줘)야\s*(?:함|한다|됨|됩니다|합니다)|(?:하|되)면\s|(?:하|가|사|내|넣|놓|찾|보|챙기|보내|받)기\W*$|\(목표\)|독촉할|하자\W*$|까\W*$")
_ASKS = re.compile(r"[?？]")
_SENTENCE = re.compile(r"(?<=[.!?。])\s+")
_DONE_KO = re.compile(
    r"(?:확인|완료|이송|봉합|도착|출발|발견|지급|입금|납부|수령|접수|발송|신고|교체|방문|의결|부결|가결|해임|중단|발생|사망|제출|통보|설치|수리|반납|환불|퇴원|파손|고장|합의|교환|도색|청소|거절|거부|종료)\W*$")
_NOT_NOUN_FORM = re.compile(r"(?:갬|흐림|맑음|사람|처음|마음|다음|이름|요금|점심|아침|지금|모임|책임|게임|그림|기침|잠|꿈|봄|여름|몸|땀|시스템|프로그램|팀|아이템)\W*$")


_WEEKDAY = re.compile(r"\b(?:Mon|Tues?|Wed|Thurs?|Fri|Sat|Sun)\b\.?")


def _happened_en(text, strict):
    text = _WEEKDAY.sub(" ", text)  # "Sat" and "Sun" are no verbs
    if _OFF_EN.search(text):
        return False
    past = occurrence.PAST_EN.search(text)
    plan = _TO_DO_EN.search(text)
    if plan and (not past or plan.start() < past.start()):
        return False
    if _ORDER_EN.match(text) and not past:
        return False
    if not strict:
        return True
    return bool(past or _PRESENT_REPORT.search(text) or re.match(r"\W*(?:no|not|did\s+not|didn)\b", text, re.I))


def _noun_form(text):
    """True for a clipped report such as "그만둠" or "연락함": the last syllable ends in ㅁ."""
    last = re.search(r"([가-힣])\W*$", text)
    return bool(last and (ord(last[1]) - 0xAC00) % 28 == 16 and not _NOT_NOUN_FORM.search(text))


def _happened_ko(text, strict):
    if _OFF_KO.search(text):
        # "답 주기로 약속함", "갚겠다던 날인데 연락 두절": the entry goes on to say what happened.
        return bool(re.search(r"약속함|약속했|(?:준|하겠|주겠)다고\s*함\W*$|의결|결정|합의(?:함|했)|통보(?:함|했)", text) and not re.search(r"예정|취소\W*$|아직", text))
    if not strict:
        return True
    return bool(occurrence.reports_past(text) or _noun_form(text) or _DONE_KO.search(text) or re.search(r"(?:다|요|니다)\W*$", text))


def happened(text, *, strict=False):
    """True when an entry of a record says that something happened. ``strict`` asks for a verb: prose lines in a diary."""
    text = " ".join(text.split())
    if _EMPTY.match(text) or sum(char.isalpha() for char in text) < 2 or _ONLY_A_TERM.search(text):
        return False
    korean = occurrence.korean(text)
    for sentence in _SENTENCE.split(text):
        if _ASKS.search(sentence) or _EMPTY.match(sentence):
            continue
        if (_happened_ko if korean else _happened_en)(sentence, strict):
            return True
    return False


_PAPER_DATE = re.compile(
    r"\b(?:dated|revised|issued|printed|version(?:\s+of)?|edition(?:\s+of)?|next\s+\w+|carried\s+forward|as\s+at|(?i:rules|act|regulations?|law|code)\s+of|amended|born|expires?|valid\s+(?:to|until))\s*[:,]?\s*(?:on\s+)?(?:\w+day\s+)?(?=\d|[A-Z][a-z]+\s+\d)"
    r"|(?:개정|작성|발행|출력|만료일?|갱신일?|권장일|예정일|기한|다음[^.]{1,20})\s*[:：]?\s*(?=\d)")


_PAPER_LINE = re.compile(r"^\W*(?:version|form|page|revision|rev\.?|edition|printed|서식|별지|출력|인쇄|\d+\s*/\s*\d+\s*쪽)(?![a-z]).*\d|\d.*직인|\d.*(?:고지서|안내문)\W*$|\b(?:order|act|regulations?|rules)\b.*\bamended\b.*\d", re.I)


def only_a_paper(text):
    """True for "Version 3, dated 1 April 2025" and "Printed 27 March 2025, page 1", which stand at the edge of any document."""
    return len(text) <= 60 and bool(_PAPER_LINE.search(text)) and not re.search(r"[.!?]\s+\S.*[.!?]$", text)


def names_a_paper(text, *, record):
    """True for "Form VD2, revised 12 December 2024": the date belongs to a paper or to something still to come.

    ``record``: in a log or a form, "Returns accepted until 18 October 2025" is a rule, not an entry.
    """
    return len(text) <= 80 and bool(_PAPER_DATE.search(text) or record and re.search(r"\b(?:until|before|by)\s+(?=\d|\w+\s+\d)|\d\s*일?\s*(?:\([월화수목금토일]\)\s*)?까지(?!.*(?:함|했|됨|였)\W*$)", text))


_CANCELLED = re.compile(r"\bcancel+ed\b|\bcalled\s+off\b|\bwithdrawn\b|취소", re.I)
_FINISHED = re.compile(r"^\W*(?:done|completed?|finished|closed|sent|fixed)\b|완료|끝남|끝냄|마침", re.I)


def finished(text):
    """True for a status that says the row was carried out."""
    return bool(_FINISHED.search(text)) and not called_off(text)


def called_off(text, *, done=False):
    """True for a status that takes the whole row away: cancelled, to be confirmed, booked.

    ``done``: the day itself says something was done ("Ordered"), so what is still to come does not take it away.
    """
    text = " ".join(text.split())
    if done:
        return bool(_CANCELLED.search(text))
    return bool(text and len(text) <= 60 and (
        _OFF_KO.search(text) if occurrence.korean(text) else _OFF_EN.search(text)))


FAULT = re.compile(r"^(?:reported\s+)?(?:fault|problem|complaint|issue)(?:\s+reported)?$|^(?:고장|불편|신고|접수)\s*(?:내용|사항|증상)$|^증상$", re.I)
FAULT_DAY = re.compile(r"\b(?:call|fault|problem|complaint|reported|logged)\b|신고|접수", re.I)
STAY = re.compile(r"^입원\s*기간$|^(?:hospital\s+stay|in\s+hospital|admitted)$", re.I)
SAME_DAY = re.compile(r"^\W*(?:(?:on\s+)?(?:the\s+)?same\s+day|that\s+(?:same\s+)?day|같은\s*날|당일)\b", re.I)
MINUTES = re.compile(r"\bminutes\b|\b(?:committee|board|council|general|staff|members['’]?)\s+meeting\b|회의록|의사록", re.I)
_SIGNED = re.compile(r"^\W*\S{2,12}(?:\s+\S{1,12})?\s+(?:드림|올림|배상)\W*$")


def signs(text):
    """True for "피예준 드림", the name under a letter."""
    return bool(_SIGNED.match(text))
