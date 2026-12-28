"""Does the wording around a date report something that happened? Rules only, English and Korean.

The date's own clause is judged, not the whole sentence: "I emailed you yesterday and have had no answer" reports an
email. ``STATEMENT`` is a plan, a denial, a condition or a due date. ``NOTHING`` is a question, a request or a fact about
a thing (a birth date, a warranty period, a reference number). Neither may be offered as an event.
"""

import re

EVENT, STATEMENT, NOTHING = "event", "statement", "nothing"
MISSED = "missed"  # an expected thing that did not happen: see timeline_missed

# ------------------------------------------------------------------ English

_IRREGULAR = (
    "was were had did went came got gave took made told said met left sent paid bought sold brought broke began saw heard "
    "held kept found felt fell fled flew forgot froze grew hit hung hurt knew laid led lent let lost meant put quit ran rang "
    "read rode rose sat shook shot showed shut sank slept slid slipped spent spoke split stole stood stuck struck swore "
    "threw thought took tore understood woke won wore wrote written withdrew withdrawn drove drew drank ate bit blew built "
    "burnt burst caught chose chosen cost cut dealt dug done gone given taken seen shown known spoken stolen broken thrown "
    "worn driven sold leapt learnt spilt spoilt beat became bent bled overheard undertook gotten been"
).split()
_ED = r"(?!(?:need|seed|shed|shred|feed|speed|weed|breed|bleed|indeed|embed|exceed|proceed|succeed|hundred|kindred|sacred)\b)[a-z]{2,}ed"
PAST_EN = re.compile(
    rf"\b(?!let['’]?s\b)(?:{'|'.join(_IRREGULAR)}|{_ED})\b|['’]ve\b|\bthank(?:s|\s+you)\s+for\s+\w+ing\b"
    rf"|\b(?:good|great|nice|lovely|pleasure) to (?:see|meet|speak|talk|chat)\w*\b",
    re.I,
)
# "is governed by", "are attached": true now, not something that happened then.
_STATE_PASSIVE = re.compile(
    rf"\b(?:is|are|am|be)\s+(?:\w+ly\s+)?(?!(?:made|entered|dated|signed|executed)\b)(?:{'|'.join(_IRREGULAR)}|{_ED})\b", re.I,
)
_PRESENT_EN = re.compile(
    r"\b(?:is|are|am|isn['’]?t|aren['’]?t|i['’]m|it['’]s|has|have|does|do|remains?|appl(?:y|ies)|governs?|costs?|seats?|lives?|"
    r"contains?|includes?|means|resumes?|starts?|begins?|ends?|closes?|opens?|arrives?|comes?|leaves?|picks?|meets?|go|goes|"
    r"takes?|gets?|expires?|covers?|holds?|needs?|wants?|works?|returns?|runs?|terminates?|renews?|falls?)\b", re.I,
)
_ENDS_NOW = re.compile(r"\b(?:ends?|starts?|begins?|closes?|opens?|terminates?|takes? effect)\b|종료|시작|개시|만료|발효", re.I)
_NEG_EN = re.compile(
    r"\b(?:never|not(?!\s+(?:later\s+than|only)\b)|no(?!\s+later\s+than\b)(?!\.?\s*\d)|nobody|none|neither|nor|nothing|cannot)\b"
    r"|n['’]t\b|\b(?:did|was|were|has|have|had|do|does|is|are|could|would|wo|ca|should)nt\b"
    r"|\bfail(?:ed|s|ure|ing)?\s+to\b"
    r"|\bmissed\s+(?:\w+\s+){0,3}(?:payments?|deadline|appointment|meeting|hearing|instalments?|installments?)\b", re.I,
)
_WILL = r"(?<!\ba )(?<!\bnew )(?<!\bthe )(?<!\bher )(?<!\bhis )(?<!\bmy )(?<!\blast )(?<!\btheir )(?<!['’]s )will"
_PLAN_EN = re.compile(
    rf"\b(?:might|(?<![0-9] )may\s+(?=[a-z])|would|could|{_WILL}|shall|planned|scheduled|expected|intended|due(?!\s+to\b)|should|supposed\s+to|subject\s+to|"
    r"in\s+the\s+event|tentative(?:ly)?|aim(?:s|ing|ed)?\s+for|expect(?:s|ing)?\s+to|pencill?ed\s+in|booked\s+(?:in\s+)?for|going\s+to|gonna|about\s+to|plan(?:s|ning)?\s+to|hop(?:e|es|ing)\s+to"
    r"|"
    r"deadline|let['’]?s|must|needs?\s+to|ha(?:s|ve)\s+to)\b"
    r"|^next\s+(?:[\w'’]+\s+){0,3}meeting\s*:|\bto\s+be\s+held\b"
    r"|['’]ll\b|\b(?:is|are|was|were|am|been)\s+(?:\w+ly\s+)?booked\b"
    r"|\b(?:is|are|was|were)\s+to\s+(?!(?:the|a|an|my|our|his|her)\b)\w+",
    re.I,
)
_ASKED_TO = re.compile(
    r"\b(?:agreed|decided|hoped|asked|told|wanted|offered|arranged|invited|required|ordered|requested|instructed)\b[^.;]*?\bto\s+"
    r"(?!(?:the|a|an|my|our|his|her|their|your|me|us|him|them|you|this|that)\b)[a-z]+\b", re.I,
)
_PROGRESSIVE = re.compile(r"(?:\b(?:is|are|am)|['’](?:s|re|m)|\bim)\s+(?:\w+\s+){0,2}?\w{2,}ing\b"
    r"|\b\w+\s+(?:coming|arriving)\b", re.I)
