"""The passages on-device AI may read about one person: accounts they gave, testimony marked for court, and the sources of
events they had a part in. Nothing else of the case, and never the note on why they matter.

``summary.CaseRecords`` decides which records are theirs. Every passage is then checked for this user and for local AI
(``review.policy`` through ``ai.services.scope``), so a sealed, trashed or withheld file is never read here.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from caseorg_core.ai.services import scope as ai_scope
from caseorg_core.ai.services.suggestion_checks import plain_day
from caseorg_core.cases.models import Party
from caseorg_core.chronology.models import DateQualifier, EventAccount, Precision
from caseorg_core.citations.models import Anchor
from caseorg_core.review import policy
from caseorg_core.transcripts import places
from caseorg_core.transcripts import services as transcripts
from caseorg_legal.analysis.services.link_literal_direction import instruction_content

from ..testimony.models import Excerpt
from . import why_words
from .speaks_to import EVENT, EXCERPT
from .summary import CaseRecords

MAX_PASSAGES = 10
ORDER = (why_words.ACCOUNT, why_words.TESTIMONY, "witness", "took_part", "wrote", "received")
# Not after a question, whose answer would be lost, nor after the letter of "Q." and "A.".
_SENTENCE_END = re.compile(r"(?<!\b[A-Za-z])[.!。][\"'”’)\]]*(?=\s|$)")
_FIRST_PERSON = re.compile(r"\b(?:I|we|my|our|me|us)\b|(?:^|\s)(?:저[는도를의]|제가|나는|내가|우리)")


@dataclass(frozen=True)
class Source:
    passage: why_words.Passage
    anchor: Callable[[], Anchor]  # testimony gets its passage only when a sentence names it
    day: str


def allowed(user, proceeding, version, anchor=None) -> bool:
    return all(ai_scope.is_anchor_allowed(user, anchor, proceeding, to) if anchor
               else ai_scope.is_version_allowed(user, version, proceeding, to) for to in (policy.UI, policy.LOCAL_AI))


def _korean(text: str) -> bool:
    return "ko" in why_words.languages([why_words.Passage("", text)])


def _cut(text: str) -> str:
    """The whole text, or its first whole sentences: a "not" may be the last word. "" when not even one fits."""
    text = " ".join(text.split())
    if len(text) <= why_words.PASSAGE_CHARS:
        return text
    ends = [m.end() for m in _SENTENCE_END.finditer(text) if m.end() <= why_words.PASSAGE_CHARS]
    return text[:ends[-1]] if ends else ""


def _day(value, precision: str, korean: bool) -> str:
    """As in the sets AI is measured with: "5 March 2022" or "2022년 3월 5일". A month or a year stays one."""
    if value is None or precision == Precision.UNKNOWN:
        return ""
    if precision == Precision.YEAR:
        return f"{value.year}년" if korean else str(value.year)
    if precision == Precision.MONTH:
        return f"{value.year}년 {value.month}월" if korean else f"{value:%B} {value.year}"
    return f"{value.year}년 {value.month}월 {value.day}일" if korean else plain_day(value)


def _event_day(event, korean: bool) -> str:
    """Nothing for about, before or after a date and for a range: ``why_words`` compares single words and figures, so with
    "about 5 March 2022" or "from 3 to 5 March 2022" it would let AI say "on 5 March 2022"."""
    day = _day(event.date_start, event.precision, korean)
    if event.date_qualifier != DateQualifier.ON or (event.date_end and _day(event.date_end, event.precision, korean) != day):
        return ""
    return day


def _title(event, korean: bool) -> str:
    """How the case describes the event, when that is in the passage's language."""
    text = _cut(event.description)
    return text if _korean(text) == korean else ""


def _from_events(user, proceeding, records, person, events) -> list[Source]:
    accounts = list(EventAccount.objects.filter(event__in=list(events)).order_by("event_id", "id").select_related(
        "event", "anchor__version__evidence_item", "evidence_use__anchor__version__evidence_item"))
    accounts = [(a, a.evidence_use.anchor if a.evidence_use_id else a.anchor) for a in accounts
                if records.view.account_visible(a)]
    accounts = [(a, anchor) for a, anchor in accounts
                if anchor and anchor.kind == Anchor.Kind.TEXT and allowed(user, proceeding, anchor.version, anchor)]
    words = places.words_of([anchor for _, anchor in accounts])
    names = dict(Party.objects.filter(pk__in={records.person(a.party_id) for a, _ in accounts if a.party_id})
                 .values_list("pk", "name"))
    out: dict[tuple, Source] = {}
    for account, anchor in accounts:
        text, giver = _cut(words.get(anchor.pk) or anchor.quote or ""), account.party_id and records.person(account.party_id)
        korean = _korean(text)
        if giver == person:
            on = _day(account.recorded_on, Precision.DAY, korean)
            out[anchor.pk, True] = Source(why_words.Passage(why_words.ACCOUNT, text, on=on),
                                          lambda a=anchor: a, (account.recorded_on or "") and account.recorded_on.isoformat())
            continue
        part = next((p for p in ORDER if p in events[account.event_id] and p in why_words.PARTS), None)
        # With nobody recorded as the speaker, "I" could be anybody.
        if part is None or (not giver and _FIRST_PERSON.search(text)):
            continue
        event = account.event
        out.setdefault((anchor.pk, False), Source(
            why_words.Passage(part, text, on=_event_day(event, korean), event=_title(event, korean),
                              by=names.get(giver, "")),
            lambda a=anchor: a, event.date_start.isoformat() if event.date_start else ""))
    return [s for (pk, own), s in out.items() if own or (pk, True) not in out]


def _from_testimony(user, proceeding, excerpts) -> list[Source]:
    out = []
    for e in Excerpt.objects.filter(pk__in=excerpts).select_related("transcript__version__evidence_item", "transcript__run"):
        transcript, ends = e.transcript, ((e.from_page, e.from_line), (e.to_page, e.to_line))
        if not allowed(user, proceeding, transcript.version):
            continue
        try:
            text = _cut(" ".join(line.text for line in transcripts.range_lines(transcript, *ends)))
        except transcripts.TranscriptError:
            continue  # the transcript was read again and has other lines now
        on = _day(transcript.taken_on, Precision.DAY, _korean(text))
        out.append(Source(why_words.Passage(why_words.TESTIMONY, text, on=on),
                          lambda t=transcript, r=ends: transcripts.range_anchor(t, *r, user)[0],
                          transcript.taken_on.isoformat() if transcript.taken_on else ""))
    return out


def find(user, proceeding, person: int) -> list[Source]:
    """In the order AI reads them; it is given the first ``MAX_PASSAGES``."""
    records = CaseRecords(proceeding)
    theirs = records.speaks.why.get(person, {})
    events = {pk: why for (kind, pk), why in theirs.items() if kind == EVENT}
    found = [*_from_events(user, proceeding, records, person, events),
             *_from_testimony(user, proceeding, [pk for kind, pk in theirs if kind == EXCERPT])]
    found = [s for s in found if why_words.usable(s.passage) and not instruction_content(s.passage.text)
             and why_words.languages([s.passage]) <= why_words.ON]
    return sorted(found, key=lambda s: (ORDER.index(s.passage.kind), s.day == "", s.day))
