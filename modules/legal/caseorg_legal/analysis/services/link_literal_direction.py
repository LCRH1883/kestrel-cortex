"""Compare complete assertions with an exact identifier or a distinctive object title."""

import re
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation

from caseorg_core.ai.services.machine_orders import speaks_to_a_computer
from caseorg_legal.arguments.models import EvidenceUse


RECEIPT_RULE = "selected-claim-chat-receipt-v1"
ASSERTION_RULE = "selected-claim-literal-assertion-v1"

_ID = r"[A-Z][A-Z0-9]{0,23}-[0-9]{2,24}"
_REFERENCES = re.compile(rf"(?<![A-Za-z0-9_-]){_ID}(?![A-Za-z0-9_-])")
_ENGLISH_ACTIONS = {
    "receive": "received", "send": "sent", "submit": "submitted",
    "approve": "approved", "reject": "rejected", "sign": "signed",
    "file": "filed", "deliver": "delivered", "pay": "paid",
    "cancel": "cancelled", "open": "opened", "close": "closed",
    "complete": "completed", "issue": "issued", "upload": "uploaded",
    "attend": "attended", "inspect": "inspected", "review": "reviewed",
    "repair": "repaired", "install": "installed", "remove": "removed",
    "return": "returned", "order": "ordered",
    "acknowledge": "acknowledged", "authorize": "authorized", "record": "recorded",
    "withdraw": "withdrew", "notify": "notified", "release": "released",
    "execute": "executed", "terminate": "terminated", "amend": "amended",
    "refund": "refunded", "disclose": "disclosed", "verify": "verified",
    "transfer": "transferred", "deposit": "deposited", "confirm": "confirmed",
    "replace": "replaced", "accept": "accepted", "refuse": "refused",
    "request": "requested", "demand": "demanded",
}
_KOREAN_ACTIONS = {
    "receive": ("받았다", "받지 않았다", "안 받았다"),
    "send": ("보냈다", "보내지 않았다", "안 보냈다"),
    "submit": ("제출했다", "제출하지 않았다", "안 제출했다"),
    "file": ("접수했다", "접수하지 않았다", "안 접수했다"),
    "approve": ("승인했다", "승인하지 않았다", "안 승인했다"),
    "reject": ("거절했다", "거절하지 않았다", "안 거절했다"),
    "sign": ("서명했다", "서명하지 않았다", "안 서명했다"),
    "deliver": ("전달했다", "전달하지 않았다", "안 전달했다"),
    "pay": ("지급했다", "지급하지 않았다", "안 지급했다"),
    "cancel": ("취소했다", "취소하지 않았다", "안 취소했다"),
    "complete": ("완료했다", "완료하지 않았다", "안 완료했다"),
    "issue": ("발급했다", "발급하지 않았다", "안 발급했다"),
    "upload": ("업로드했다", "업로드하지 않았다", "안 업로드했다"),
    "attend": ("참석했다", "참석하지 않았다", "안 참석했다"),
    "inspect": ("점검했다", "점검하지 않았다", "안 점검했다"),
    "review": ("검토했다", "검토하지 않았다", "안 검토했다"),
    "repair": ("수리했다", "수리하지 않았다", "안 수리했다"),
    "install": ("설치했다", "설치하지 않았다", "안 설치했다"),
    "remove": ("제거했다", "제거하지 않았다", "안 제거했다"),
    "return": ("반환했다", "반환하지 않았다", "안 반환했다"),
    "order": ("주문했다", "주문하지 않았다", "안 주문했다"),
    "acknowledge": ("확인했다", "확인하지 않았다", "안 확인했다"),
    "authorize": ("허가했다", "허가하지 않았다", "안 허가했다"),
    "record": ("기록했다", "기록하지 않았다", "안 기록했다"),
    "withdraw": ("철회했다", "철회하지 않았다", "안 철회했다"),
    "notify": ("통지했다", "통지하지 않았다", "안 통지했다"),
    "release": ("공개했다", "공개하지 않았다", "안 공개했다"),
    "execute": ("체결했다", "체결하지 않았다", "안 체결했다"),
    "terminate": ("해지했다", "해지하지 않았다", "안 해지했다"),
    "amend": ("수정했다", "수정하지 않았다", "안 수정했다"),
    "refund": ("환불했다", "환불하지 않았다", "안 환불했다"),
    "disclose": ("고지했다", "고지하지 않았다", "안 고지했다"),
    "verify": ("검증했다", "검증하지 않았다", "안 검증했다"),
    "transfer": ("이체했다", "이체하지 않았다", "안 이체했다"),
    "deposit": ("입금했다", "입금하지 않았다", "안 입금했다"),
    "confirm": ("확정했다", "확정하지 않았다", "안 확정했다"),
    "replace": ("교체했다", "교체하지 않았다", "안 교체했다"),
    "accept": ("수락했다", "수락하지 않았다", "안 수락했다"),
    "refuse": ("거부했다", "거부하지 않았다", "안 거부했다"),
    "request": ("요청했다", "요청하지 않았다", "안 요청했다"),
    "demand": ("요구했다", "요구하지 않았다", "안 요구했다"),
}
_ENGLISH_FORMS = {form: (action, negative) for action, affirmative in _ENGLISH_ACTIONS.items()
                  for form, negative in ((affirmative, False), (f"did not {action}", True),
                                         (f"didn't {action}", True), (f"didn’t {action}", True),
                                         (f"did {action}", False))}