_AHEAD = re.compile(
    r"\b(?:tomorrow|next\s+(?:week|month|year|mon|tues|wednes|thurs|fri|satur|sun))|(?<![가-힣])(?:내일|모레|다음\s*(?:주|달|해))", re.I,
)
_CALLED_OFF = re.compile(
    r"\b(?:was|were|been|got|is)\s+(?:(?:later|then|since|\w+ly)\s+)?"
    r"(?:cancell?ed|postponed|called\s+off|rescheduled|deferred|pushed\s+back|moved\s+to)\b", re.I)
# "We moved the visit to Tuesday" gives the new day. "We moved it on Tuesday" dates the change.
_SET_FOR_EN = re.compile(
    r"\b(?:(?:set|fixed|arranged|booked|proposed|cancell?ed|called\s+off)(?:\s+[\w'’-]+){0,5}\s+for"
    r"|agenda\s+lists?(?:\s+[\w’'-]+){0,5}\s+for|(?:rescheduled|moved|postponed|put\s+off|pushed(?:\s+[\w'’-]+){0,4}\s+back|delayed|deferred|adjourned|brought\s+forward)"
    r"(?:\s+[\w'’-]+){0,5}\s+(?:for|to|until|till|from))\s+(?:the\s+)?(?:\w+day,?\s+)?$", re.I)
