"""What a written day is when it is not the day of an ordinary event. Rules only, English and Korean.

- ``ongoing``: a problem or situation began then and still went on when the source was written. Only the start is known,
  so no end is ever given.
- ``notyet``: on that day of checking, something had still not happened.
- ``document``: a letter or contract is named by its own date. Nothing else is said to have happened that day.

As with ``timeline_missed``, the suggestion starts with words that say this and quotes the source behind them. It works in
the languages named in ``CASEORG_CHRONOLOGY_STATES_LANGUAGES``.
"""

import re
from datetime import date

from caseorg_core.ai.services.mention_candidates import find_dates

from . import timeline_missed as missed, timeline_occurrence as occurrence, timeline_states_ko as korean
from .timeline_more_dates import on

ONGOING, NOTYET, DOCUMENT = "ongoing", "notyet", "document"
_EN = {ONGOING: "Ongoing since this date", NOTYET: "Had not happened by this date", DOCUMENT: "Date on a document"}
_KO = {ONGOING: "이 날짜부터 계속됨", NOTYET: "이 날짜까지 이루어지지 않음", DOCUMENT: "문서에 적힌 날짜"}
_KINDS = {words: kind for names in (_EN, _KO) for kind, words in names.items()}
LABEL = re.compile(rf"^(?P<words>{'|'.join(map(re.escape, _KINDS))})\. [“]")

# ------------------------------------------------------------------ English

_SINCE = re.compile(
    r"\b(?:ever\s+)?since\s+(?:(?:about|around|approximately|roughly|at\s+least|on\s+or\s+about)\s+)?(?:the\s+)?$"
    r"|\b(?:ever\s+)?since\s+(?:the|my|our|his|her|their|your|a|an|i|we|he|she|they|it)\s+[^,.;]{1,60}?\s+(?:on|of|in)\s+(?:the\s+)?$", re.I)
_ABOUT = re.compile(r"\b(?:about|around|approximately|roughly|on\s+or\s+about)\s+(?:the\s+)?$", re.I)
_NOW = re.compile(
    r"\b(?:has|have|hasn|haven|is|are|isn|aren|am|remains?|continues?|persists?|does|do|doesn|don|can['’]?t|cannot|can\s+not|keeps?)\b"
    r"|['’](?:s|ve|re|m)\b|\b(?:hasnt|havent|isnt|arent|cant|doesnt|dont|ive|weve|hes|shes|theyve|im|its)\b", re.I)
# A record or a chat without a verb: "No hot water since Monday", "Pump out of service since 18 June".
_TROUBLE = re.compile(
    r"\b(?:no|not|without|nothing|nobody|out\s+of\s+(?:service|order|use|action|stock)|off\s+(?:work|sick|school)|offline|down|broken|"
    r"blocked|closed|shut|stuck|leak\w*|noise|mou?ld|damp|pain|headaches?|vacant|empty|unpaid|overdue|outstanding|in\s+arrears|missing|"
    r"unresolved|unable|absent|suspended|ongoing|continuing|persistent|constant|intermittent|recurring|still|power\s+out|unwell|ill|sick|cough|cold|fever|rash|dizzy|(?:driving|killing)\s+me)\b", re.I)
_BEFORE_THEN = re.compile(r"\bhad\s+(?:not\s+|already\s+|n['’]t\s+)?(?:been|had|\w+ed|\w+en)\b|\bhadn['’]?t\b|\b(?:was|were)\s+\w+ing\b", re.I)
# Standing facts about a business, a membership or a rule are not a situation in the matter.
_STANDING_EN = re.compile(
    r"\b(?:open(?:\s+(?:for|on|at|to|daily|every|here|seven)\b|\s*$)|in\s+(?:business|force|effect|operation|print)|operat(?:ed|ing)|trad(?:ed|ing)|valid|"
    r"(?:a|an)\s+(?:\w+\s+){0,2}?(?:member|customer|client|subscriber|citizen|charity|partner|supplier|sponsor|landmark)|members?\s+of|(?:is|are|been|was)\s+"
    r"(?:\w+ly\s+)?(?:insured|covered|certified|accredited|incorporated|registered|licen[cs]ed|listed|published|based|required|mandatory|illegal|available|"
    r"served|serving|selling|providing|making)|appl(?:y|ied|ies)|belonged\s+to|been\s+(?:home\s+to|part\s+of|in\s+(?:the|our|my)\s+family)|(?:held|had)\s+(?:a|an|my|his|her|the)\s+(?:\w+\s+){0,3}?(?:licen[cs]e|certificate|permit|passport|qualification|degree)|family[- ]run|famil(?:y|ies)\s+(?:has|have)\s+(?:run|owned))\b", re.I)
