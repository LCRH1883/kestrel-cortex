"""When to withhold a comparison, and when to withhold just "they agree".

These only take a suggestion away, never give one. Dates are read from the quotes by the chronology's own reader and
compared by its one rule (``date_compare``)."""

import re
from datetime import date

from caseorg_core.chronology import date_compare

from . import timeline_dates, timeline_more_dates
from .link_ai_direction_checks import amounts, places, references

_MONTH = re.compile(r"\d\s*월")
_UNSURE_EN = re.compile(
    r"\b(?:no (?:clear |personal )?(?:memory|recollection|knowledge)|"
    r"(?:cannot|can't|couldn't|don't|didn't|(?:can|could|do|did) not|unable to) "
    r"(?:(?:quite|really|clearly|personally|actually) )?(?:remember|recall|recollect|know|see|hear|witness|observe)|"
    r"(?:cannot|can't|couldn't|(?:can|could) not|unable to) (?:tell|confirm|say)|"
    r"never (?:saw|heard|witnessed|observed)|(?:saw|heard) nothing|not (?:an? )?(?:eye)?witness|"
    r"(?:not (?:entirely |quite )?(?:sure|certain)|unsure|uncertain|maybe|perhaps|possibly|probably)|"
    r"(?:i|we) (?:think|believe|suspect|guess)|(?:may|might|could) (?:not )?have|"
    r"(?:i|we) (?:was|were) (?:only )?(?:told|informed) (?:that|by)|"
    r"(?:i|we) heard (?:that|from)|(?:i|we) (?:have|had) no (?:first[- ]?hand|direct) knowledge|"
    r"(?:i|we) (?:do not|don't|cannot|can't) (?:independently )?verify)\b", re.I)
_UNSURE_KO = re.compile(
    r"기억(?:이|은|도|을)?\s*(?:(?:잘|전혀|정확히)\s*)?(?:없|안\s*(?:나|납|났)|나지\s*않|하지\s*(?:못|않)|못)|"
    r"못\s*(?:봤|보았|들었|목격했)|(?:보지|듣지)\s*못|목격하지\s*(?:못|않)|(?:본|들은)\s*적(?:이|은|도)?\s*없|"
    r"모르겠|모릅니|몰라요|알\s*수\s*없|확실(?:하지|치)\s*않|확신할\s*수\s*없|"
    r"(?:다고|라고|다는\s*말을|라는\s*말을)\s*(?:[\w가-힣]+(?:에게|한테|로부터)\s*)?(?:전해\s*)?들었|"
    r"(?:전해\s*들었|소문으로|다고들\s*(?:해|합|하)|직접\s*(?:확인|목격)하지\s*(?:못|않))|"
    r"(?:^|\s)아마(?:도)?(?:\s|$)|수도\s*있|것\s*같(?:다|습|아|았)|듯\s*(?:합니|하다|해요)")


def uncertain(words: str) -> bool:
    """Not witnessing or recalling something does not establish whether it happened.

    Leave the entire comparison to a person when a quote expresses this limit, even
    when the same quote also asserts something on a different point.
    """
    text = " ".join(words.split()).replace("’", "'")
    return bool("?" in text or "？" in text or _UNSURE_EN.search(text) or _UNSURE_KO.search(text))


def dates_in(words: str, said_on, other_said_on=None) -> list[dict]:
    """The dates a quote gives. A day or month without a year ("9 May", "5월에") counts from the day it was said.
    "That Monday" and "yesterday" are left out: the reader takes them as the last one before that day, which they need
    not be."""
    day = said_on or other_said_on
    day = day and str(day)
    found, spans = [], []
    for start, end, value in timeline_more_dates.written(words):
        if value["precision"] == "unknown" and day:
            value = (timeline_more_dates.without_year(value, day)
                     or timeline_more_dates.relative.without_year(timeline_more_dates.plain(value), day) or value)
        found.append(timeline_dates.qualify(words, start, timeline_more_dates.plain(value), end))
        spans.append((start, end))
    if said_on:
        found += [value for start, end, value in timeline_more_dates.wordings(words, str(said_on))
                  if _MONTH.search(words[start:end]) and not any(a < end and start < b for a, b in spans)]
    return [value for value in found if value["precision"] != "unknown" and value.get("date_start")]


def _as_recorded(value: dict) -> dict:
    return {**value, **{name: date.fromisoformat(value[name]) for name in ("date_start", "date_end") if value.get(name)}}


def dates_do_not_match(first, second) -> bool:
    """Both quotes give a date, and one of them is not the very date of any in the other: less exact, about, or another.
    Asked of the quote with fewer dates, so that a day only one of them mentions does not count."""
    mine, theirs = sorted((dates_in(first[0], first[2], second[2]), dates_in(second[0], second[2], first[2])), key=len)
    return bool(mine) and any(
        all(date_compare.compare(_as_recorded(a), _as_recorded(b))["mark"] != date_compare.SAME for b in theirs)
        for a in mine)


def speaks_against_agreeing(first, second) -> str:
    """Why "they agree" may not be suggested for two (words, who, day), or an empty string."""
    if dates_do_not_match(first, second):
        return "date"
    for reason, read in (("amount", amounts), ("reference", references), ("place", places)):
        mine, theirs = read(first[0]), read(second[0])
        if mine and theirs and not mine & theirs:
            return reason
    return ""


_PLAN = re.compile(
    r"\b(?:plans? to|planned to|intends? to|intended to|hopes? to|scheduled to|expected to|going to|"
    r"would like to|will (?:try|attempt) to)\b|(?:할|될|보낼|받을|갈|올|낼|줄)\s*(?:예정|계획|생각)|"
    r"(?:예정이|예정입|예정된|계획입|기로 했|려고 했)", re.I)
_DISPATCH = re.compile(
    r"\b(?:sent|send|mail(?:ed)?|posted|posting|dispatch(?:ed)?|shipped|printed|print|outgoing|outbox|"
    r"prepared|addressed|forwarded)\b|발송|송부|우편함|보냈|보내|부쳤|출력|발신", re.I)
_RECEIPT = re.compile(
    r"\b(?:receiv(?:ed|e|ing)|get|got|arriv(?:e|ed)|reach(?:ed)?|came|delivered|handed|accepted|collected)\b|"
    r"수령|접수|받았|받지|받은|받아|받을|받다|도착|전달받|인수|건네받", re.I)


def different_steps(first: str, second: str) -> bool:
    """A plan or dispatch by itself establishes neither performance nor receipt."""
    if _PLAN.search(first) or _PLAN.search(second):
        return True
    for sent, received in ((first, second), (second, first)):
        if _DISPATCH.search(sent) and not _RECEIPT.search(sent) and _RECEIPT.search(received) and not _DISPATCH.search(received):
            return True
    return False