_AS_PLANNED = re.compile(r"\bas\s+(?:planned|scheduled|expected)\b", re.I)
_IF_EN = re.compile(r"\b(?:if|unless|provided\s+that|as\s+long\s+as|whether)\b", re.I)
_IF_START = re.compile(r"^\W*(?:if|unless|had\s+(?:the|he|she|it|they|we|i|you|my|our|your)\b(?=.*\b(?:would|could|might)\b)|should\s+(?:the|he|she|it|they|we|you))\b", re.I)
# These doubt the whole sentence, wherever the date is.
_DOUBT = re.compile(
    r"\b(?:hypothetical(?:ly)?|suppose|assuming|for\s+example|den(?:y|ies|ied)|disput(?:e|es|ed)|unconfirmed|rumou?red|"
    r"pending\s+confirmation|alleged(?:ly)?)\b|부인(?=[하했함])|소문", re.I,
)
_ASKS_EN = re.compile(
    r"^\W*(?:(?:and|so|ok|hi|hey|btw)\W+)?(?:(?:when|where|who|what|why|how)\s+)?(?:did|does|do|is|are|was|were|has|have|can|could|will|would)n?['’]?t?\s+"
    r"(?:you|he|she|they|we|i|it|anyone|someone|there)\b", re.I,
)
_ABOUT_EN = re.compile(
    r"\bdate\s+of\s+birth\b|\bd\.?o\.?b\b"
    r"|\b(?:valid|in\s+force|in\s+effect|covered|insured)\s+(?:from|until|till|through|to|since|for)\b"
    r"|\bgood\s+(?:until|till|through)\b"
    r"|\bexpir(?:es|y)\b|\b(?:runs?|covers?|extends?|lasts?)\s+(?:from|until|through|to)\b|\bmodel\s+year\b"
    r"|\bha(?:s|ve)\s+been\s+(?:open|in\s+business|a\s+(?:member|resident|customer|tenant))\b", re.I,
)
_BORN = re.compile(r"\bborn\b|(?:년|월|일)생|태어|출생|생년월일", re.I)
_BABY = re.compile(r"\b(?:son|daughter|child|baby|twins|kids?)\b|아들|딸|아이|아기|쌍둥이", re.I)
_REQUEST = re.compile(r"^\W*(?:please|kindly)\b(?!\s+(?:note|find|see|be\s+(?:advised|aware|informed))\b)|주십시오|주세요|바랍니다|부탁\s*(?:드|합)"
    r"|주시기", re.I)
_NUMBER_BEFORE = re.compile(
    r"(?:\b(?:reference|ref\.?|model|version|(?:file|invoice|case|claim|policy|order|serial|account)\s+(?:no\.?|number|#))"
    r"|(?:문서|참조|접수|사건|관리|주문|계약|송장)\s*번호|번호)\s*[:#]?\s*$", re.I,
)
_STANDARD_AFTER = re.compile(r"^\s*(?:(?:standard|edition|model|version|act|tax|budget|season|code|rules|census)\b|기준|개정|연식|형\s|판\s)", re.I)
_ACT_BEFORE = re.compile(r"\b(?:Act|Code|Regulations?|Rules|Standard)\s*,?\s*(?:of\s+)?$")
_MADE_THEN = re.compile(r"\b(?:built|constructed|founded|established|manufactured)\b|지어진|지은|건축된|건립된|준공(?:된|되|됐)|설립된|제작된", re.I)

_BREAK_EN = re.compile(
    r"[,;:]\s+|\s+[-–—]+\s+|[.!?]+\s+|\s+(?P<join>and|but|or|then)\s+"
    r"|\s+(?:so|because|although|though|while|whereas|that|than|which|who|when|where|as(?!\s+(?:of|soon|well|a|an|planned|scheduled|expected)\b))\s+"
    r"|(?P<said>\s+(?:(?:saying|asking|claiming)\s+|(?=(?:i|she|he|they|we|it)\s+(?:will|would|could|can|won|did|is|are|was|were|has|had)(?:n['’]?t)?\b)))",
    re.I,
)
_SUBJECT = re.compile(r"(?:i|we|he|she|they|it|you|the|a|an|my|our|his|her|their|your|this|that|these|those|nobody|someone|no)\b"
    r"|[A-Z]", 0)

# ------------------------------------------------------------------ Korean