_COUNTED = re.compile(
    r"\b(?:has|have|['’]ve)\s+(?:\w+\s+){1,4}?(?:once|twice|two|three|four|five|six|seven|eight|nine|ten|several|many|\d+)\b(?!\s*%)", re.I)
_OVER_EN = re.compile(
    r"\b(?:until|till|has\s+since\s+(?:been\s+)?(?:fixed|repaired|restored|resolved|paid|returned|reopened|stopped|left)|no\s+longer\s+(?:a\s+problem|happens?)|"
    r"(?:was|were|got)\s+(?:finally\s+|then\s+|only\s+)?(?:fixed|repaired|restored|resolved|settled|reopened|reconnected))\b", re.I)
_BEGAN = re.compile(r"\b(?:began|begun|started|commenced|set\s+in|came\s+on|appeared|first\s+(?:observed|noticed|noted|reported|seen|recorded|appeared)|onset|failed|broke\s+down|died|collapsed|stopped|stopped\s+working|went\s+(?:out|down|off)|gave\s+out|broke\s+out|cut\s+out)\b", re.I)
_GOES_ON = re.compile(
    r"\b(?:has|have)(?:\s+not|\s*n['’]?t|\s+never)\s+(?:\w+\s+)?(?:stopped|ceased|let\s+up|eased|ended|gone\s+away|worked|come\s+back|been\s+(?:on|back|resolved))\b"
    r"|\b(?:hasnt|havent)\s+stopped\b|\bever\s+since\b|\bsince\s+then\b|\b(?:continues?|persists?|remains?)\b|\b(?:has|have)\s+(?:continued|persisted|gone\s+on|kept\s+up|carried\s+on)\b"
    r"|\b(?:is|are|it['’]s|its|has\s+been|have\s+been)\s+(?:\w+\s+)?(?:ongoing|continuing|still)\b|\bstill\s+(?:going|happening|ongoing|out|down|off|there|leaking|not)\b"
    r"|\bto\s+this\s+day\b|\bnon-?stop\b|\bcontinuing\b|\bongoing\b", re.I)

_CHECKED = re.compile(r"\b(?:as\s+(?:of|at|on)|(?:up\s+)?(?:to|until|till)|by|at)\s+(?:(?:the\s+)?(?:end|close|morning|evening|afternoon)\s+(?:of\s+(?:business|play|the\s+day|trading)\s+)?(?:of|on)?\s*"
                      r"|cut-?off(?:\s+time)?\s+on\s+|(?:noon|midnight|midday|lunchtime|\d{1,2}(?:[:.]\d{2})?\s*(?:a\.?m\.?|p\.?m\.?)?)\s+on\s+)?(?:the\s+)?$", re.I)
_WEEKDAY = re.compile(r"\b(?:Mon|Tues?|Wed(?:nes)?|Thu(?:rs)?|Fri|Sat(?:ur)?|Sun)(?:day)?,?\s+$", re.I)
_TO_DATE = re.compile(r"^\s*(?:to\s+(?:date|the\s+present|present|now|today)|until\s+(?:now|today)|onwards?\s+and\s+(?:still|continuing))\b", re.I)
_LOOKED = re.compile(r"\b(?:looked|checked|went\s+(?:back|by|past|to|round)|called|visited|rang|phoned|asked|inspected|returned|drove\s+(?:by|past)|walked|stopped\s+by|logged\s+in)\b", re.I)
_CHECK_HEAD = re.compile(r"\b(?:positions?|status|state|progress|balance|snapshot|check(?:ed|s)?|re-?check(?:ed)?|review(?:ed)?|inspect(?:ion|ed)|looked|visit(?:ed)?|audit)\b[^.;]{0,25}$", re.I)
_NOT_UNTIL = re.compile(r"\b(?:until|till)\s+(?:the\s+)?$", re.I)
_YET = re.compile(r"\bstill\b|\beven\b|\b(?:not|n['’]?t|nt)\s+(?:\w+\s+)?yet\b|\byet\s+to\b|\byet\s+been\b", re.I)
_LACKING = re.compile(
    r"\b(?:never|not|no(?!\s+longer\b)|nobody|none|neither|nothing|yet\s+to|unpaid|unfinished|incomplete|outstanding|unresolved|unanswered|unsigned|"
    r"unrepaired|undelivered|without|missing|pending|awaited|awaiting|waiting)\b|n['’]t\b|\b(?:hadnt|didnt|hasnt|havent|wasnt|werent)\b", re.I)
