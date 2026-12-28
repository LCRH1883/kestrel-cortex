"""Schema for constrained decoding and conservative recovery of literal source fields."""

import re

from caseorg_core.ai.services.mention_candidates import find_dates

from . import fact_grounding as grounding


def _object(properties, required):
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


def _variant(kind):
    names = grounding.FIELDS - (set() if kind == grounding.Kind.DEADLINE else {"deadline"})
    props = {"stance": {"type": "string", "enum": list(grounding.Stance)}}
    props.update({key: {"type": "string", "minLength": 1} for key in sorted(names)})
    required = ["stance", "action"]
    if kind == grounding.Kind.DEADLINE:
        required.append("deadline")
    attr = kind + "_attributes"
    return _object({kind: {"type": "string"}, attr: _object(props, required)}, [kind, attr])


SCHEMA = _object({"extractions": {
    "type": "array", "maxItems": grounding.MAX_CLAIMS, "items": {"oneOf": [_variant(k) for k in grounding.Kind]},
}}, ["extractions"])

_NUMBER = r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]{1,2})?"
_MONEY = rf"(?:(?:CAD|USD|EUR|GBP|KRW) +|[$£€₩] *){_NUMBER}"
_WON = rf"{_NUMBER} *(?:[만억] *)?원"
_AMOUNT = re.compile(
    rf"(?<![\w.,+\-])(?:{_MONEY}(?!\w|[.,]\d)|{_WON}(?=$|[을를이은과에\s.,!?]))"
)
_NEGATION = re.compile(r"\b(?:never|not|\w+n['’]t)\b|지\s*않|적\s*없|(?<!\S)안\s+", re.I)


# High-precision vocabulary for model-generated candidates. Literal grammars
# still run first, and a matching predicate does not establish case relevance.
_CHRONOLOGY_ACTION = re.compile(
    r"\b(?:arriv(?:e[sd]?|ing)|depart(?:ed|s|ing)?|send(?:s|ing)?|sent|"
    r"receiv(?:e[sd]?|ing)|deliver(?:ed|s|ing|y)?|collect(?:ed|s|ing)?|"
    r"ship(?:ped|s|ping)?|forward(?:ed|s|ing)?|return(?:ed|s|ing)?|"
    r"fil(?:e[sd]?|ing)|submit(?:ted|s|ting)?|sign(?:ed|s|ing)?|"
    r"approv(?:e[sd]?|ing)|reject(?:ed|s|ing)?|cancel(?:l?ed|s|l?ing)?|"
    r"pay(?:s|ing)?|paid|repay(?:s|ing)?|repaid|refund(?:ed|s|ing)?|"
    r"transfer(?:red|s|ring)?|deposit(?:ed|s|ing)?|issue[sd]?|open(?:ed|s|ing)?|"
    r"clos(?:e[sd]?|ing)|complet(?:e[sd]?|ing)|suppl(?:y|ied|ies|ying)|"
    r"remov(?:e[sd]?|ing)|delet(?:e[sd]?|ing)|attach(?:ed|s|ing)?)\b"
    r"|(?:보내|보냈|받았|받지|받을|안 받|도착|출발|배달|배송|제출|전달|회신|서명|승인|"
    r"거절|지급|송금|환불|입금|갚|취소|완료|발급|삭제|첨부|반환|반송|수령|수거)"
    r"(?:하|했|했었|해|할|되|됐|겠|지|았|다|어|는|을|습니다)",
    re.I,
)
_NONASSERTION = re.compile(
    r"(?:\b(?:might|may|could|would|if|unless|hypothetical|maybe|appears?|seems?)\b"
    r"|(?:다면|라면|경우|수 *있|으면|하면|것 같))",
    re.I,
)
_DENIAL_CUE = re.compile(r"\b(?:den(?:y|ies|ied)|refut(?:e[sd]?|ing))\b|부인|아니라고", re.I)
_DUE_CUE = re.compile(r"\b(?:by|due|no later than|deadline)\b|까지|기한", re.I)
_PROMISE_CUE = re.compile(r"\b(?:promise[sd]?|undertake[sd]?|undertook|commit(?:s|ted)? to)\b|약속|하기로", re.I)


