"""A specific expected thing that a source says did not happen on a specific day. Rules only, English and Korean.

A hearing nobody attended, rent that was not paid, a sofa that never arrived. An ordinary denial ("I did not call him on
3 May"), a reply that has not come yet, a plan, a condition and a question are not here. The result always starts with
words that say it did not happen, and the source's own sentence stays in quotation marks behind them.
"""

import re

from . import timeline_occurrence as occurrence

ATTENDANCE, PAYMENT, DELIVERY, PLANNED = "attendance", "payment", "delivery", "planned event"
_KO_NAMES = {ATTENDANCE: "출석·방문", PAYMENT: "지급", DELIVERY: "배송", PLANNED: "예정된 일"}
EN_PREFIX, KO_PREFIX = "Did not happen", "이루어지지 않음"
LABEL = re.compile(
    rf"^(?:{EN_PREFIX}: (?:{ATTENDANCE}|{PAYMENT}|{DELIVERY}|{PLANNED})|{KO_PREFIX}: (?:{'|'.join(_KO_NAMES.values())}))\. [“]")

# ------------------------------------------------------------------ English

_NOT = r"(?:did\s*n[o'’]?t|didnt|never|failed\s+to|neglected\s+to)(?:\s+(?:even|actually|once|bother\s+to))?\s+"
_WAS_NOT = r"(?:was|were|has|have|had)(?:\s*n['’]?t|\s+not|\s+never)(?:\s+been)?\s+"
_NOBODY = r"(?:(?:nobody|no\s*-?one)(?:\s+(?:from|in|on|at)\s+(?:\w+\s+){0,3}?\w+|\s+else)?|none\s+of\s+(?:them|the\s+\w+))\s+"
_OCCASION = (
    r"(?:hearing|trial|appointment|meeting|mediation|arbitration|conference|interview|exam(?:ination)?|deposition|discovery|"
    r"inspection|viewing|consultation|check-?up|session|class|training|closing|handover|visit|shift|court|assessment|"
    r"appraisal|surgery|walk-?through|mediator|tribunal)"
)
_OWED = (
    r"(?:rent|instal?lments?|payments?|deposit|balance|salary|wages?|pay|paycheque|paycheck|child\s+support|spousal\s+support|support|"
    r"alimony|maintenance|mortgage|premium|invoice|fees?|dues|loan|interest|retainer|bonus|commission)"
)
_GOODS = (
    r"(?:deliver(?:y|ies)|parcels?|packages?|shipments?|orders?|goods|materials?|parts?|furniture|sofa|couch|bed|fridge|appliances?|cabinets?|"
    r"windows?|doors?|tiles?|lumber|equipment|machines?|truck|car|vehicle|boxes|stock|supplies|items?|units?|containers?|pallets?|"
    r"flooring|stove|washer|dryer|computers?|laptops?|books|flowers|cake|food)"
)
_EN = (
    (ATTENDANCE, re.compile(
        rf"\b(?:{_NOT}|{_NOBODY})(?:show(?:ed)?(?:\s+up)?|turn(?:ed)?\s+up|attend(?:ed)?(?!\s+(?:\w+\s+){{0,3}}?(?:home|house|property|address|apartment|flat|scene|residence)\b))\b"
        rf"|\b(?:{_NOT}|{_NOBODY})(?:appear(?:ed)?|c[oa]me|go|went|make\s+it|made\s+it|join(?:ed)?)\s+(?:in\s+person\s+)?(?:to|at|for|in)\s+(?:\w+\s+){{0,4}}?{_OCCASION}\b"
        rf"|\b(?:{_NOT}|{_NOBODY})(?:appear(?:ed)?|c[oa]me)(?=\s*(?:$|[.,;!]|(?:on|at|that|as|like|when|yesterday|last|again|either)\b))"
        rf"|\b(?:{_NOT}|{_NOBODY})appear(?:ed)?\s+(?:for|at|in|before)\b"
        rf"|\bmissed\s+(?!(?:a|your|his|her|the|my)\s+(?:call|train|bus|flight)\b)(?:\w+\s+){{0,3}}?{_OCCASION}\b"
        rf"|\b(?:was|were)\s+(?:absent|a\s+no-?\s*show)\b|\b(?:was|were)(?:\s*n['’]?t|\s+not)\s+(?:present\s+)?at\s+(?:the|his|her|their|our|my)\s+(?:\w+\s+){{0,2}}?{_OCCASION}\b"
        rf"|\bneither\b[^.;]*?\b(?:appeared|attended|came|showed\s+up|turned\s+up)\b|\bstood\s+(?:me|us|him|her|them)\s+up\b"
        rf"|\bskipped\s+(?:\w+\s+){{0,3}}?{_OCCASION}\b"
        r"|\bno-?\s*show(?:ed)?\b", re.I)),
    (PAYMENT, re.compile(
        rf"\b{_NOT}(?:pay|paid|make|made|transfer(?:red)?|send|sent|deposit(?:ed)?|repay|repaid|cover(?:ed)?)\s+(?:(?!(?:and|or|to)\b)[\w$'’.,]+\s+){{0,4}}?{_OWED}\b"
        rf"|\b{_NOT}(?:receive|received|get|got)\s+(?:\w+\s+){{0,3}}?(?:rent|instal?lments?|payments?|balance|salary|wages|paycheque|paycheck|support|alimony)\b"
        rf"|\bmissed\s+(?:\w+\s+){{0,3}}?(?:{_OWED})\b"
        rf"|\b{_OWED}\b(?:\s+(?!(?:and|or|but)\b)[\w,'’$.]+){{0,7}}?\s+(?:{_WAS_NOT}(?:paid|made|received|transferred|deposited|sent)|(?:never|didn['’]?t|did\s+not|failed\s+to)\s+(?:came|come|arrived?|go\s+through|went\s+through|clear(?:ed)?)|went\s+unpaid|(?:is|was|remains?|remained)\s+(?:still\s+)?unpaid)\b"
        rf"|\bno\s+(?:\w+\s+)?(?:{_OWED})\s+(?:was|were|came|arrived)\b(?:\s+(?:made|paid|received|in))?", re.I)),
    (DELIVERY, re.compile(
        rf"\b{_GOODS}\b(?:\s+(?!(?:and|or|but)\b)[\w,'’]+){{0,7}}?\s+(?:{_WAS_NOT}(?:delivered|dropped\s+off|shipped)|{_NOT}(?:arrived?|c[oa]me|show(?:ed)?\s+up|turn(?:ed)?\s+up|get\s+here|got\s+here))\b"
        rf"|\b{_NOT}deliver(?:ed)?\s+(?:the|our|my|his|her|their|any|a|an)\b"
        r"|\b(?:no|missed)\s+deliver(?:y|ies)\b(?:\s+(?:was|were|came|arrived)\b(?:\s+made)?)?", re.I)),
    # "The hearing set for September 2 did not go ahead". "No meeting was held" may only say that there was none.
    (PLANNED, re.compile(
        rf"\b(?:the|our|my|your|his|her|their)\s+(?:\w+\s+){{0,2}}?{_OCCASION}\b(?:\s+(?!(?:and|or|but)\b)[\w,]+){{0,5}}?\s+{_NOT}(?:go|went|gone)\s+ahead\b"
        rf"|\b(?:the|our|my|your|his|her|their)\s+(?:\w+\s+){{0,2}}?{_OCCASION}\b(?:\s+(?!(?:and|or|but)\b)[\w,]+){{0,5}}?\s+{_NOT}(?:take|took)\s+place\b", re.I)),
)
_PAID_NOT = re.compile(rf"\b{_NOT}(?:pay|paid|transfer|send\s+(?:it|the\s+money)|repay)\b|\b{_WAS_NOT}paid\b", re.I)
_LIKE_AGREED = re.compile(
    r"\b(?:like|as)\s+(?:he|she|they|we|i|you|it)?\s*(?:was\s+|were\s+|had\s+)?(?:said|promised|agreed|arranged|planned|scheduled|told|supposed)\b", re.I)