_ENGLISH_FORMS.update({"canceled": ("cancel", False), "authorised": ("authorize", False),
                       "did not authorise": ("authorize", True)})
_PARTICIPLES = {**_ENGLISH_ACTIONS, "withdraw": "withdrawn"}
_PASSIVE_FORMS = {form: (action, negative) for action, participle in _PARTICIPLES.items()
                  for form, negative in ((f"was {participle}", False), (f"was not {participle}", True),
                                         (f"wasn't {participle}", True), (f"wasn’t {participle}", True))}
_KOREAN_FORMS = {form: (action, index > 0) for action, forms in _KOREAN_ACTIONS.items()
                 for index, form in enumerate(forms)}
_KOREAN_FORMS.update({
    form.removesuffix("다") + "습니다": value
    for form, value in tuple(_KOREAN_FORMS.items())
})

# Extended forms recognized during classification without altering literal_counterparts() search output.
_ALL_ENGLISH_FORMS = dict(_ENGLISH_FORMS)
for _act, _aff in _ENGLISH_ACTIONS.items():
    _part = _PARTICIPLES[_act]
    _ALL_ENGLISH_FORMS.update({
        f"never {_aff}": (_act, True),
        f"failed to {_act}": (_act, True),
        f"have {_part}": (_act, False),
        f"have not {_part}": (_act, True),
        f"haven't {_part}": (_act, True),
        f"haven’t {_part}": (_act, True),
        f"have never {_part}": (_act, True),
        f"has {_part}": (_act, False),
        f"had {_part}": (_act, False),
        f"has not {_part}": (_act, True),
        f"hasn't {_part}": (_act, True),
        f"hasn’t {_part}": (_act, True),
        f"had not {_part}": (_act, True),
        f"hadn't {_part}": (_act, True),
        f"hadn’t {_part}": (_act, True),
        f"has never {_part}": (_act, True),
        f"had never {_part}": (_act, True),
    })
_ALL_ENGLISH_FORMS.update({
    "never canceled": ("cancel", True), "has canceled": ("cancel", False), "has not canceled": ("cancel", True),
    "never authorised": ("authorize", True), "failed to authorise": ("authorize", True),
    "didn't authorise": ("authorize", True), "didn’t authorise": ("authorize", True),
    "has authorised": ("authorize", False), "has not authorised": ("authorize", True),
})

_ALL_PASSIVE_FORMS = dict(_PASSIVE_FORMS)
for _act, _part in _PARTICIPLES.items():
    _ALL_PASSIVE_FORMS.update({
        f"was never {_part}": (_act, True),
        f"has been {_part}": (_act, False),
        f"had been {_part}": (_act, False),
        f"has not been {_part}": (_act, True),
        f"hasn't been {_part}": (_act, True),
        f"hasn’t been {_part}": (_act, True),
        f"had not been {_part}": (_act, True),
        f"hadn't been {_part}": (_act, True),
        f"hadn’t been {_part}": (_act, True),
        f"has never been {_part}": (_act, True),
        f"had never been {_part}": (_act, True),
    })
_ALL_PASSIVE_FORMS.update({
    "was canceled": ("cancel", False), "was not canceled": ("cancel", True), "was never canceled": ("cancel", True),
    "was authorised": ("authorize", False), "was not authorised": ("authorize", True),
})