def may_have_chronology_action(passage: str) -> bool:
    return _CHRONOLOGY_ACTION.search(passage) is not None


_SENTENCE_BREAK = re.compile(r"[.!?。！？](?=\s|$)|\n")
_TRIMMED_CONTEXT = re.compile(
    r"\b(?:not|never|unless|if|denied|promised|undertook)\b|n['’]t|지 *않|다면|라면|으면|하면|(?:겠다고|기로) *약속했",
    re.I,
)


def _missing_qualification(passage: str, start: int, end: int) -> bool:
    prefix = _SENTENCE_BREAK.split(passage[:start])[-1]
    suffix = _SENTENCE_BREAK.split(passage[end:], maxsplit=1)[0]
    return bool(_TRIMMED_CONTEXT.search(prefix) or _TRIMMED_CONTEXT.search(suffix))


def embedded_candidates(passage: str, output: dict) -> dict:
    """Discard unsupported predictions and positive quotes clipped out of qualifications."""
    claims = []
    for claim in output["claims"]:
        action = claim["fields"].get("action", {}).get("text", "")
        span = claim["evidence"]
        evidence = span["text"]
        kind, stance = claim["kind"], claim["stance"]
        if evidence.rstrip(' "”’').endswith(("?", "？")) or not may_have_chronology_action(action):
            continue
        if kind == grounding.Kind.PROMISE and not _PROMISE_CUE.search(evidence):
            continue
        if kind == grounding.Kind.DEADLINE and not _DUE_CUE.search(evidence):
            continue
        if stance == grounding.Stance.REPORTED and (
            _NONASSERTION.search(evidence)
            or (kind == grounding.Kind.REPORTED_EVENT and _missing_qualification(passage, span["start"], span["end"]))
        ):
            continue
        if stance == grounding.Stance.DENIED and not (_NEGATION.search(evidence) or _DENIAL_CUE.search(evidence)):
            continue
        if stance == grounding.Stance.HYPOTHETICAL and not _NONASSERTION.search(evidence):
            continue
        claims.append(claim)
    return {**output, "claims": claims}


def has_amount(passage):
    return _AMOUNT.search(passage) is not None


def complete(quote, kind, attrs):
    """Add only literal, unambiguous spans. All still pass through the unique-quote validator."""
    fields = dict(attrs)
    action = fields.get("action")
    if not isinstance(action, str) or not action or action not in quote:
        return fields
    # Keep the reporting speaker and verb separate from the following clause.
    # Narrow only a unique, literal introductory phrase. Never repair an invented one.
    attribution = fields.get("attribution")
    if (fields.get("stance") == "alleged" and isinstance(attribution, str)
            and quote.startswith(attribution + " ") and _INTRO.fullmatch(attribution)
            and quote.count(attribution.removesuffix(" that")) == 1):
        fields["attribution"] = attribution.removesuffix(" that")
    prefix = quote[:quote.index(action)]
    if fields.get("stance") == "reported" and (
        _NEGATION.search(action) or re.search(r"(?:\bnot|\bnever|n['’]t|(?<!\S)안)\s+$", prefix, re.I)
    ):
        raise grounding.GroundingError("A negated action cannot be a positive account.")
    if fields.get("stance") == "hypothetical":
        condition = re.match(r"If [^,;.!?\n]{1,150}(?=, )", quote, re.I)
        if condition and quote.index(action) > condition.end():
            fields.setdefault("condition", condition[0])
    amounts = list(_AMOUNT.finditer(action))
    if len(amounts) == 1 and quote.count(amounts[0][0]) == 1:
        fields.setdefault("amount", amounts[0][0])
    if kind != grounding.Kind.REPORTED_EVENT or fields.get("stance") not in ("reported", "denied"):
        return fields
    # Recover a literal first person only when immediately before this action.
    if prefix in ("I ", "We ", "나 ", "나는 ", "제가 "):
        fields.setdefault("actor", prefix.strip())
    dates = find_dates(quote)
    if len(dates) == 1 and "date" not in fields:
        date = dates[0]
        before, after = quote[:date.start], quote[date.end:]
        if ((before.endswith((" on ", "On ")) and (not after.strip(" .!?") or before == "On "))
                or (after.startswith("에 ") and after[2:].startswith(action))):
            fields["date"] = date.written
    return fields


