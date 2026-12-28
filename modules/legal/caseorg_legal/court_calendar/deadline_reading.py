"""From a model's candidate to a court date: the day and the time come from the quoted words, never from the model.

No model and no database here. ``deadline_finder`` asks the model and stores what ``check_all`` lets through; Korean
sentences are read by ``deadline_words_ko``.
"""

from __future__ import annotations

import re

from . import date_titles, deadline_dates_ko as korean, deadline_words_en as english
from .deadline_words_ko import read as read_korean
from .models import CourtDate

# Korean sentences are read by ``deadline_words_ko``. On since a set by somebody who had not seen the code passed, run once
# on 2026-12-26 (tests/fixtures/deadlines/README.md). A change to the Korean rules needs a new such set.
KOREAN = True
FROM_THE_SOURCE = ("quote", "date", "time", "worked_out")  # never taken from a model that only points at a sentence


def squash(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().casefold()


def _lines_with(quote, passage):
    """A short quotation needs a unique source sentence, with complete numbers on both sides."""
    phrase = re.compile(r"(?<!\d)" + re.escape(squash(quote)) + r"(?!\d)")
    return [line for line in english.lines(passage) if phrase.search(squash(line))]


def sentences(found: list[dict], dates=None) -> list[dict]:
    """The passages as numbered sentences, for a model that only points at one. Of Korean text only the sentences the
    rules read a date in are put to it, a bare day or time together with the heading it stands under (``shown``)."""
    out = []
    for p in found:
        if not (KOREAN and korean.HANGUL.search(p["quote"])):
            out += [dict(p, quote=line.strip()) for line in english.lines(p["quote"]) if line.strip()]
            continue
        for part, heading in korean.lines(p["quote"]):
            if not korean.HANGUL.search(part + heading.rsplit("\n", 1)[-1]):
                out += [dict(p, quote=line.strip()) for line in english.lines(part) if line.strip()]
            elif read := ([] if korean.header(part) else read_korean(part, (dates or {}).get(p["label"]), heading)):
                shown = next((f.words for f in read if f.under_heading), "")
                out.append(dict(p, quote=part, heading=heading, **({"shown": shown} if shown else {})))
            elif not korean.mostly(part):
                out.append(dict(p, quote=part))  # English with a Korean word in it: read as English
    return out


def _korean(raw: dict, passage: dict, quote: str, sent_day, selection: bool) -> list[dict]:
    """Every court date of a Korean sentence the model points at, or the one it names."""
    if selection:
        where = [(passage["quote"], passage.get("heading", ""))]
    else:
        where = [(line, heading) for line, heading in korean.lines(passage["quote"]) if squash(quote) in squash(line)]
    out = []
    for sentence, heading in where:
        if korean.header(sentence):
            return []
        for f in read_korean(sentence, sent_day, heading):
            if not selection and (str(raw.get("date") or "").strip() != f.day
                                  or not f.unclear_time and str(raw.get("time") or "").strip() != f.time
                                  or bool(str(raw.get("worked_out") or "").strip()) != bool(f.worked_out)):
                continue
            kind = str(raw.get("kind") or "").strip()
            if f.due or kind not in CourtDate.Kind.values:
                kind = CourtDate.Kind.DEADLINE if f.due else CourtDate.Kind.APPEARANCE
            elif kind == CourtDate.Kind.DEADLINE:
                kind = CourtDate.Kind.APPEARANCE
            title = date_titles.title_for([f.words], kind)
            # The same thing said twice is one date. Under a neutral title only what the model called it tells them apart.
            named = squash(title) if title not in (date_titles.DEADLINE, date_titles.COURT_DATE) else (
                squash(str(raw.get("title") or ""))[:240] or "deadline")
            out.append({"passage": passage, "quote": quote, "title": title, "named": named, "date": f.day, "time": f.time,
                        "kind": kind, "worked_out": f.worked_out, "unclear_time": f.unclear_time})
    return [o for o in out if 1990 <= int(o["date"][:4]) <= 2100]


def check_all(raw: dict, found: list[dict], dates=None, *, selection=False) -> list[dict]:
    """The dates one candidate from the model stands for, each checked against the passages it was given. An English
    sentence gives at most one; a Korean one can give a deadline and a hearing."""
    if KOREAN and (at := _passage(raw, found)) is not None:
        quote = _quote(raw, at, selection)
        if quote and korean.HANGUL.search(at["quote"] + at.get("heading", "")) and not (selection and any(k in raw for k in FROM_THE_SOURCE)):
            read = _korean(raw, at, quote, (dates or {}).get(at["label"]), selection)
            # An English sentence with a Korean word in it is read as English when Korean finds nothing.
            if read or korean.mostly(quote):
                return read
    item = check(raw, found, dates, selection=selection)
    return [item] if item else []


def _passage(raw: dict, found: list[dict]) -> dict | None:
    ref = str(raw.get("passage")).strip()
    if ref.startswith("[") and ref.endswith("]"):
        ref = ref[1:-1].strip()
    if not re.fullmatch(r"[1-9][0-9]?", ref) or int(ref) > len(found):
        return None
    return found[int(ref) - 1]


def _quote(raw: dict, passage: dict, selection: bool) -> str:
    quote = re.sub(r"\s+", " ", passage["quote"] if selection else str(raw.get("quote") or "")).strip()
    return quote if 4 <= len(quote) <= 500 and squash(quote) in squash(passage["quote"]) else ""


def check(raw: dict, found: list[dict], dates=None, *, selection=False) -> dict | None:
    """One candidate from the model, checked against the passages it was given; None when it does not hold."""
    passage = _passage(raw, found)
    if passage is None or not (quote := _quote(raw, passage, selection)):
        return None
    sent_day = (dates or {}).get(passage["label"])
    result = english.day_of(quote, sent_day)
    time = english.time_of(quote)
    if result is None or time is None:
        return None
    day, worked_out = result
    # Check the words on both sides, even for a provider that returns just the date.
    lines = _lines_with(quote, passage["quote"])
    if len(set(map(squash, lines))) != 1:
        return None
    source = lines[0]
    if (not english.scheduled(source, bool(worked_out)) or english.day_of(source, sent_day) != result
            or english.time_of(source) != time):
        return None
    if len(source) <= 500:
        quote = source
    if not 1990 <= int(day[:4]) <= 2100:
        return None
    if selection and any(key in raw for key in FROM_THE_SOURCE):
        return None
    if not selection:
        if str(raw.get("date") or "").strip() != day or str(raw.get("time") or "").strip() != time:
            return None
        if bool(str(raw.get("worked_out") or "").strip()) != bool(worked_out):
            return None
    kind = str(raw.get("kind") or "").strip()
    if kind not in CourtDate.Kind.values:
        kind = CourtDate.Kind.DEADLINE
    title = date_titles.title_for([source], kind)
    # What the model called it only tells two dates of one answer apart, as before.
    named = squash(str(raw.get("title") or ""))[:240] or "deadline"
    return {"passage": passage, "quote": quote, "title": title, "named": named, "date": day, "time": time,
            "kind": kind, "worked_out": worked_out}