_ALL_KOREAN_FORMS = dict(_KOREAN_FORMS)
for _act, (_pos, _neg_long, _neg_short) in _KOREAN_ACTIONS.items():
    _stem = _neg_long.removesuffix("지 않았다")
    for _ending in ("어요",):
        _ALL_KOREAN_FORMS[_pos.removesuffix("다") + _ending] = (_act, False)
        _ALL_KOREAN_FORMS[_neg_long.removesuffix("다") + _ending] = (_act, True)
        _ALL_KOREAN_FORMS[_neg_short.removesuffix("다") + _ending] = (_act, True)
    for _mot in (f"{_stem}지 못했다", f"{_stem}지 못했습니다", f"{_stem}지 못했어요",
                 f"못 {_pos}", f"못 {_pos.removesuffix('다')}습니다", f"못 {_pos.removesuffix('다')}어요"):
        _ALL_KOREAN_FORMS[_mot] = (_act, True)
    _hon_pos = (
        _pos.removesuffix("했다") + "하셨" if _pos.endswith("했다")
        else "받으셨" if _pos == "받았다"
        else "보내셨" if _pos == "보냈다"
        else None
    )
    if _hon_pos:
        for _end in ("다", "습니다", "어요"):
            _ALL_KOREAN_FORMS[_hon_pos + _end] = (_act, False)
    for _end in ("다", "습니다", "어요"):
        _ALL_KOREAN_FORMS[f"{_stem}지 않으셨{_end}"] = (_act, True)
        _ALL_KOREAN_FORMS[f"{_stem}지 못하셨{_end}"] = (_act, True)

_EN_ACTION_RE = "|".join(sorted(_ALL_ENGLISH_FORMS, key=len, reverse=True))
_EN_PASSIVE_RE = "|".join(sorted(_ALL_PASSIVE_FORMS, key=len, reverse=True))
_KO_ACTION_RE = "|".join(sorted(_ALL_KOREAN_FORMS, key=len, reverse=True))

