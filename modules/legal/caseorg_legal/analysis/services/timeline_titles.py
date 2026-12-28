"""A short title for a dated passage, in the source's own words: "Sale completed", "Rang the insurer".

The title is worked out when it is shown and is never stored as evidence. The full sentence stays with the suggestion.
"""

import re

from . import timeline_missed, timeline_relative, timeline_states
from .timeline_dates import dates_in
from .timeline_occurrence import date_clause

LIMIT = 70
MISSED_LIMIT = 44  # with the words in front it still fits where titles are cut at 80
_LABEL = re.compile(r"^Source [a-z ]+: ")
_LOOSE_ENDS = re.compile(
    r"^(?:(?:and|but|so|then|also|finally|on|in|at|by|of|around|about|since|during|from|until|before|after|for|to|as|the morning of|the evening of)\b[\s,]*)+"
    r"|[\s,]*\b(?:on|in|at|by|of|around|about|since|during|from|until|before|after|for|on or about|on the (?:morning|afternoon|evening|night)(?: of)?|and|but|so|the|as)\s*$",
    re.I,
)
_CLOCK = re.compile(r"\b(?:at\s+)?(?:about\s+|around\s+)?\d{1,2}(?::\d{2})?\s*(?:a\.?m\.?|p\.?m\.?)(?=\W|$)"
    r"|(?:새벽|오전|오후|밤|저녁|아침)?\s*\d{1,2}시(?:\s*\d{1,2}분)?(?:쯤|경)?에?", re.I)
_WHEN_LEFT = re.compile(r"\b(?:on\s+)?(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day,?(?=\s|$)|(?:월|화|수|목|금|토|일)요일(?:에)?", re.I)
_I_OR_WE = re.compile(r"^(?:I|we)\s+(?:have\s+|['’]ve\s+)?(?=[a-z])(?!(?:was|were|am|are|had|did)\b)", re.I)
_ARTICLE = re.compile(r"^(?:the|a|an)\s+", re.I)
_JOINT = re.compile(r"\s+(?:on|in|at|by|of|around|about|since|during|from|until|before|after|on or about)\s*$", re.I)
_BY_LETTER = re.compile(r"^\s*(?:by|in)\s+(?:(?:our|my|a|the|your|his|her|their)\s+)?(?:letter|e-?mail|notice)(?:\s+dated)?\s*$", re.I)
_CALL = re.compile(r"^(?:just\s+)?(?:got off the phone|spoke on the phone|was on the phone)\s+with\s+(?P<who>.+)$", re.I)
_KO_PARTICLE = re.compile(r"^(?:일자로|일자|에는|에|경에|경|쯤에|쯤|자|중|무렵에|무렵|부로|부터|까지|[,\s])+(?=\s|$)")
_KO_SPEAKER = re.compile(r"^(?:저는|제가|저희는|저희가|나는|내가|당사는|당사가|우리는|우리가)\s+")
_KO_PAST_END = re.compile(r"([가-힣])(?:습니다|어요|어|다|고요|거든요|네요|는|으|던|고)?$")


def _tidy(text):
    text = re.sub(r"\s+", " ", text).strip(" ,.;:!?-–—\"“”")
    previous = None
    while text != previous:
        previous, text = text, _LOOSE_ENDS.sub("", text).strip(" ,.;:!?-–—")
    return text


def _short(text):
    if len(text) <= LIMIT:
        return text
    return text[:LIMIT].rsplit(" ", 1)[0].rstrip(" ,.;:") + "…"


def _english(text):
    text = _tidy(_CLOCK.sub(" ", _WHEN_LEFT.sub(" ", text)))
    if call := _CALL.match(text):
        return f"Call with {call['who']}"
    text = re.sub(r"^(?:was|is)\s+|\s+(?:was|were)$", "", text, flags=re.I)
    # "Was" and "were" stay inside the title: "Lena was admitted" must not become "Lena admitted".
    return _ARTICLE.sub("", _I_OR_WE.sub("", text))


def _korean(text):
    text = _tidy(_CLOCK.sub(" ", _WHEN_LEFT.sub(" ", text)))
    text = _KO_SPEAKER.sub("", _KO_PARTICLE.sub("", text).strip())
    end = _KO_PAST_END.search(text)
    # A noun ending that is right after any past verb: 알렸습니다 -> 알렸음.
    if end and (ord(end[1]) - 0xAC00) % 28 == 20 and end[1] not in "있겠":
        text = text[:end.start(1)] + end[1] + "음"
    return text


def _place(passage, wording):
    """Where the suggestion's own date wording is in the passage."""
    wording = re.sub(r"\s*\((?:message dated|relative to) [\d-]+\)$", "", wording or "").strip()
    at = passage.lower().find(wording.lower()) if wording else -1
    if at >= 0:
        return at, at + len(wording)
    dates = dates_in(passage)
    if dates:
        found = next((row for row in dates if row[2]["date_text"] == wording), dates[0])
        return found[0], found[1]
    return None


def title(passage, date_text=""):
    """The clause that holds the date, without the date. The start of the passage when that leaves too little."""
    passage = " ".join(passage.split())
    if "\t" in passage or not passage:
        return _short(passage)
    where = _place(passage, date_text)
    korean = len(re.findall(r"[가-힣]", passage)) * 2 > sum(c.isalpha() for c in passage)
    make = _korean if korean else _english
    text = ""
    if where:
        clause_start, clause_end = date_clause(passage, *where)
        if said := re.match(r"\s+that\s+[^,.;]+", passage[clause_end:]):
            clause_end += said.end()  # "told you that the lease would not be renewed"
        before = passage[clause_start:max(clause_start, where[0])]
        after = passage[min(where[1], clause_end):clause_end]
        if not korean:
            before = _JOINT.sub("", " " + re.sub(r"\s+(?:a\s+few|some|several)\s+(?:days|weeks)(?:\s+after)?\s*$", "", before))
            before = "" if _BY_LETTER.match(before) else before
        else:
            after = _KO_PARTICLE.sub("", after)
        text = make(f"{before} {after}")
    if sum(c.isalpha() for c in text) < (3 if korean else 6):
        text = make(timeline_relative.strip_wording(passage)) or passage
    text = _short(text)
    return text[:1].upper() + text[1:]


def _missed_title(marker, passage):
    """The words that say it did not happen come first and are never cut. The source's own words may be."""
    if len(passage) > MISSED_LIMIT:
        passage = passage[:MISSED_LIMIT].rsplit(" ", 1)[0].rstrip(" ,.;:") + "…"
    return f"{marker}{passage}”"


def event_description(payload):
    """What an accepted event is called: the source's sentence, without the label the rule put in front of it.

    An event that did not happen keeps the words that say so. So does a day that only starts a situation or names a document.
    """
    wording = str(payload.get("description") or "")
    label = _LABEL.match(wording)
    return wording[label.end():] if label else wording


def suggestion_title(suggestion):
    """The title of one chronology suggestion, from its stored wording. Older suggestions need no change."""
    payload = suggestion.payload or {}
    wording = payload.get("description") or payload.get("text") or ""
    if not_done := timeline_missed.split(wording) or timeline_states.split(wording):
        return _missed_title(*not_done)
    label = _LABEL.match(wording)
    passage = wording[label.end():] if label else wording
    if wording.startswith("Source table row"):
        return _short(re.sub(r"^Source table row \([^)]*\):\s*", "", wording))
    return title(passage, (payload.get("date") or {}).get("date_text", "")) if passage else ""