_HANGUL = re.compile(r"[가-힣]")
_PAST = "".join(chr(code) for code in range(0xAC00, 0xD7A4) if (code - 0xAC00) % 28 == 20 and chr(code) not in "있겠")
# 사고, 신고, 보고, 다고: words ending in 고 that do not join two verbs.
_NOT_JOINS = "경보사창광재신권선충최원피참예장중다라냐자해금투기수상항공리"
_BREAK_KO = re.compile(
    rf"(?P<loose>(?<![{_NOT_JOINS}])고|(?<=[가-힣])며|(?:해|하여|어|아|여|져|와|가|나|려|라|러|겨|켜|워)서|더니|[보가오]니까)(?=[\s,])(?!\s+(?:있|계[시셨]|싶))[\s,]+"
    r"|(?:(?<!가운)(?<!그런)데|지만|으나|니까|자마자|(?<!예정)(?<!계획)대로|으므로|때문에)(?=[\s,])[\s,]+|[,;]\s+|[.!?。]+\s+"
    # "발송하였으니 확인 바랍니다", and a chat sentence that ends without a full stop: "한바탕 했어 말이 안 통해".
    rf"|(?<=[{_PAST}])으니\s+|(?<=[{_PAST}])(?:어요?|음|습니다|네요?|거든요?)[~!ㅠㅜㅋㅎ]*\s+",
)
_NEG_KO = re.compile(
    r"지\s*(?:도|는|를)?\s*(?:않|못)|(?<![가-힣])(?:안|못)\s+(?!것)[가-힣]|못\s*(?:하|했|한|받|갔|왔|봤)|없(?![이애앴])|아무도|아니(?:었|라|에요|요|다|고)",
)
_PLAN_KO = re.compile(
    r"예정|계획(?!서)|기로\s*(?:했|하였|한|되|돼|합의|결정|정했)|려고|예약(?:되어|돼|이|입|한\s*상태|해\s*(?:두|둔|놨|놓|뒀))|기한|마감일|까지\s*(?:내야|해야)|해야\s"
    r"|(?:취소|연기)\s*(?:처리\s*)?(?:되|됐|된|건(?:입니다|이다|임|\b)|[.)]?\s*$)|미뤄(?:지|졌|진)|미루어(?:지|졌|진)",
)
# "12월 10일로 지정되었습니다": the day that was set, not the day it was set.
_SET_FOR_KO = re.compile(
    r"^\s*(?:\([^)]*\)\s*)?(?:(?:오전|오후|저녁)?\s*\d{1,2}시(?:\s*\d{1,2}분)?\s*)?(?:으)?로\s*"
    r"(?:(?:기일|일정|날짜|시간)(?:이|가|을|를)?\s*)?(?:다시\s+|새로\s+|최종\s+)?"
    r"(?:지정|변경|정해|정하|정했|잡[았혔아히혀]|연기|미뤄|미루|미뤘|확정|조정|예정|예약|옮[겨기겼]|앞당|당[겨겼]|재지정|통지)")
# "2월 말에 퇴사한 직원", "2주 전 요청드린 견적서": a verb in the past that describes the next noun.
_DESCRIBES_KO = re.compile(
    r"^(?:\S+\s+){0,5}?\S*?(?P<verb>(?!\S*(?:예정|예약|지정|계획|약속|필요|가능|중요|정확|동일|유사|심각|부당|적절|특별|다양|충분|불편|상당|명확|분명|확실|"
    r"관|대|위|의|인|무관|해당|비슷|친|어떠|이러|그러|저러|간단|복잡|이상|궁금|완전|안전|위험|적합|타당|부족|과도|억울|황당|친절|성실|단순|사소|대단|"
    r"무례|불리|유리|곤란|편안|급|건강|편리|정당|부실|허술|막연|솔직|신속|철저)(?:한|된))[가-힣]{2,}(?:한|된|하신|되신|드린)"
    r"|(?:보낸|보내신|받은|받으신|만난|산|찍은|맡긴|빌린|빌려준|빌려간|낸|준|주신|쓴|들은|나온|들어온|깨진|고장난|잃어버린|다친|주고받은|맺은|열린|생긴|"
    r"일어난|벌어진|넣은|시킨|고친|떠난|끝난|올린|옮긴|가져간|가져온|데려간|부순|망가진|망가뜨린|때린|훔친|남긴|건넨|넘긴|잡힌|걸린|내린|붙인))"
    r"\s+(?P<head>[가-힣]+)")