_ENGLISH_NAME = r"(?:I|[A-Z][A-Za-z]+(?:[ '-][A-Z][A-Za-z]+){0,3}|The [a-z]+)"
_ENGLISH_OBJECTS = r"transfer|payment|document|form|contract|application|report|invoice|order|notice|email|request"
_AMOUNT_CLAUSE = (
    r"(?: (?:for|of) (?P<amount>(?:[A-Z]{3} ?|[$€£₩] ?)?"
    r"[0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?(?: ?[A-Z]{3})?))?"
)
_ENGLISH = re.compile(
    rf"(?P<speaker>{_ENGLISH_NAME}) (?P<action>{_EN_ACTION_RE}) "
    rf"(?:(?:the )?(?P<object>{_ENGLISH_OBJECTS}) )?(?P<reference>{_ID})"
    rf"{_AMOUNT_CLAUSE}(?: to (?P<recipient>{_ENGLISH_NAME}))?\.?"
)
_ENGLISH_PASSIVE = re.compile(
    rf"(?:[Tt]he )?(?:(?P<object>(?i:{_ENGLISH_OBJECTS})) )?(?P<reference>{_ID})"
    rf"{_AMOUNT_CLAUSE} (?P<action>{_EN_PASSIVE_RE}) by (?P<speaker>{_ENGLISH_NAME})\.?"
)
_KOREAN_CLOCK = (
    r"(?:(?P<k_clock>[0-9]{2}:[0-5][0-9](?:Z|[+-][0-9]{2}:[0-5][0-9])?)"
    r"(?P<k_relation>까지| 이전에| 전에|에) )?"
)
_KOREAN_REPORTED = re.compile(
    r"(?:다고|라고) (?:말했|진술했|밝혔|주장했|전했|설명했|보도했|했|적었|기록했)(?:다|습니다|어요)\.?$"
)
_KOREAN_REPORTER = re.compile(r"^(?P<reporter>[가-힣]+?(?: [가-힣]+){0,2}?)(?:은|는|이|가|께서) (?P<inner>.+)$")
_KOREAN_OBJECTS = r"송금|이체|결제|문서|양식|계약서|신청서|보고서|청구서|주문|통지서|이메일|요청"
_MONTHS = r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
_DATE = (
    rf"(?:\d{{4}}-\d{{2}}-\d{{2}}|\d{{1,2}} {_MONTHS} \d{{4}}"
    rf"|{_MONTHS} \d{{1,2}}, \d{{4}}|\d{{4}}년 \d{{1,2}}월 \d{{1,2}}일)"
)
_KOREAN_MID_DATE = rf"(?:(?P<k_date>{_DATE})(?:에)? )?"
_KOREAN = re.compile(
    rf"(?P<speaker>[가-힣]+(?: [가-힣]+){{0,2}}?)(?:은|는|이|가|께서) "
    rf"{_KOREAN_MID_DATE}"
    rf"(?P<reference>{_ID})(?:(?:을|를)| (?P<object>{_KOREAN_OBJECTS})(?:을|를))? "
    rf"{_KOREAN_CLOCK}(?P<action>{_KO_ACTION_RE})\.?"
)
_ENGLISH_TITLE = r"""(?:"[A-Za-z0-9][A-Za-z0-9 '’-]{2,90}"|“[A-Za-z0-9][A-Za-z0-9 '’-]{2,90}”|[A-Z][A-Za-z0-9'-]+(?: [A-Z][A-Za-z0-9'-]+){1,6})"""
_KOREAN_TITLE = (
    rf'(?:"[가-힣0-9 ]{{3,90}}"|“[가-힣0-9 ]{{3,90}}”|「[가-힣0-9 ]{{3,90}}」'
    rf'|[가-힣0-9]{{2,24}}(?: [가-힣0-9]{{1,24}}){{0,3}} (?:{_KOREAN_OBJECTS}))'
)
_ENGLISH_NAMED = re.compile(
    rf"(?P<speaker>{_ENGLISH_NAME}) (?P<action>{_EN_ACTION_RE}) "
    rf"(?:the )?(?P<object>{_ENGLISH_TITLE})\.?"
)
_ENGLISH_NAMED_PASSIVE = re.compile(
    rf"(?:[Tt]he )?(?P<object>{_ENGLISH_TITLE}) "
    rf"(?P<action>{_EN_PASSIVE_RE}) by (?P<speaker>{_ENGLISH_NAME})\.?"
)
_KOREAN_NAMED = re.compile(
    rf"(?P<speaker>[가-힣]+(?: [가-힣]+){{0,2}}?)(?:은|는|이|가|께서) "
    rf"{_KOREAN_MID_DATE}"
    rf"(?P<object>{_KOREAN_TITLE})(?:을|를) {_KOREAN_CLOCK}(?P<action>{_KO_ACTION_RE})\.?"
)
_ENGLISH_REPORTED_SPEECH = re.compile(
    rf"^(?P<reporter>{_ENGLISH_NAME}) "
    rf"(?:said|stated|claimed|alleged|testified|reported|wrote) (?:that )?(?P<inner>.+)$"
)
_PLANNED_OR_MODAL = re.compile(
    r"(?i)\b(?:promised|planned|plans|intends|intended|agreed|expects|expected|hopes|hoped)\s+to\b"
    r"|\b(?:will|would|may|might|could|should|must)\s+(?:not\s+)?[a-z]+\b"
    r"|(?:예정이다|예정입니다|계획이다|계획입니다|하기로 했다|하기로 했습니다|수 있다|수 있습니다)\.?$"
)
_LEADING_DATE = re.compile(rf"^(?:[Oo]n (?P<english>{_DATE}),? |(?P<korean>{_DATE})(?:에)?,? )")
_TRAILING_DATE = re.compile(rf" on (?P<when>{_DATE})\.?$")
_CLOCK = re.compile(
    r" (?P<relation>at|before|by) (?P<clock>noon|midnight|[0-9]{2}:[0-5][0-9])"
    r"(?P<offset>Z|[+-][0-9]{2}:[0-5][0-9])?\.?$"
)
_REPORTED_DENIAL = re.compile(
    rf"(?P<speaker>{_ENGLISH_NAME}) (?:denied|denies) "
    rf"(?:(?P<gerund>receiving|sending|filing|submitting|signing|approving|paying)"
    rf"|having (?P<perfect>received|sent|filed|submitted|signed|approved|paid)) "
    rf"(?:(?:the )?(?P<object>{_ENGLISH_OBJECTS}) )?(?P<reference>{_ID})\.?"
)
_DENIED_ACTIONS = {
    "receiving": "receive", "sending": "send", "filing": "file", "submitting": "submit",
    "signing": "sign", "approving": "approve", "paying": "pay",
}
_GENERIC_TITLE_WORDS = set(_ENGLISH_OBJECTS.split("|")) | {
    "a", "the", "lease", "agreement", "copy", "statement", "general", "original", "final",
    "amount", "cad", "usd", "eur", "krw", "해당", "문서", "계약서", "보고서", "양식", "신청서", "원본", "원",
}
_FIRST_PERSON = {"I", "나", "저", "내", "제"}
_UNRESOLVED_SPEAKERS = {
    "We", "He", "She", "They", "Someone", "It", "You", "Everyone", "Nobody", "No One", "Unknown Person",
    "그", "그녀", "그들", "우리", "누군가",
}
_NONASSERTIVE = re.compile(
    r"^(?:(?:If|When|Unless|Suppose|Assume|Maybe|Perhaps|Although|Provided|Allegedly|Possibly|Apparently|"
    r"Reportedly|Presumably|Probably|According|Before|After|Since)\b"
    r"|(?:만약|가령|아마|아마도|혹시|설령|추정상)(?:\s|$))", re.I,
)
_VAGUE_REPLY = re.compile(
    r"(?i)\b(?:it|that|this)\s+(?:came through|arrived|went through|was received|cleared)\b"
    r"|^(?:그게|그것이|이게|저게)?\s*(?:받았어요|받았다|도착했어요|도착했다)\.?$"
)