_AHEAD_EN = re.compile(r"\b(?:please|will|shall|must|should|would|may|if|unless|need(?:s|ed)?\s+to|ha(?:s|ve|d)\s+to|due|no\s+later|not\s+later|expected|supposed|agreed|promised)\b|['’]ll\b", re.I)
_NO_LONGER = re.compile(r"\b(?:no\s+longer|not\s+(?:any\s*more|valid|accept\w*|permitted|allowed))\b", re.I)

_NOUN = (
    r"(?:lease|(?:tenancy|sub)?-?agreement|contract|sub-?lease|letter|e-?mail|text(?:\s+message)?|message|memo(?:randum)?|invoice|report|order|judg(?:e)?ment|ruling|award|decision|"
    r"statement|affidavit|declaration|notice|quote|quotation|estimate|receipt|will|deed|offer|bill|certificate|permit|licen[cs]e|minutes|prescription|"
    r"assessment|appraisal|application|resolution|survey|drawings?|plans?|proposal|purchase\s+order|work\s+order|amendment|addendum|settlement|release|"
    r"mortgage|promissory\s+note|loan|power\s+of\s+attorney|complaint|petition|claim|response|reply|note|cheque|check|record|transcript|policy|specification|"
    r"referral|x-?ray|scan|photo(?:graph)?s?|undertaking|warrant|summons|subpoena|title|form|document|correspondence|ticket|terms|schedule|budget|consent|waiver|guaranty|guarantee|bond|exhibit|spreadsheet|"
    r"log|diary|entry|print-?out|advice|charge|listing|advert(?:isement)?|circular|bulletin|memorandum|acknowledg(?:e)?ment|codicil|affidavit|questionnaire|brochure|leaflet|flyer|catalogue|newsletter|article|demand|certificate)s?"
)
_NAMED_BY = re.compile(
    rf"\b{_NOUN}\b(?P<between>(?:\s+(?!and\b|or\b|was\b|were\b|is\b|will\b|to\s+be\b)[\w'’#./&-]+){{0,8}}?),?\s*[(\[]?(?:which\s+is\s+)?(?:originally\s+)?dated\s+(?:for\s+reference\s+)?(?:as\s+of\s+)?(?:the\s+)?$"
    rf"|\b{_NOUN}(?:\s+(?:no\.?|number|#)\s*[\w-]+|\s+#?\d[\w-]*)?(?:\s+(?:from|to)\s+(?:(?:the|your|my|our|his|her)\s+)?[\w.]+(?:\s+[A-Z]\w+)?|\s+of\s+(?:the\s+)?(?:Mr|Ms|Mrs|Dr|Justice|Judge|Master)\.?\s+\w+)?\s+of\s+(?:the\s+)?$"
    rf"|\b{_NOUN}(?:\s+(?:no\.?|number|#)?\s*[\w-]*\d[\w-]*)?\s*[(\[]$", re.I)
_DATED = re.compile(r"\b[a-z]{3,}\s+(?:(?:is|was|are|were)\s+)?dated\s+(?:the\s+)?$", re.I)
_DATE_NOUN = re.compile(rf"^\s+(?!and\b|or\b|the\b|a\b|to\b)(?:[a-z-]+\s+){{0,3}}?{_NOUN}\b(?!\s+(?:arrived|came|was\s+(?:sent|delivered)))", re.I)
_DET = re.compile(r"\b(?:the|your|our|my|his|her|their|its|a|an|this|that|both|[A-Z]\w+['’]s)\s+(?:\w+\s+)?$")
_WILL_BE = re.compile(r"\b(?:will|shall|to|should|must|would|can)\s+be\s+dated\b|\bdate\s+of\b", re.I)
_BY_IT = re.compile(
    r"\b(?:by|in|via|through|with)\s+(?:(?:our|my|a|an|the|your|his|her|their|its|\w+['’]s)\s+)?(?:\w+\s+){0,3}?(?:letter|e-?mail|notice|text|message|memo|correspondence|reply|response)s?\b"
    r"[^,.;]{0,40}$", re.I)
_AS_STATED = re.compile(r"\b(?:as|terms|conditions|amounts?|sums?)\s+(?:(?:was|were|is|are)\s+)?(?:\w+ly\s+)?(?:set\s+out|stated|noted|described|requested|explained|outlined|mentioned|shown|agreed|"
                        r"required|provided|indicated|listed|detailed)\s+(?:in|by)\b", re.I)