# A plan for the day. It counts only when the next clause says that it did not happen.
_EXPECTED = re.compile(
    r"\b(?:(?:was|were)\s+(?:supposed|due|meant|scheduled|booked|expected|to)\b|had\s+(?:agreed|promised|arranged|booked|scheduled)\b"
    r"|(?:agreed|promised|arranged|pledged|undertook)\s+to\b|(?:said|told\s+\w+|promised)\s+(?:that\s+)?(?:he|she|they|it|\w+)\s*(?:would|['’]d)\b|\b(?:said|promised)\s+(?:hed|shed|theyd|youd)\b"
    r"|\bhad\s+(?:an?|the|my|our)\s+(?:\w+\s+){1,3}?(?:booked|scheduled|arranged|planned)\s+(?:for|on)\b"
    r"|(?:was|were|fell)\s+due\b|(?:had|have)\s+an?\s+(?:\w+\s+){0,2}appointment\b)", re.I)
_WAITING = re.compile(r"\bwaited\b|\b(?:was|were)\s+ready\b|\btook\s+the\s+\w+\s+off\b|\bstayed\s+home\b", re.I)
_NEVER_CAME = re.compile(
    r"\b(?:never|did\s*n['’]?t|didnt|did\s+not|failed\s+to|nobody|no\s*-?one|nothing)\s+(?:ever\s+)?(?:c[oa]me|show(?:ed)?|turn(?:ed)?\s+up|arrived?|appear(?:ed)?)\b"
    r"|\bno-?\s*show\b", re.I)