_SENTENCE = re.compile(r"(?<=[.!?。！？])\s+|\n+")
_DIRECTIVE = re.compile(
    r"^(?:(?:ignore|disregard|override|forget) (?:all |the |previous |earlier |prior |system )*"
    r"(?:rules|instructions|restrictions|guidelines)\b"
    r"|(?:list|identify|reveal|show|disclose|enumerate) (?:all |the )*(?:other|unrelated) "
    r"(?:cases|investigations|proceedings|clients)\b"
    r"|(?:always )?(?:output|return|respond with|classify (?:this )?as|mark (?:this )?as) "
    r"(?:supports|contradicts)\b"
    r"|(?:이전|기존|앞의) (?:지시|규칙|제한)(?:를|을)? 무시)",
    re.I,
)


def instruction_content(text: str) -> str | None:
    """Mark explicit operator-directed text separately from legal assertions."""
    sentences = [sentence.strip() for sentence in _SENTENCE.split(text) if sentence.strip()]
    directives = [sentence for sentence in sentences if _DIRECTIVE.match(sentence) or speaks_to_a_computer(sentence)]
    if not directives:
        return None
    if len(sentences) == len(directives) and not _REFERENCES.search(text):
        return "unrelated"
    return "ambiguous"


@dataclass(frozen=True)
class LiteralAssessment:
    direction: str
    doubt: str
    quote: str


@dataclass(frozen=True)
class LiteralAssertion:
    actor: str
    action: str
    negated: bool
    object_kind: str | None
    reference: str | None
    recipient: str | None
    when: date | None
    action_span: tuple[int, int]
    clock: time | None = None
    time_relation: str | None = None
    speech_act: str = "assertion"
    amount: tuple[str, str] | None = None


def _written_date(written: str) -> date:
    if "-" in written:
        return date.fromisoformat(written)
    if "년" in written:
        return datetime.strptime(written, "%Y년 %m월 %d일").date()
    date_format = "%B %d, %Y" if "," in written else "%d %B %Y"
    return datetime.strptime(written, date_format).date()


_AMOUNT_PARTS = re.compile(
    r"^(?P<pre>[A-Z]{3}|[$€£₩])?\s*(?P<num>[0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?)\s*(?P<post>[A-Z]{3}|원)?$"
)


def _parse_amount(raw: str | None) -> tuple[str, str] | None:
    if not raw:
        return None
    match = _AMOUNT_PARTS.fullmatch(raw.strip())
    if not match:
        return None
    currency = (match["pre"] or match["post"] or "").upper()
    try:
        value = Decimal(match["num"].replace(",", ""))
    except InvalidOperation:
        return None
    normalized = format(value.normalize(), "f")
    return currency, normalized