_NOT_DESCRIBED = re.compile(r"^(?:사실|적|바|일|것|게|거|건|경우|상태|채|이상|날|뒤|후|다음|대로|이후|지|만큼|듯|줄)(?:[은는이가을를도에]|에는)?$")
# "1998년에 사용승인을 받은 건물입니다": what the thing is.
_THING_KO = re.compile(
    r"(?:한|된|은|긴|진|난|린)\s+(?:[가-힣]+\s+)?(?:건물|아파트|주택|빌라|회사|업체|기업|법인|기관|단체|학교|제품|모델|차량|차|기계|브랜드|식당|가게)"
    r"(?:입니다|이다|이에요|예요|이야|야|임|이며|이고|으로)")
_IF_KO = re.compile(r"(?:다면|라면|으면|하면|되면|오면|가면|(?<!보)시면|거든)(?![가-힣])|경우(?!도)|만약|만일|가정(?=하|해|한|할)")
_ASKS_KO = re.compile(r"(?:습니까|입니까|나요|까요|[인은는던신한]가요|었니|았니|했니|을까|일까)\W*$")
_ABOUT_KO = re.compile(r"유효|보증\s*기간|대여\s*기간|계약\s*기간|기간은|적용(?:됩|된다)|연식|살\s*(?:이|이\s)?\s*(?:됐|되었|돼)")
_GONE_KO = re.compile(r"어제|어젯|그제|그저께|간밤|지난|전\s*$|작년")
_HABIT = re.compile(r"\b(?:every|each|always|usually)\b|매달|매월|매주|매년|매일|마다|항상", re.I)
_QUOTED = re.compile(r"[가-힣](?:다고|라고|냐고|자고)(?=\s)")
_NOMINAL_KO = re.compile(r"(?:터져|깨져|부러져|무너져|넘어져|고장\s*나|불\s*나|불이\s*나|사고\s*나|사고가\s*나)서"
    r"|(?:보낸|받은|체결한|작성한|서명한|만난|지급한|송금한|제출한|발송한|통화한|방문한|구입한)(?=\s)"
    r"|(?:[은한된본간온신]|[가-힣]은)\s+(?:바|적)(?:이|도|은)?\s*(?:한\s*번\s*|여러\s*번\s*)?있"
    r"|(?:버림|나감|나옴|들어옴|들어감|다녀옴|다녀감|가져감|보냄|받음|고장\s?남|끝남|터짐|깨짐|사라짐|넘어짐)(?=\W*$|\s*[,.])"
    r"|(?:[함됨]|완료|체결|도착|접수|종료|퇴원|입원|퇴사|입사|해지|통보|송달|선고)(?:\W*$|\s*[,.])")


CONDITION_EN, CONDITION_KO = _IF_EN, _IF_KO


def _final(char):
    """The final consonant of one Hangul syllable, as its position in the Unicode order."""
    return (ord(char) - 0xAC00) % 28


def _past_ko(text):
    """A syllable closed by ㅆ marks the past, except 있 (is) and 겠 (will)."""
    if any(_final(c) == 20 and c not in "있겠" for c in _HANGUL.findall(text)):
        return True
    if re.search(r"(?<![다라자냐])더라(?:고요?|구요?)?(?![가-힣])", text):  # "소리 지르더라": what the writer saw
        return True
    return bool(re.search(r"[가-힣]\s*대로(?![가-힣])", text)
                and any(_final(m[1]) == 4 for m in re.finditer(r"([가-힣])\s*대로(?![가-힣])", text)))


def _will_ko(text):
    """겠, and a syllable closed by ㄹ before 것, 거, 게 or 께."""
    ends = re.finditer(r"([가-힣])\s*(?:것|거(?=야|예요|에요|다|라|고|니|임|\W|$)|[게께]요?(?![가-힣]))", text)
    return "겠" in text or any(_final(m[1]) == 8 and m[1] not in "월일" for m in ends)


def korean(text):
    return len(_HANGUL.findall(text)) * 2 > sum(c.isalpha() for c in text)


# ------------------------------------------------------------------ clauses