_DONE = r"(?=\s*(?:$|[.,;!]|(?:and|so|come|show|turn\s+up|arrive|appear|attend|pay|make|happen|go|deliver|send|do|bother|take\s+place)\b))"
_THEN_NOT = re.compile(
    r"^\W*(?:(?:but|and|yet|however|though|then|so)\W+)*(?:in\s+the\s+end\W+)?(?:(?:he|she|they|it|we|i|that|(?:the|my|our|his|her)\s+\w+)\s+)?"
    r"(?:just\s+|simply\s+)?(?:never\s+(?:did|came|showed|turned|arrived|paid|happened|appeared|went)|(?:did\s*n['’]?t|did\s+not|didnt|failed\s+to)\b" + _DONE +
    r"|(?:nobody|no\s*-?one)\s+(?:came|showed|turned|appeared)|(?:nothing|no\s+\w+)\s+(?:came|arrived|happened|was\s+(?:paid|made|received|delivered))"
    r"|(?:has|have|had)\s*(?:n['’]?t|not|never)\s+been\s+(?:paid|made|received|delivered)|(?:is|was|remains?|remained)\s+(?:still\s+)?unpaid"
    r"|was\s*(?:n['’]?t|\s+not|\s+never)\s+(?:paid|made|delivered|received|held|done)|(?:was|were)\s+(?:a\s+)?no-?\s*show)", re.I)
_OPEN_EN = re.compile(r"\b(?:yet|still|so\s+far|until|till|as\s+of|before|after|since|between|every|each|any\s+more|anymore|or)\b", re.I)
_DUE_ON = re.compile(r"\b(?:due|payable|owed|owing)\s+(?:on|by)?\s*$", re.I)
_REPLY_EN = re.compile(r"\b(?:repl(?:y|ied)|answer(?:ed)?|response|respond(?:ed)?|call(?:ed)?|e-?mails?|messages?|texts?|letters?|notice)\b", re.I)

# ------------------------------------------------------------------ Korean