_SENT = re.compile(
    r"\b(?:sent|wrote|issued|served|mailed|e-?mailed|couriered|faxed|gave|handed|posted|signed|executed|made|entered)\s+(?:(?:you|him|her|them|us|me|out|into|the\s+\w+)\s+)?"
    r"(?:(?:a|an|the|our|my|his|her|their|your|this)\s+)?(?:[\w-]+\s+){0,3}?$", re.I)


def _sentence(passage, start, end):
    """The bounds of the sentence that holds the date."""
    low = max((m.end() for m in re.finditer(r"[.!?;]\s+(?=[A-Z\"“(])", passage[:start])
               if not re.search(r"\b(?:Mr|Ms|Mrs|Dr|St|No|Inc|Ltd|v)\.\s+$", passage[:m.end()])), default=0)
    stop = re.search(r"[.!?;](?=\s+[A-Z\"“(]|\s*$)", passage[end:])
    return low, end + stop.start() if stop else len(passage)


def _ongoing_en(passage, start, end):
    low, high = _sentence(passage, start, end)
    before, after = _WEEKDAY.sub("", passage[low:start]), passage[end:high]
    if _TO_DATE.match(after) and re.search(r"\bfrom\s+(?:the\s+)?$", before, re.I) and not _STANDING_EN.search(before):
        return ONGOING
    if _OVER_EN.search(before + " " + after) or occurrence.CONDITION_EN.search(before + after):
        return None
    if since := _SINCE.search(before):
        rest = before[:since.start()] + " , " + after
        if _STANDING_EN.search(rest) or _COUNTED.search(rest) or re.search(r"\b(?:first|only)\s+time\b", rest, re.I):
            return None
        perfect = re.search(r"\b(?:has|have)\b|['’]ve\b|\b(?:hasnt|havent|ive|weve)\b", rest, re.I)
        if _BEFORE_THEN.search(rest) and not perfect and not re.search(r"\bstill\b", rest, re.I):
            return None
        # A clipped note has no verb: "Crew short two welders since 21 September".
        clipped = not occurrence.PAST_EN.search(rest) and len(rest.split()) >= 3
        return ONGOING if perfect or clipped or _NOW.search(rest) or _TROUBLE.search(rest) else None
    begin = _BEGAN.search(before) or (_BEGAN.match(after.lstrip()) if not before.strip(" ,") or re.search(r"\bon\s*$", before, re.I) else None)
    begin = begin or (re.fullmatch(r"\W*(?:on|in|around|about|from)?\s*", before, re.I) and _BEGAN.search(after))
    return ONGOING if begin and _GOES_ON.search(passage[end:]) else None


def _notyet_en(passage, start, end):
    low, high = _sentence(passage, start, end)
    before, after = _WEEKDAY.sub("", passage[low:start]), passage[end:high]
    rest = before + " , " + after
    checked = _CHECKED.search(before)
    if checked and re.fullmatch(r"at\s+(?:the\s+)?", checked[0], re.I):
        checked = None
    if _AHEAD_EN.search(rest) or _NO_LONGER.search(rest) or not _LACKING.search(rest):
        return None
    if checked:
        if re.search(r"\b(?:is|are|do|does)(?:\s+not|n['’]?t)\b", rest, re.I) and not re.search(
                r"\b(?:had|has|have|was|were|did|yet|still)\b|\b(?:had|has|have|was|were|did)n", rest, re.I):
            return None  # "is not liable for the losses claimed as of May 1"
        # "The parts did not arrive until May 5" says that they came that day.
        if _NOT_UNTIL.search(before) and _LACKING.search(before[:checked.start()]):
            return None
        return NOTYET
    if _CHECK_HEAD.search(before) and re.match(r"\s*(?:\([^)]*\)\s*)?(?:[:–—-]|and\b|,)", after) and not re.match(r".*\b(?:planned|booked)\b", before, re.I):
        return NOTYET
    # "I looked again on 28 August and the permit had still not been issued."
    looked = _LOOKED.search(rest)
    if looked and re.search(r"\b(?:and|but)\b[^.;]*\b(?:had|was|were|did)(?:\s+(?:still\s+)?not|n['’]?t|\s+still|\s+yet\s+to)\b", passage[low:high], re.I) and _YET.search(rest):
        return NOTYET
    still = _YET.search(rest)
    if not still or not re.search(r"\b(?:on|when\s+\w+[^,.;]{0,40}|at|dated?)\s+(?:the\s+)?$|^\W*$", before, re.I):
        return None
    # "I wrote to you on May 11 and have still had no reply": the day of the letter.
    if re.search(r"\b(?:has|have|is|are)\b|['’]ve\b|\b(?:hasnt|havent|isnt|arent)\b", rest, re.I) and not re.search(r"\b(?:had|was|were|did)\b", rest, re.I):
        return NOTYET if not occurrence.PAST_EN.search(before) and re.match(r"\s*[,:]", after) else None
    head = before if before.strip() else ""
    first = re.split(r"\b(?:and|but|yet(?!\s+to\b))\b", after)[0]
    if occurrence.PAST_EN.search(re.sub(r"\bwhen\b.*", "", head, flags=re.I)) and not _YET.search(head):
        return None
    return NOTYET if _YET.search(head) or _LACKING.search(first) else None