def _pieces(passage, pattern, keep):
    """Split into clauses. No break is taken inside the date wording at ``keep``."""
    rows, at = [], 0
    for match in pattern.finditer(passage):
        if match.start() < keep[1] and keep[0] < match.end():
            continue
        # "She told me on May 5 she couldn't pay" breaks after the date. "I doubt he was there on May 5" does not break.
        if match.groupdict().get("said") is not None and match.start() < keep[1]:
            continue
        rows.append((at, match.start(), match))
        at = match.end()
    rows.append((at, len(passage), None))
    return rows


def _date_clause_en(passage, start, end):
    a, b = _english_clause(passage, start, end)
    return passage[a:b]


def _english_clause(passage, start, end):
    rows = _pieces(passage, _BREAK_EN, (start, end))
    merged = []
    for a, b, stop in rows:
        text = passage[a:b]
        previous = merged[-1] if merged else None
        joined = previous and previous[2] and previous[2]["join"] and not _SUBJECT.match(text)
        if joined and previous[2]["join"].lower() == "but" and PAST_EN.match(text):
            joined = False  # "planned to meet on Monday but met on Tuesday"
        # "never came and fixed it": the denial still covers the second verb.
        if joined and (_NEG_EN.search(passage[previous[0]:previous[1]]) or _PLAN_EN.search(passage[previous[0]:previous[1]])):
            merged[-1] = (previous[0], b, stop)
        else:
            merged.append((a, b, stop))
    at = next(i for i, (a, b, _) in enumerate(merged) if start < b or i == len(merged) - 1)
    low = high = at

    def text():
        return passage[merged[low][0]:merged[high][1]]

    def has_verb(value):
        # In a lead-in like “at the end of the shift”, the verb follows the comma.
        value = re.sub(r"\bthe\s+(?:start|end)\s+of\b", " ", value, flags=re.I)
        return any(p.search(value) for p in (PAST_EN, _PRESENT_EN, _PLAN_EN, _NEG_EN, _PROGRESSIVE))

    while not has_verb(text()) and high - low + 1 < len(merged):
        if high + 1 < len(merged) and (at == 0 or low == 0):
            high += 1
        elif low:
            low -= 1
        else:
            break
    return merged[low][0], merged[high][1]


def _sentence_end(passage, end):
    stop = re.search(r"[.!?。？]+(?=\s|$)", passage[end:])
    return passage[end:][stop.start():stop.end()] if stop else ""


def _describes_ko(passage, end, stop):
    """True when the date belongs to a past verb that describes a noun, whatever the sentence goes on to say."""
    match = _DESCRIBES_KO.match(re.sub(r"^\s*(?:\([^)]*\))?\s*(?:일자로|일자|에|경|쯤|중|부로)*\s*", "", passage[end:stop]) + " ")
    if not match or _NOT_DESCRIBED.match(match["head"]):
        return False
    if match["verb"] == "잡힌" and _PLAN_KO.search(passage[end:stop]):
        return False  # "잡힌 회의가 취소되었습니다" describes an appointment that was cancelled.
    if re.search(r"(?:아직|여태|지금까지).*(?:없|않|못|안\s)", passage[end:]):
        return False  # "6월 3일에 보낸 메일에 아직 답장이 없습니다"
    if re.match(r"\S*\s*(?:한\s*\S+\s*|전혀\s*|아무도\s*)?없", passage[end:stop].partition(match[0])[2]):
        return False  # "저에게 전화한 사람은 없었습니다"
    return not (_NEG_KO.search(match[0]) or _PLAN_KO.search(match[0]) or re.search(r"기로\s|까지|이후|이전", match[0]))


def asks(passage, start, end):
    mark = _sentence_end(passage, end)
    if "?" in mark or "？" in mark:
        return True
    if korean(passage):
        return bool(_ASKS_KO.search(passage))
    return bool(_ASKS_EN.search(passage))


