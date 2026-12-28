"""The title of a court date an AI found: chosen by the app from a fixed list, never written by a model.

A date's title goes to outside calendars (``sync.py``), so it holds no word of the letter, only one of the titles below.
It is read from the quoted sentence by plain rules. A sentence that names two things, or a thing to file and an event
("file the response before the trial on 3 May"), does not say which the date belongs to: it gets the neutral title.
"""

from __future__ import annotations

import re

from .models import CourtDate

DEADLINE, COURT_DATE = "Deadline", "Court date"

# A thing that takes its name from an event ("trial record", "hearing fee") is not that event.
_NOT_A_THING = (r"(?! (?:records?|briefs?|binders?|books?|certificates?|fees?|scales?|costs?|lawyers?|counsel|judges?|coordinators?|"
                r"lists?|notices?|plans?|package|materials?|transcripts?|exhibits?|scheduling|reports?|agreements?|statements?)\b)")
# Longer names first: each match is taken out before the next is looked for.
_EVENTS = [(title, re.compile(form, re.I)) for title, form in (
    ("Trial management conference", r"\b(?:trial management|pre-?trial) conferences?\b|공판 ?준비 ?기일|변론 ?준비 ?기일"),
    ("Case planning conference", r"\bcase planning conferences?\b"),
    ("Judicial case conference", r"\bjudicial case conferences?\b"),
    ("Settlement conference", r"\bsettlement conferences?\b"),
    ("Case conference", r"\b(?:case |family )conferences?\b"),
    ("Mediation", rf"\bmediation\b{_NOT_A_THING}|조정 ?기일"),
    ("Arbitration", rf"\barbitration\b{_NOT_A_THING}|중재 ?기일"),
    ("Examination for discovery", r"\bexaminations? for discovery\b|\bdepositions?\b"),
    ("Judgment", r"선고 ?기일"),
    ("Hearing", rf"\bhearings?\b{_NOT_A_THING}|변론 ?기일|심문 ?기일"),
    ("Trial", rf"\btrial\b{_NOT_A_THING}|공판 ?기일"),
    ("Court appearance", rf"\bcourt appearances?\b|\bappear (?:in|before the) court\b|\breturn date\b|법원에 출석"),
)]
_DUE = [(title, re.compile(form, re.I)) for title, form in (
    ("List of documents due", r"\blists? of documents\b"),
    ("Expert report due", r"\bexpert(?:'s|s'|s)? reports?\b|감정서"),
    ("Statement of defence due", r"\bstatements? of defen[cs]e\b"),
    ("Appeal due", r"\bnotices? of appeal\b|항소장|상고장"),
    ("Written submissions due", r"\bwritten (?:submissions?|arguments?)\b|준비 ?서면|의견서"),
    ("Affidavit due", r"\baffidavits?\b|진술서"),
    ("Payment due", r"\bpayments?\b|\b(?:re)?pay(?:able)?\b|\bpaid\b|납부|지급|입금|송금"),
    ("Response due", r"\bresponses?\b|\brespond\b|답변서"),
    ("Reply due", r"\breply\b|\breplies\b|답변(?!서)|회신"),
    ("Documents due", r"\b(?:documents|records|disclosure)\b|(?:서류|자료|문서)(?=[를을는은도]? )"),
)]
_DUTY = re.compile(
    r"\b(?:due|deadline|fil(?:e|ed|ing)|serv(?:e|ed|ice)|deliver(?:ed|y)?|submit(?:ted)?|provided?|produced?|send|sent|exchanged?|respond|reply|"
    r"pay(?:able|ment)?|paid|within|no later than|not later than|on or before)\b"
    r"|\bby (?:the )?(?:\d|noon|end of|close of|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)"
    r"|까지|제출|기한|이내|마감|납부", re.I)
# What is answered, and the letter this one answers, are not what is due.
_ABOUT = re.compile(
    r"\bin (?:response|reply) to\b"
    r"|(?<=\bresponse) to (?:the |our |your |this |an? )?(?:\w+ )?(?:application|claim|counterclaim|affidavit|petition|notice|letter|offer|"
    r"list of documents|expert report)\b", re.I)

TITLES = frozenset({DEADLINE, COURT_DATE, *(t for t, _ in _EVENTS), *(t for t, _ in _DUE)})


def _named(forms, sentence: str) -> list[str]:
    out = []
    for title, form in forms:
        sentence, found = form.subn(" , ", sentence)
        if found:
            out.append(title)
    return out


def title_for(sentences: list[str], kind: str) -> str:
    """The title for a date read in ``sentences`` (more than one only when the same quote stands in several)."""
    chosen = {_one(re.sub(r"\s+", " ", s)) for s in sentences}
    title = chosen.pop() if len(chosen) == 1 else ""
    return title or (DEADLINE if kind == CourtDate.Kind.DEADLINE else COURT_DATE)


def _one(sentence: str) -> str:
    sentence = _ABOUT.sub(" ", sentence)
    events = _named(_EVENTS, sentence)
    if not _DUTY.search(sentence):
        return events[0] if len(events) == 1 else ""
    due = _named(_DUE, sentence)
    return due[0] if len(due) == 1 and not events else ""