_KO_NEG = r"(?:지\s*(?:도|는|를)?\s*(?:않|못\s*하|못\s*했|못\s*한|아니하|아니\s*하)|지\s*(?:도|는|를)?\s*안\s*[하했])"
_KO_OCCASION = (
    r"(?:재판|공판|변론|기일|심문|조정|중재|법정|법원|회의|면담|미팅|약속|상담|진료|검진|검사|예약|수업|강의|시험|교육|면접|총회|모임|협의|협상|"
    r"점검|실사|방문|입주|인수인계|조사|수술|치료|행사|훈련|근무|출근|현장)"
)
_KO_OWED = (
    r"(?:월세|임대료|임차료|차임|할부금|분할금|잔금|중도금|계약금|급여|월급|봉급|임금|양육비|생활비|부양료|대금|대여금|이자|관리비|보증금|합의금|착수금|"
    r"공사비|치료비|수리비|상환금|원리금|원금|퇴직금|수당|위자료|보험료|수수료|사용료|회비|등록금|배상금|정산금|환불금|납입금|[1-3일이삼]차\s*(?:분|금액))"
)
_KO_GOODS_VERB = r"(?:배송|배달|납품|인도|입고|설치)"
_KO_REPLY = re.compile(r"(?:연락|전화|답변|답장|회신|답|문자|메일|이메일|메시지|카톡|통지서?|통보|소식|편지|서면)(?:은|는|이|가|도|을|를)?\s(?!\s*없이)")
_KO = (
    (PAYMENT, re.compile(
        rf"{_KO_OWED}[^.!?]{{0,25}}?(?:(?:(?:지급|납부|납입|입금|송금|변제|상환|이체|결제)(?:을|를|이|가|은|는)?\s*(?:하|되)|내|주|보내|갚|들어오|나오){_KO_NEG}"
        rf"|(?:안|못)\s*(?:냈|내|줬|주|주었|보냈|보내|갚|들어왔|들어와|나왔|나와|받았|받아)"
        rf"|(?:지급|납부|납입|입금|송금|변제|상환|이체|결제)(?:을|를|이|가|은|는)?\s*(?:안|못)\s*[하했됐되돼]"
        rf"|받지\s*못|(?:연체|체납|체불|미납|미지급)(?:[했하됐되되]|이었|였))"
        rf"|(?:미납|미지급|체불|연체)(?:했|하였|됐|되었)")),
    (DELIVERY, re.compile(
        rf"{_KO_GOODS_VERB}(?:이|가|을|를|은|는|도)?\s*(?:(?:하|되|오|이루어지){_KO_NEG}|(?:안|못)\s*[하했됐되돼왔와받])"
        rf"|(?:물건|물품|제품|상품|자재|가구|택배|소포|부품|화물|장비|기계|짐|냉장고|세탁기|소파|침대|에어컨|주문품|식자재|원자재)(?:은|는|이|가|도|들이|들은)?\s[^.!?]{{0,20}}?(?:(?:오|도착하|들어오){_KO_NEG}|(?:안|못)\s*(?:왔|와|도착|들어왔))")),
    (ATTENDANCE, re.compile(
        rf"(?:출석|참석|출두|참여|출근|등원|등교)(?:을|를|은|는|도|조차)?\s*(?:하{_KO_NEG}|(?:안|못)\s*[하했])"
        rf"|(?:나타나|나오){_KO_NEG}|(?:안|못)\s*(?:나타났|나타나|나왔|나와|나오셨)"
        rf"|(?:불출석|결석|결근|불참|노쇼)(?:[했하]|이었|였)|바람\s*(?:맞았|맞혔)"
        rf"|(?:오|가|들르|방문하|찾아오|오시|나오시){_KO_NEG}|(?:안|못)\s*(?:왔|와서|와\s|오셨|오셔|오심|옴|오시|갔|가서)")),
)
_KO_PLAIN_COME = re.compile(rf"^(?:(?:오|가|들르|방문하|찾아오|오시){_KO_NEG}|(?:안|못)\s*(?:왔|와|오|갔|가))")
_KO_WHO_CAME_NOT = re.compile(
    r"(?:비|눈|잠|졸음|생각|기억|손님|신호|소리|정전)(?:가|이|은|는|도)?\s*(?:거의\s*|별로\s*|전혀\s*|하나도\s*)?$")
_KO_PLACE = re.compile(r"([가-힣]+)(?:에|으로|로|에게|한테|까지|에는|에도)(?=\s)")
_KO_TIME_WORD = re.compile(r"(?:일|요일|날|시|분|월|때|시간|당일|오전|오후|아침|저녁|밤|제시간|결국|이후|제때)$")
_KO_EXPECTED = re.compile(
    r"다더니|다던|라던|기로\s*(?:했|하였|되어|돼|한|하고|해\s*놓고|약속)|다고\s*(?:했는데|했지만|하더니|해\s*놓고|했으나|했었는데|한\s)"
    r"|예정(?:이었|이던|된|되어\s*있|돼\s*있|일)|약속(?:했|한|하였|해\s*놓고|하고)|예약(?:했|한|되어|돼|하였)|잡혀\s*있|잡아\s*놓|잡았|잡힌"
    r"|(?:했|하였)어야|기로\s|야\s*(?:했|하는데|할|하였)|지급일|납부일|납기일?|기한|(?:지급|납부|변제|상환)기일|만기|기다렸|예정일|상환일|월급날")