def _judge_en(passage, start, end, *, loose):
    clause, after = _date_clause_en(passage, start, end), passage[end:]
    if _SET_FOR_EN.search(passage[:start]):
        return STATEMENT
    if _AS_PLANNED.search(clause):
        clause = _AS_PLANNED.sub(" ", clause)
        if not PAST_EN.search(clause):
            return STATEMENT
    if _IF_START.search(passage) or _IF_EN.search(clause) or _NEG_EN.search(clause) or _PLAN_EN.search(clause):
        return STATEMENT
    if _CALLED_OFF.search(clause) and _CALLED_OFF.search(after):
        return STATEMENT  # "the hearing on June 30 was cancelled": the day of the hearing, not of the change
    asked = _ASKED_TO.search(passage[:start])
    if asked and passage[asked.end():start].count(".") == 0 and clause.find(asked[0].split()[-1]) >= 0:
        return STATEMENT
    if PAST_EN.search(_STATE_PASSIVE.sub(" ", clause)):
        return EVENT
    if _AHEAD.search(clause) or _PROGRESSIVE.search(clause):
        return STATEMENT
    if _PRESENT_EN.search(clause):
        now = re.search(r"\b(?:today|now|this (?:morning|afternoon|evening))\b", passage[start:end], re.I)
        return EVENT if now and _ENDS_NOW.search(clause) else STATEMENT if loose else NOTHING
    return NOTHING if loose else EVENT


def _judge_ko(passage, start, end, *, loose):
    rows = _pieces(passage, _BREAK_KO, (start, end))
    at = next(i for i, (a, b, _) in enumerate(rows) if start < b or i == len(rows) - 1)
    # A comma immediately after the day can introduce a plan as well as a completed act.
    if rows[at][2] and rows[at][2][0].startswith(",") and re.fullmatch(r"\s*에?\s*", passage[end:rows[at][1]]):
        rows[at] = (rows[at][0], *rows[at + 1][1:])
    clause, after = passage[rows[at][0]:rows[at][1]], passage[rows[at][1]:]
    if rows[at][2]:
        clause += rows[at][2][0].rstrip()
    if _SET_FOR_KO.match(passage[end:]):
        return STATEMENT
    if _describes_ko(passage, end, rows[at][1]):
        return EVENT
    quoted = list(_QUOTED.finditer(clause))
    if quoted and quoted[-1].start() >= end - rows[at][0]:
        said = clause[quoted[-1].end():]
        inner = clause[:quoted[-1].end()]
        # "금요일에 온다고 했습니다": the Friday may be the promised day, so only a past inner verb settles it.
        coming = loose and re.search(r"요일|주말|\d\s*일", passage[start:end])
        # "1월 5일에 돈을 갚겠다고 약속하였습니다" is as likely the day of the payment as the day of the promise.
        if re.match(r"\s*(?:에\s+)?(?:\S+\s+)?\S*(?:때|에서|당시|중에?|자리에)(?=[\s,])", passage[end:]):
            coming = False  # "1월 15일 상담 때 환불이 된다고 하셨습니다": the day it was said
        coming = coming or (re.match(r"\s*(?:에|까지)(?![가-힣])", passage[end:]) and _will_ko(inner))
        if _past_ko(said) and coming and not _past_ko(inner):
            return STATEMENT
        if _past_ko(said):
            clause = passage[start:end] + " " + said
    if "대로" in clause and _past_ko(clause):
        clause = re.sub(r"(?:예정|계획)대로", " ", clause)
    if _IF_KO.search(clause) or _NEG_KO.search(clause) or _PLAN_KO.search(clause) or _will_ko(clause):
        return STATEMENT
    if _past_ko(clause) or _NOMINAL_KO.search(clause):
        return EVENT
    joiner = rows[at][2]
    # "만나서", "가고", "오며" take their tense from the verb that follows. So does a date set off by a comma.
    if joiner and (joiner["loose"] or joiner[0].startswith(",")) and after:
        if _past_ko(after) or _NOMINAL_KO.search(after):
            return EVENT
        if _PLAN_KO.search(after) or _will_ko(after) or _IF_KO.search(after):
            return STATEMENT
        if _GONE_KO.search(passage[start:end]):
            return EVENT
    if _AHEAD.search(clause):
        return STATEMENT
    if not loose and re.search(r"(?:하여|되어)\s", clause[end - rows[at][0]:]):
        return EVENT  # "2017년 9월 23일에 결혼하여 딸 하나를 두고 있습니다"
    if re.search(r"(?:다|요|죠|야|어|아|해|돼|셔|임)\W*$", clause):
        now = re.search(r"오늘|금일|지금|방금", passage[start:end])
        return EVENT if now and _ENDS_NOW.search(clause) else STATEMENT if loose else NOTHING
    return NOTHING if loose else EVENT