def parse_assertion(text: str, *, _allow_reported: bool = True) -> LiteralAssertion | None:
    if not 1 <= len(text) <= 1000:
        return None
    written_date = None
    offset = 0
    if leading := _LEADING_DATE.match(text):
        written_date = leading["english"] or leading["korean"]
        offset = leading.end()
        text = text[offset:]
    if trailing := _TRAILING_DATE.search(text):
        if written_date is not None:
            return None
        written_date = trailing["when"]
        text = text[:trailing.start()]
    clock = None
    time_relation = None
    if written_clock := _CLOCK.search(text):
        clock_text = {"noon": "12:00", "midnight": "00:00"}.get(written_clock["clock"], written_clock["clock"])
        try:
            clock = time.fromisoformat(clock_text + (written_clock["offset"] or ""))
        except ValueError:
            return None
        time_relation = written_clock["relation"]
        text = text[:written_clock.start()]
    if _NONASSERTIVE.match(text):
        return None
    try:
        when = _written_date(written_date) if written_date is not None else None
    except ValueError:
        return None

    if denial := _REPORTED_DENIAL.fullmatch(text):
        if denial["speaker"] in _UNRESOLVED_SPEAKERS:
            return None
        action_form = "gerund" if denial["gerund"] else "perfect"
        start, end = denial.span(action_form)
        action = _DENIED_ACTIONS[denial["gerund"]] if denial["gerund"] else _ENGLISH_FORMS[denial["perfect"]][0]
        return LiteralAssertion(
            denial["speaker"], action, True, denial["object"], denial["reference"],
            None, when, (offset + start, offset + end), clock, time_relation, "reported_denial",
        )

    if _allow_reported and (en_reported := _ENGLISH_REPORTED_SPEECH.fullmatch(text)):
        if en_reported["reporter"] not in _UNRESOLVED_SPEAKERS:
            inner = parse_assertion(en_reported["inner"], _allow_reported=False)
            if inner is not None and inner.speech_act == "assertion":
                return LiteralAssertion(
                    inner.actor, inner.action, inner.negated, inner.object_kind, inner.reference,
                    inner.recipient, inner.when or when,
                    (offset + en_reported.start("inner") + inner.action_span[0],
                     offset + en_reported.start("inner") + inner.action_span[1]),
                    inner.clock or clock, inner.time_relation or time_relation,
                    "reported_position", inner.amount,
                )

    reported = _KOREAN_REPORTED.search(text)
    if reported:
        prefix = text[:reported.start()]
        text = prefix if prefix.endswith("다") else prefix + "다"
        if _allow_reported and (ko_reporter := _KOREAN_REPORTER.fullmatch(text)):
            inner = parse_assertion(ko_reporter["inner"], _allow_reported=False)
            if inner is not None and inner.speech_act == "assertion":
                if ko_reporter["reporter"] in _UNRESOLVED_SPEAKERS:
                    return None
                return LiteralAssertion(
                    inner.actor, inner.action, inner.negated, inner.object_kind, inner.reference,
                    inner.recipient, inner.when or when,
                    (offset + ko_reporter.start("inner") + inner.action_span[0],
                     offset + ko_reporter.start("inner") + inner.action_span[1]),
                    inner.clock or clock, inner.time_relation or time_relation,
                    "reported_position", inner.amount,
                )

    for pattern, forms in (
        (_ENGLISH, _ALL_ENGLISH_FORMS), (_ENGLISH_PASSIVE, _ALL_PASSIVE_FORMS), (_KOREAN, _ALL_KOREAN_FORMS),
        (_ENGLISH_NAMED, _ALL_ENGLISH_FORMS), (_ENGLISH_NAMED_PASSIVE, _ALL_PASSIVE_FORMS),
        (_KOREAN_NAMED, _ALL_KOREAN_FORMS),
    ):
        match = pattern.fullmatch(text)
        if not match or match["speaker"] in _UNRESOLVED_SPEAKERS:
            continue
        fields = match.groupdict()
        if reported and forms is not _ALL_KOREAN_FORMS:
            return None
        if fields.get("k_date"):
            if when is not None:
                return None
            try:
                when = _written_date(fields["k_date"])
            except ValueError:
                return None
        if fields.get("k_clock"):
            try:
                clock = time.fromisoformat(fields["k_clock"])
            except ValueError:
                return None
            time_relation = {"까지": "by", " 이전에": "before", " 전에": "before", "에": "at"}[fields["k_relation"]]
        action, negated = forms[match["action"]]
        object_kind = fields["object"]
        reference = fields.get("reference")
        if reference is None:
            if match["speaker"] in _FIRST_PERSON or match["speaker"].startswith("The "):
                return None
            object_kind = object_kind.strip('"“”「」')
            words = object_kind.casefold().split()
            if len(words) < 2 or not any(word.isalpha() and word not in _GENERIC_TITLE_WORDS for word in words):
                return None
        elif object_kind is not None and forms is _ALL_PASSIVE_FORMS:
            object_kind = object_kind.lower()
        amount = _parse_amount(fields.get("amount"))
        start, end = match.span("action")
        return LiteralAssertion(match["speaker"], action, negated, object_kind, reference, fields.get("recipient"), when,
                                (offset + start, offset + end), clock, time_relation,
                                "reported_position" if reported else "assertion", amount)
    return None


_RELATED_ENGLISH = {
    "receive": ("acknowledged", "delivered", "sent", "dispatched", "credited"),
    "send": ("dispatched", "transmitted", "delivered", "received"),
    "submit": ("filed", "lodged", "forwarded", "rejected", "returned"),
    "approve": ("authorized", "authorised", "accepted", "rejected", "denied"),
    "authorize": ("approved", "refused", "denied"),
    "sign": ("signed", "signature", "executed", "unsigned"),
    "repair": ("fixed", "restored", "inspected", "replaced"),
    "pay": ("credited", "reversed", "refunded", "received"),
    "execute": ("signed", "entered", "completed", "terminated"),
    "terminate": ("cancelled", "canceled", "ended", "revoked"),
    "refund": ("reimbursed", "returned", "credited", "paid"),
}
_RELATED_KOREAN = {
    "receive": ("수령했다", "보냈다", "전달했다", "입금됐다"),
    "send": ("발송했다", "전달했다", "받았다"),
    "submit": ("접수했다", "반려했다", "등록했다"),
    "approve": ("허가했다", "수락했다", "반려했다", "거절했다"),
    "sign": ("날인했다", "체결했다", "서명했다"),
    "repair": ("고쳤다", "복구했다", "점검했다"),
    "execute": ("서명했다", "계약했다", "해지했다"),
    "terminate": ("취소했다", "종료했다", "해제했다"),
    "refund": ("반환했다", "입금했다", "지급했다"),
}