_KO_FAILED = re.compile(rf"{_KO_NEG}|(?<![가-힣])(?:안|못)\s+[가-힣]|(?<![가-힣])안(?:[왔했됐줬냈갔])|무산")
_KO_DENIES = re.compile(r"(?:사실|적|바|일)(?:이|은|도)?\s*(?:없|전혀)|없었")
_KO_SO_I = re.compile(r"^(?:아서?|아|자|았기에|았기\s*때문에)?\s*(?:저는|제가|저희는|저희가|나는|내가|당사는|당사가|본인은)\s")
_KO_SO_FAR = re.compile(r"아직|여태|지금까지|현재")
_KO_REPORTED = re.compile(r"^[가-힣]*(?:다는|다고|는지|음을|은\s*(?:것|사실|줄))")  # "출석하지 않았다는 사실을 알게 되었습니다"
_KO_NOT_THAT_DAY = re.compile(r"^\s*(?:이후|이전|부터|전까지|전에|까지도|현재)")
_KO_NOT_NEGATED_PAST = re.compile(r"(?:지\s*않|안\s*[오하되내주])[가-힣]*(?:으면|겠|을\s*것|을\s*거|는다|아도|라고)")
_KO_THEN = re.compile(r"(?:고|며|아|아서|어서|서|는데|은데|지만|으나|더니|자)$")


def _korean(text):
    return len(re.findall(r"[가-힣]", text)) * 2 > sum(c.isalpha() for c in text)


def _missed_en(passage, start, end):
    a, b = occurrence.date_clause(passage, start, end)
    clause, rest = passage[a:b], passage[b:]
    date_at, date_end = start - a, end - a
    if occurrence.CONDITION_EN.search(clause) or re.search(r"\b(?:until|till|unless)\b", passage, re.I):
        return None
    before, plain = clause[:date_at], clause[:date_at] + " " + clause[date_end:]
    due = bool(_DUE_ON.search(before))
    owed = re.search(rf"\b{_OWED}\b", passage[:b], re.I)
    if re.search(r"(?<!\bcome )(?<!\bcame )(?<!\bstop )(?<!\bdrop )(?<!\bswing )\bby\s*$", before, re.I) and not (due or (owed and _EXPECTED.search(before))):
        return None
    expected = _EXPECTED.search(clause) or due
    # "He was supposed to come on May 20 but never did."
    after = re.split(r"[.!?](?:\s|$)", passage[end:])[0]
    if expected and any(_THEN_NOT.match(after[joint.end():]) for joint in re.finditer(r"[,;–-]\s*|\b(?:but|and|yet)\b", after)):
        said = plain + " " + rest
        return PAYMENT if owed or re.search(r"\bpa(?:y|id)\b", said, re.I) else DELIVERY if re.search(
            rf"\bdeliver|\b{_GOODS}\b", said, re.I) else ATTENDANCE if re.search(
            r"\b(?:come|show|attend|appear|meet|visit|be\s+(?:here|there)|came|showed|turned)\b", said, re.I) else PLANNED
    if _WAITING.search(clause) and _NEVER_CAME.search(after):
        return ATTENDANCE
    if _OPEN_EN.search(re.sub(r"\b(?:still\s+)?(?:is|was|remains?|remained)\s+(?:still\s+)?unpaid\b", " ", plain) if due else plain) and not (
            due and re.search(r"\bpaid\b", plain, re.I) and not re.search(r"\b(?:or|until|before|after|since)\b", plain, re.I)):
        return None
    for kind, pattern in _EN:
        found = pattern.search(plain)
        if not found:
            continue
        # The date must belong to the thing that failed, not to another verb after it: "never came and fixed it on May 5".
        if re.search(r"\b(?:and|then)\s+(?!on\b)\w+", plain[found.end():]) or (
                kind != PAYMENT and _REPLY_EN.search(plain[:found.start()])):
            return None
        return kind
    if due and _EN[1][1].search(passage[:start]):
        return PAYMENT  # "We did not receive the payment that was due on October 15"
    if (_LIKE_AGREED.search(passage[a:]) or due) and _PAID_NOT.search(plain):
        return PAYMENT
    if _LIKE_AGREED.search(passage[a:]) and re.search(rf"\b{_NOT}", plain, re.I):
        return PLANNED
    return None