def _requested(passage, start, end):
    if not _REQUEST.search(passage):
        return False
    # "통지서를 발송하였으니 확인 부탁드립니다": the request comes after what was done.
    a, b = date_clause(passage, start, end)
    return not (korean(passage) and _past_ko(passage[a:b]) and not _REQUEST.search(passage[a:b]))


def doubtful(passage, start, end):
    """A question, a request or a matter in dispute: nothing in it is reported as a fact."""
    return bool(asks(passage, start, end) or _requested(passage, start, end) or _DOUBT.search(passage) or _IF_START.search(passage))


def judge(passage, start, end, *, loose=False, year_only=False):
    """EVENT, STATEMENT or NOTHING for the date wording at ``passage[start:end]``.

    ``loose`` is wording that needs a past verb to point at a past day: "on Friday", "yesterday", "April 3".
    """
    before, after = passage[:start], passage[end:]
    if asks(passage, start, end) or _requested(passage, start, end) or _NUMBER_BEFORE.search(before):
        return NOTHING
    if (_BORN.search(passage[max(0, start - 60):end + 12]) and not _BABY.search(passage)) or _STANDARD_AFTER.match(after):
        return NOTHING
    if loose and re.search(r"\b(?:the|your|our|my)\s+$", before, re.I) and re.match(r"\s+[a-z]{3,}", after):
        return NOTHING  # "the October 3 trip"
    if loose and _HABIT.search(passage):
        return NOTHING
    if _ABOUT_EN.search(passage) or _ABOUT_KO.search(passage):
        return NOTHING
    if _THING_KO.search(after):
        return NOTHING
    if year_only and (_ACT_BEFORE.search(before) or _MADE_THEN.search(passage)):
        return NOTHING
    if _DOUBT.search(passage):
        return STATEMENT
    return (_judge_ko if korean(passage) else _judge_en)(passage, start, end, loose=loose)


def date_clause(passage, start, end):
    """(start, end) of the clause that holds the date and, if it has no verb, the one that completes it."""
    if not korean(passage):
        return _english_clause(passage, start, end)
    rows = _pieces(passage, _BREAK_KO, (start, end))
    at = next(i for i, (_, b, _) in enumerate(rows) if start < b or i == len(rows) - 1)
    last = at
    while last + 1 < len(rows) and not _past_ko(passage[rows[at][0]:rows[last][1]]) and rows[last][2] and (
        rows[last][2]["loose"] or rows[last][2][0].startswith(",")
    ):
        last += 1
    return rows[at][0], rows[last][1]


def reports_past(passage):
    """A past verb anywhere, so a date after the document's own date is not read as a plan."""
    return bool(PAST_EN.search(_STATE_PASSIVE.sub(" ", passage)) or _past_ko(passage) or _NOMINAL_KO.search(passage))


def separate(passage, end, start, *, verb=True):
    """True when a clause ends between two dates, so each can belong to its own event."""
    gap = passage[end:start] + " "
    if korean(gap):
        # "누수가 발생하여 3월 11일 보수했다", "6월 10일 제출한 신청서가 6월 13일 반려되었다"
        return bool(_BREAK_KO.search(gap) or re.search(r"(?:하여|되어)\s+$", gap)
                    or (_describes_ko(gap, 0, len(gap)) and re.search(r"[이가은는]\s+$", gap)))
    return bool(_BREAK_EN.search(gap) and (not verb or PAST_EN.search(gap)))