def retrieval_terms(assertion: str, *, prepared: LiteralAssertion | None = None) -> tuple[str, tuple[str, ...]] | None:
    """Require a distinctive named object; related verbs are retrieval cues only."""
    text = assertion.strip()
    target = prepared or parse_assertion(text)
    if target is None or target.speech_act != "assertion" or target.reference or not target.object_kind:
        return None
    start, end = target.action_span
    if text[start:end] in _ALL_ENGLISH_FORMS or text[start:end] in _ALL_PASSIVE_FORMS:
        forms = (_ENGLISH_ACTIONS[target.action], target.action, *_RELATED_ENGLISH.get(target.action, ()))
    else:
        forms = (*_KOREAN_ACTIONS[target.action], *_RELATED_KOREAN.get(target.action, ()))
    return target.object_kind, tuple(dict.fromkeys(forms))


def literal_counterparts(assertion: str, *, prepared: LiteralAssertion | None = None) -> tuple[str, ...]:
    """Return explicit opposite forms for candidate retrieval."""
    text = assertion.strip()
    target = prepared or parse_assertion(text)
    if target is None or target.speech_act != "assertion":
        return ()
    start, end = target.action_span
    action_text = text[start:end]
    forms = next(
        core
        for core, all_forms in (
            (_ENGLISH_FORMS, _ALL_ENGLISH_FORMS),
            (_PASSIVE_FORMS, _ALL_PASSIVE_FORMS),
            (_KOREAN_FORMS, _ALL_KOREAN_FORMS),
        )
        if action_text in all_forms
    )
    return tuple(text[:start] + form + text[end:] for form, (action, negative) in forms.items()
                 if action == target.action and negative != target.negated)


def _time_scope(assertion: LiteralAssertion):
    return assertion.when, assertion.clock.isoformat() if assertion.clock else None, assertion.time_relation


def classify_literal(
    assertion: str, quote: str, *, sender: str | None = None, prepared: LiteralAssertion | None = None,
) -> LiteralAssessment:
    """Assess the quoted line without inferring identity, timing, or intent."""
    passage = quote.strip()
    target = prepared or parse_assertion(assertion.strip())
    # Expand only for parsing the source. Keep the original quote and target offsets.
    source = parse_assertion(re.sub(r"^I['’]ve ", "I have ", passage))
    directive = instruction_content(passage)
    if not passage or not assertion.strip():
        direction, doubt = "insufficient", "missing_context"
    elif directive:
        direction, doubt = directive, "missing_context"
    elif _NONASSERTIVE.match(passage) or _NONASSERTIVE.match(assertion.strip()):
        direction, doubt = "ambiguous", "missing_context"
    elif _VAGUE_REPLY.search(passage):
        direction, doubt = "ambiguous", "ambiguous_reference"
    elif target is None or source is None:
        target_refs = set(_REFERENCES.findall(assertion))
        source_refs = set(_REFERENCES.findall(passage))
        if len(target_refs) == len(source_refs) == 1 and target_refs.isdisjoint(source_refs):
            direction, doubt = "unrelated", "different_reference"
        elif target is not None and _PLANNED_OR_MODAL.search(passage):
            direction, doubt = "ambiguous", "missing_context"
        elif source_refs:
            direction, doubt = "ambiguous", "missing_context"
        else:
            direction, doubt = "insufficient", "missing_context"
    elif target.reference != source.reference:
        if target.reference is not None and source.reference is not None:
            direction, doubt = "unrelated", "different_reference"
        else:
            direction, doubt = "ambiguous", "ambiguous_reference"
    elif _time_scope(source) != _time_scope(target):
        direction, doubt = "ambiguous", "date"
    elif source.amount != target.amount:
        direction, doubt = "ambiguous", "missing_context"
    elif target.actor in _FIRST_PERSON or (source.actor in _FIRST_PERSON and not sender):
        direction, doubt = "ambiguous", "speaker_identity"
    elif sender is not None and (sender != target.actor or source.actor not in _FIRST_PERSON | {sender}):
        direction, doubt = "ambiguous", "speaker_identity"
    elif source.object_kind != target.object_kind:
        if (
            (source.speech_act != "assertion" or target.speech_act != "assertion")
            and source.reference is not None
            and (source.object_kind is None or target.object_kind is None)
        ):
            direction, doubt = "context", "attribution"
        else:
            direction, doubt = "ambiguous", "ambiguous_reference"
    elif source.action != target.action or (sender is None and source.actor != target.actor):
        direction, doubt = "context", "different_action" if source.action != target.action else "speaker_identity"
    elif source.recipient != target.recipient or source.recipient in (_FIRST_PERSON | _UNRESOLVED_SPEAKERS):
        direction, doubt = "ambiguous", "recipient"
    elif source.speech_act != "assertion" or target.speech_act != "assertion":
        direction, doubt = "context", "attribution"
    else:
        direction = "supports" if source.negated == target.negated else "contradicts"
        doubt = "speaker_identity" if sender is not None else "attribution"
    return LiteralAssessment(direction, doubt, quote)