# Self-contained, single-clause declarations only. Do not infer a sender from a
# dropped Korean subject or accept a second clause, question, attribution or quote.
_DENIAL = re.compile(
    r"(?:No, )?(?:(?P<actor>I|We|They|He|She|The [a-z]+)|\|) "
    r"(?P<action>(?:(?:did not|didn['’]t|never) (?:get|receive|send|sign|pay|transfer|approve|accept|reject|deliver|return|delete)"
    r"|never (?:got|received)) "
    r"(?:(?:the|a|any|those|these|my|your) )?(?:keys?|payments?|money|funds|documents?|lease|contract|"
    r"receipts?|estimates?|quotes?|offers?|invoices?|files?|parcels?|(?:replacement )?seals?|(?:revised )?budgets?))"
    r"[.!]?", re.I,
)
_KDATE = r"(?:[0-9]{4}년 *)?[0-9]{1,2}월 *[0-9]{1,2}일"
_KOREAN_DENIAL = re.compile(
    r"(?P<actor>[가-힣]{1,12}(?:은|는|이|가)|나|저) (?:아직 )?"
    rf"(?:(?P<date>{_KDATE})에 )?"
    r"(?P<action>(?:[가-힣]{1,12} ){0,2}[가-힣]{1,12}[을를] [가-힣]{1,12}지 않았(?:다|어|어요|습니다))[.!]?"
)
_TRANSFER = re.compile(
    r"(?:네, )?(?:(?P<actor>[가-힣]{1,12})[은는] |제가 )?(?:오늘 |어제 |방금 )?"
    rf"(?P<action>(?:[가-힣]{{1,10}}(?:비|료|금|불)로 )?(?P<amount>{_WON})을 "
    r"(?:보냈|송금했|입금했|갚았|지불했|지급했|반환했|받았|냈)(?:어|어요|다|습니다))[.!]?"
)
_KOREAN_REPORT = re.compile(
    r"(?P<attribution>(?:[가-힣]{1,4} )?[가-힣]{1,10})[은는이가] "
    r"(?P<action>[가-힣]{1,12}[을를이가] "
    r"(?:[가-힣]{1,10}(?:았|었|했|졌|났|냈)|[가-힣]{1,10}[려혀겨져어아] 있었)다고) "
    r"(?:말했|진술했|보고했|했)(?:다|어|어요|습니다)[.]?"
)
_KOREAN_CONDITION = re.compile(
    r"(?P<condition>(?:[가-힣]{1,10} )?[가-힣]{1,10}면), "
    r"(?:(?P<actor>[가-힣]{1,10})[이가은는] )?"
    r"(?P<action>(?:(?:이번|다음) (?:주|달|분기)에 )?"
    r"(?:[가-힣]{1,10} ){0,2}[가-힣]{1,10} 수도 (?:있다|있어|있어요|있습니다))[.]?"
)
# Korean often omits the subject. Keep the destination, object and verb in
# their original order and do not turn a message sender into a stated actor.
_KOREAN_HANDOFF = re.compile(
    r"(?:(?P<actor>제가|저는|나는|[가-힣]{1,10}[은는]) )?"
    rf"(?P<date>{_KDATE})에 "
    r"(?P<action>(?:[가-힣]{1,12}(?:로|에서|에게|에) )?[가-힣]{1,12}[을를] "
    r"(?:돌려줬|돌려주었|반납했|반환했|건넸|전달했|보냈|받았|제출했|발송했|수령했)"
    r"(?:다|어|어요|습니다))[.!]?"
)
_KOREAN_DEADLINE = re.compile(
    r"(?:[\U0001f300-\U0001faff] +)?"
    rf"(?P<actor>[가-힣]{{1,12}})[은는] (?P<date>{_KDATE})에 (?P<due>{_KDATE})까지 "
    r"(?P<action>(?P<task>(?:[가-힣]{1,12}[을를] )?(?:갚|보내|반환하|돌려주|지급하|수리하|제출하|회신하)겠다고) "
    r"약속했(?:다|어|어요|습니다))[.!]?"
)