def _document_en(passage, start, end, alone):
    before, after = passage[:start], passage[end:]
    named = _NAMED_BY.search(before) or _DATED.search(before)
    if not named and not (_DATE_NOUN.match(after) and _DET.search(before)):
        return None
    if _WILL_BE.search(before[-60:]):
        return None
    if alone and not _AS_STATED.search(before):
        # "By letter of April 30 we cancelled the contract" reports what the letter did.
        lead = before[:named.start()] if named else before
        said = passage[:start].rpartition("dated")[0] + " " + after
        if (_BY_IT.search(before) or _SENT.search(lead)) and occurrence.PAST_EN.search(said) and occurrence.judge(passage, start, end) == occurrence.EVENT:
            return None
    return DOCUMENT


def _english(passage, start, end, alone):
    asked = occurrence.asks(passage, start, end) and not re.match(r"\W*(?:please\s+)?(?:could|can|would|will)\s+you\b", passage, re.I)
    if kind := None if asked else _document_en(passage, start, end, alone):
        return kind
    if occurrence.doubtful(passage, start, end):
        return None
    return _ongoing_en(passage, start, end) or _notyet_en(passage, start, end)


# ------------------------------------------------------------------ both


def marks(passage, rows, written_on=None):
    """For each (start, end, date), what the day is when it is not the day of an ordinary event, or None."""
    none = [None] * len(rows)
    if not on(passage):
        return none
    read = korean.read if occurrence.korean(passage) else _english
    found = []
    for start, end, value in rows:
        kind = None
        if value.get("date_start") and not (written_on and value["date_start"] > written_on):
            kind = read(passage, start, end, len(rows) == 1)
        if kind == DOCUMENT and (value["precision"] == "year" or value.get("date_end")):
            kind = None
        if kind == NOTYET and (value["precision"] != "day" or value.get("date_end") or (
                not korean.CHECKING.match(passage[end:]) and missed.missed(passage, start, end))):
            kind = None
        if kind == ONGOING and value.get("range_meaning") == "lasted" and value.get("date_end"):
            kind = None
        found.append(kind)
    return found


def day(kind, passage, row):
    """The date fields of a marked day. The start of a situation keeps "about" and never gets an end."""
    start, _, value = row
    value = {key: item for key, item in value.items() if key != "_leans"}
    if kind == ONGOING and (_ABOUT.search(passage[:start]) or korean.about(passage[row[1]:])):
        value["date_qualifier"] = "about"
    return value


def describe(kind, passage):
    return f"{(_KO if occurrence.korean(passage) else _EN)[kind]}. “{passage}”"


def split(description):
    """(the words that say what the day is, the source's sentence), or None for any other description."""
    if not (found := LABEL.match(description or "")):
        return None
    return description[:found.end()], description[found.end():].removesuffix("”")


def kind_of(description):
    found = LABEL.match(description or "")
    return _KINDS[found["words"]] if found else None


# ------------------------------------------------------------------ dates with two readings


def two_readings(written):
    """The two days "03/04/2026" can be, as ISO dates, when the source does not settle it. Otherwise None."""
    if written.get("precision") != "unknown":
        return None
    dates = [found for found in find_dates(written.get("date_text") or "") if found.precision == "day"]
    if len(dates) != 1:
        return None
    days = [day for day in dates[0].readings if day >= "2000"] or list(dates[0].readings)
    return tuple(days) if len(days) == 2 else None


def _plain(day):
    day = date.fromisoformat(day)
    return f"{day:%B} {day.day}, {day.year}"


def choices(written):
    """Each day a two-reading date can be, with the date to save if the user picks it. Empty for any other date."""
    return [{"label": _plain(day), "date": {**written, "precision": "day", "date_start": day, "date_end": None}}
            for day in two_readings(written) or ()]


def question(written):
    """What the user must decide before the event can have a day."""
    first, second = map(_plain, two_readings(written))
    return f"The date “{written['date_text']}” can mean {first} or {second}. Which one is right? Choose it when you accept."