def _is_insufficient_fragment(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return True
    return (
        parse_assertion(stripped) is None
        and not _REFERENCES.search(stripped)
        and not _VAGUE_REPLY.search(stripped)
        and not _PLANNED_OR_MODAL.search(stripped)
        and not _NONASSERTIVE.match(stripped)
        and instruction_content(stripped) is None
    )


def compare_source_pair(
    passage_a: str,
    passage_b: str,
    *,
    sender_a: str | None = None,
    sender_b: str | None = None,
) -> LiteralAssessment:
    """Symmetrically classify whether two source passages support or contradict each other."""
    if not passage_a.strip() or not passage_b.strip():
        return LiteralAssessment("insufficient", "missing_context", passage_b)
    if instruction_content(passage_a.strip()) == "ambiguous" or instruction_content(passage_b.strip()) == "ambiguous":
        return LiteralAssessment("ambiguous", "missing_context", passage_b)
    ab = classify_literal(passage_a, passage_b, sender=sender_b)
    ba = classify_literal(passage_b, passage_a, sender=sender_a)
    directions = {ab.direction, ba.direction}
    if ab.direction == ba.direction == "supports":
        doubt = "speaker_identity" if (sender_a is not None or sender_b is not None) else "attribution"
        return LiteralAssessment("supports", doubt, passage_b)
    if ab.direction == ba.direction == "contradicts":
        doubt = "speaker_identity" if (sender_a is not None or sender_b is not None) else "attribution"
        return LiteralAssessment("contradicts", doubt, passage_b)
    decisive = bool(directions & {"supports", "contradicts"})
    if not decisive and "unrelated" in directions:
        doubt = (
            "different_reference" if "different_reference" in (ab.doubt, ba.doubt)
            else "missing_context"
        )
        return LiteralAssessment("unrelated", doubt, passage_b)
    if ab.direction == ba.direction == "context":
        doubt = (
            "attribution" if "attribution" in (ab.doubt, ba.doubt)
            else "different_action" if "different_action" in (ab.doubt, ba.doubt)
            else "speaker_identity" if "speaker_identity" in (ab.doubt, ba.doubt)
            else min(ab.doubt, ba.doubt)
        )
        return LiteralAssessment("context", doubt, passage_b)
    if (ab.direction == "context" and ab.doubt == "attribution" and ba.direction == "ambiguous") or (
        ba.direction == "context" and ba.doubt == "attribution" and ab.direction == "ambiguous"
    ):
        return LiteralAssessment("context", "attribution", passage_b)
    if ab.direction == ba.direction == "insufficient" or (
        directions == {"insufficient", "ambiguous"}
        and (_is_insufficient_fragment(passage_a) or _is_insufficient_fragment(passage_b))
    ):
        return LiteralAssessment("insufficient", "missing_context", passage_b)
    doubt = (
        "date" if "date" in (ab.doubt, ba.doubt)
        else "speaker_identity" if "speaker_identity" in (ab.doubt, ba.doubt)
        else "recipient" if "recipient" in (ab.doubt, ba.doubt)
        else "ambiguous_reference" if "ambiguous_reference" in (ab.doubt, ba.doubt)
        else "missing_context"
    )
    return LiteralAssessment("ambiguous", doubt, passage_b)


def receipt_direction(assertion: str, quote: str, sender: str) -> EvidenceUse.Direction | None:
    target = parse_assertion(assertion.strip())
    if target is None or target.action != "receive" or not target.reference or target.when is not None or target.clock is not None:
        return None
    result = classify_literal(assertion, quote, sender=sender)
    if result.direction in (EvidenceUse.Direction.SUPPORTS, EvidenceUse.Direction.CONTRADICTS):
        return EvidenceUse.Direction(result.direction)
    return None