# The full message must be a single, unqualified declaration. Keep other clauses,
# date ranges, nested reports and uncertain language on the model path.
_NAME = r"[A-Z][a-z]+(?:[-'][A-Z][a-z]+)?"
_SUBJECT = rf"(?:{_NAME}|[Tt]he [a-z]+)"
_SPEAKER = rf"{_SUBJECT} (?:said|stated|confirmed|reported|says|states)"
_INTRO = re.compile(rf"{_SPEAKER} that")
_REPORT = re.compile(
    r"(?:When (?:asked|questioned) about (?:the |a |an )?(?:[a-z]+ ){0,2}[a-z]+, )?"
    rf"(?P<attribution>{_SPEAKER}) that "
    rf"(?P<actor>{_SUBJECT}|it|he|she|they) "
    r"(?P<action>(?:was|were|is|are) (?:not )?[a-z]+|(?:never )?(?:arrived|departed|returned|left))\.?"
)
_PAYMENT = re.compile(
    # A neutral ledger heading may precede a single payment. Never discard free text.
    r"(?:(?:Payroll|Payment|Expense|Refund|Invoice|Transaction) (?:record|entry|report)[.:] )?"
    r"(?P<actor>I|We|They|He|She|The [a-z]+) "
    rf"(?P<action>(?:paid|sent|transferred|refunded|reimbursed|credited|deposited|charged) (?P<amount>{_MONEY})"
    rf"(?: (?:for|to) (?:the )?(?:{_NAME}|[a-z]+))?)[.!]?"
)
_DISAVOWAL = re.compile(
    rf"(?P<actor>{_SUBJECT}) (?P<action>denied (?:signing|receiving|sending|approving|delivering|deleting|removing) "
    r"(?:the |a |any )?[a-z]+)[.]?"
)
_DEADLINE = re.compile(
    r"(?:On (?P<date>[0-9]{1,2} [A-Za-z]{3,9}(?: [0-9]{4})?),? )?"
    r"(?:(?P<actor>I|We)|\|) (?P<action>(?:promise|promised|undertake|undertook) to "
    r"(?P<task>pay|repay|refund|(?:send|return|deliver|file|submit|forward|email|pay|repay|refund|provide|sign|transfer)"
    r" (?:the |a |my |our |your )?(?:[A-Za-z]+ ){0,2}[A-Za-z]+)) "
    rf"(?:to (?P<recipient>{_NAME}) )?(?:by|no later than) (?P<due>[A-Za-z0-9 ,/-]{{3,32}})[.!]?"
)
_WEEKDAY = re.compile(r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)")
_QUALIFIER = re.compile(
    r"\b(?:if|unless|but|or|and|not|never|no|after|before|when|once|until|provided|subject|except|by|without)\b",
    re.I,
)


def _valid_day(text):
    return any(d.written == text and d.precision in ("day", "day without year") for d in find_dates(text))


def _commitment(text, match):
    due = match["due"]
    if _QUALIFIER.search(match["task"]):
        return None
    # A vertical stroke in a scan is ambiguous. Never turn it into an actor.
    promise = {"stance": "reported", "action": match["action"]}
    if match["actor"]:
        promise["actor"] = match["actor"]
    if recipient := match.groupdict().get("recipient"):
        promise["recipient"] = recipient
    if match["date"]:
        promise["date"] = match["date"]
        if promise["date"] == due:
            return None
    for date in (due, promise.get("date")):
        if date and not _WEEKDAY.fullmatch(date) and not _valid_day(date):
            return None
    # The entire commitment supports both suggestions. The promised act is
    # never materialized as a completed event or assigned the due date.
    return {"extractions": [
        {"promise": text, "promise_attributes": promise},
        {"deadline": text, "deadline_attributes": {
            "stance": "reported", "action": match["task"], "deadline": due,
        }},
    ]}


# Require a complete calendar day and a simple past-tense declaration in
# every sentence. Separate quotes let the same actor or verb recur across events.
_DAY = r"[0-9]{1,2} [A-Za-z]{3,9} [0-9]{4}"
_ACCOUNT = re.compile(
    rf"(?P<attribution>{_SPEAKER}) (?:that )?(?P<actor>the [a-z]+|it|he|she|they) "
    r"(?P<action>arrived|departed|returned|did not (?:arrive|depart|return))"
    rf"(?: on (?P<date>{_DAY})| then)?\."
)
_BLANK = re.compile(r"(?:(?:the following|this) )?(?:blank )?page (?:is |was )?intentionally (?:left )?(?:blank|unmarked)\.?", re.I)