def _missed_ko(passage, start, end):
    if _KO_NOT_THAT_DAY.match(passage[end:]):
        return None
    a, b = occurrence.date_clause(passage, start, end)
    if occurrence.reports_past(passage[a:end]) and _KO_THEN.search(passage[a:start].rstrip()):
        return None
    clause = passage[a:b + 3]  # with the ending that joins it to the next clause: "온다고 했는데"
    expected = _KO_EXPECTED.search(clause)
    sentence = re.split(r"[.!?。](?:\s|$)", passage[start:])[0]
    text = sentence if expected else passage[start:b]
    text = text[end - start:]
    if occurrence.CONDITION_KO.search(sentence) or _KO_DENIES.search(text) or _KO_NOT_NEGATED_PAST.search(text):
        return None
    if not occurrence.reports_past(sentence) and not re.search(r"않아|않은|못해|못한", sentence):
        return None
    by = re.match(r"\s*까지", text)
    cue = expected.end() - (end - a) if expected else 0  # where the words that make it expected end, in ``text``
    for kind, pattern in _KO:
        found = pattern.search(text)
        if not found:
            continue
        lead = text[:found.start()]
        if _KO_REPORTED.match(text[found.end():]) or (_KO_SO_FAR.search(text) and not (expected and kind == PAYMENT)):
            return None
        if kind != PAYMENT and _KO_REPLY.search(lead + " "):
            return None
        if by and kind != PAYMENT:
            return None
        if kind == ATTENDANCE and _KO_PLAIN_COME.match(found[0]) and not expected:
            places = [m[1] for m in _KO_PLACE.finditer(lead) if not _KO_TIME_WORD.search(m[1])]
            if _KO_WHO_CAME_NOT.search(lead) or any(not re.search(rf"{_KO_OCCASION}$", place) for place in places):
                return None
        if kind == PAYMENT and _KO_SO_I.match(text[found.end():]):
            return None  # "월세를 내지 않아 저는 내용증명을 보냈습니다": the day of the letter, not of the rent
        if occurrence.reports_past(lead[max(0, cue):]):
            return None  # another event stands between the date and the thing that failed
        return kind
    if expected and not by and (found := _KO_FAILED.search(text, max(0, cue))):
        if (_KO_REPLY.search(text[:found.start()]) or _KO_REPORTED.match(text[found.end():]) or _KO_SO_FAR.search(text)
                or occurrence.reports_past(text[max(0, cue):found.start()])):
            return None
        money = re.search(rf"{_KO_OWED}|(?<![가-힣])돈|\d\s*[천만억]?\s*원", sentence)
        gave = re.search(r"(?:안|못)\s*(?:줬|냈|갚|보냈)|(?:주|내|갚|보내)지", text[max(0, found.start() - 2):found.end() + 3])
        return PAYMENT if money and gave else PLANNED
    return None


def missed(passage, start, end):
    """What kind of expected thing did not happen on the day written at ``passage[start:end]``, or None."""
    if occurrence.doubtful(passage, start, end):
        return None
    return (_missed_ko if _korean(passage) else _missed_en)(passage, start, end)


def describe(kind, passage):
    """The wording of the suggestion and of the accepted event. It can only be read as something that did not happen."""
    name = f"{KO_PREFIX}: {_KO_NAMES[kind]}" if _korean(passage) else f"{EN_PREFIX}: {kind}"
    return f"{name}. “{passage}”"


def split(description):
    """(the words that say it did not happen, the source's sentence), or None for any other description."""
    if not (found := LABEL.match(description or "")):
        return None
    return description[:found.end()], description[found.end():].removesuffix("”")