def _account(sentence):
    match = _REPORT.fullmatch(sentence) or _ACCOUNT.fullmatch(sentence)
    if match and match.groupdict().get("date") and not _valid_day(match["date"]):
        return None
    return match


_DATED = re.compile(
    rf"(?:On (?P<leading>{_DAY}),? )?"
    rf"(?P<actor>(?:The|the) (?:(?:first|second|third|last) )?[a-z]+|I|We|{_NAME}) "
    r"(?P<action>arrived|departed|(?:received|copied|signed|sent|submitted|collected|returned|filed) "
    r"(?:the |a )(?:[a-z]+ ){0,2}[a-z]+)"
    rf"(?: on (?P<trailing>{_DAY}))?\."
)


def _report(sentence, match):
    fields = {k: v for k, v in match.groupdict().items() if v is not None}
    # The question and answer may mention the same subject. Preserve the
    # whole quote, omitting an optional actor with multiple possible spans.
    if len(re.findall(rf"\b{re.escape(fields['actor'])}\b", sentence)) > 1:
        del fields["actor"]
    return {"reported_event": sentence, "reported_event_attributes": {"stance": "alleged", **fields}}


def _sequence(text):
    sentences = re.split(r"(?<=\.) +", text)
    if len(sentences) > grounding.MAX_CLAIMS:
        return None
    # Accept only a homogeneous series. A qualification in any sentence
    # sends the entire passage to the model. Keep opposing accounts separate.
    reports = _account(sentences[0]) is not None
    entries = []
    for sentence in sentences:
        if text.count(sentence) != 1:
            return None
        if reports:
            report = _account(sentence)
            if not report:
                return None
            entries.append(_report(sentence, report))
            continue
        match = _DATED.fullmatch(sentence)
        if not match or bool(match["leading"]) == bool(match["trailing"]) or _QUALIFIER.search(match["action"]):
            return None
        date = match["leading"] or match["trailing"]
        if not any(d.written == date and d.precision == "day" for d in find_dates(date)):
            return None
        entries.append({"reported_event": sentence, "reported_event_attributes": {
            "stance": "reported", "actor": match["actor"], "action": match["action"], "date": date,
        }})
    return {"extractions": entries}


_LABEL = re.compile(r"(?:[A-Z][a-z]+ |Follow up )(?:notes|record|summary|details)|"
                    r"Entry|Review|Notes|Other|Details|Description|Item|Reference|Date|Amount|"
                    r"접수|비고|확인|추가|기록|항목|내역|일자|금액")


def literal_event(text):
    # Isolated form labels have no assertion. Never discard accompanying prose.
    if len(text) <= 120 and all(_LABEL.fullmatch(part) for part in text.split("\n\n")):
        return {"extractions": []}
    if _BLANK.fullmatch(text):
        return {"extractions": []}
    commitment = _DEADLINE.fullmatch(text) or _KOREAN_DEADLINE.fullmatch(text)
    if commitment:
        return _commitment(text, commitment)
    if report := _account(text):
        return {"extractions": [_report(text, report)]}
    for grammar, stance in (
        (_DENIAL, "denied"), (_KOREAN_DENIAL, "denied"), (_TRANSFER, "reported"),
        (_PAYMENT, "reported"), (_KOREAN_HANDOFF, "reported"),
        (_KOREAN_REPORT, "alleged"),
        (_DISAVOWAL, "denied"), (_KOREAN_CONDITION, "hypothetical"),
    ):
        if match := grammar.fullmatch(text):
            fields = {key: value for key, value in match.groupdict().items() if value is not None}
            if "date" in fields and not _valid_day(fields["date"]):
                return None
            return {"extractions": [{"reported_event": text, "reported_event_attributes": {
                "stance": stance, **fields,
            }}]}
    return _sequence(text) if ". " in text or _DATED.fullmatch(text) else None
