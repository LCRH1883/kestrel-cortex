"""Read an English deadline or court date from its own words. No model, database or calendar writes."""

from __future__ import annotations

import re
from datetime import date, timedelta

from caseorg_core.ai.services.mention_candidates import find_dates

_BREAK = re.compile(r"(?<=[.!?])\s+(?=[A-Z])|[\r\n]+")
_HEADER = re.compile(r"^\s*(?:>|(?:from|to|sent|date|received|subject|cc|bcc)\s*:)|\b(?:wrote|écrit)\s*:\s*$", re.I)
_CONTINUATION = re.compile(
    r"^(?:at|by|or|unless|is|was|has been|will be|had been|now|instead|cancelled|canceled|adjourned|postponed)\b", re.I)
_SCHEDULE = re.compile(
    r"\b(?:hearing|trial|appearance|conference|mediation|arbitration|examination|deposition|"
    r"court date|return date|deadline|due|expires?|expiry|scheduled for|set for|"
    r"must|shall|required to|no later than|on or before|not later than|"
    r"(?:file|serve|deliver|submit|respond|reply|pay|provide|send|complete|return)\b.{0,80}?\b(?:by|before|within))\b",
    re.I,
)
_INACTIVE = re.compile(
    r"\b(?:cancel(?:led|ed|lation)?|called off|call off|vacated|withdraw[n]?|withdrew|revoked|rescinded|"
    r"disregard|superseded|expired|took place|was held|already held|originally|previously|former|old|"
    r"no(?! later than\b)|not(?! later than\b)|never|unless|tentative(?:ly)?|proposed|subject to|unconfirmed|"
    r"was to be|was due|had been due|"
    r"(?:adjourned|postponed|extended|rescheduled|moved|changed)(?! (?:to|until|for)\b)|until further notice)\b"
    r"|n['’]t\b", re.I,
)
_CHANGE = re.compile(r"\b(?:adjourned|postponed|extended|rescheduled|moved|changed)\s+(?:to|until|for)\b", re.I)
_FOLLOW_UP = re.compile(
    r"^(?:(?:it|(?:this|that|the)(?: (?:hearing|date|deadline|trial))?)\s+(?:is|was|has|had|will)\b"
    r"|(?:cancelled|canceled|adjourned|withdrawn|postponed)\b)", re.I)


def lines(text):
    """Keep a wrapped time or withdrawal with its date, without borrowing from an unrelated sentence."""
    parts = []
    for part in _BREAK.split(text):
        line = part.strip()
        if not line:
            continue
        previous = parts[-1] if parts else ""
        if previous and not _HEADER.search(previous) and (
            previous[-1] not in ".!?" and _CONTINUATION.search(line)
            or _FOLLOW_UP.search(line) and _INACTIVE.search(line) and not find_dates(line)
        ):
            parts[-1] += " " + line
        else:
            parts.append(line)
    return parts


def scheduled(line, relative):
    words = " ".join(line.split())
    if _HEADER.search(words) or _INACTIVE.search(words) or words.endswith("?"):
        return False
    return bool(_SCHEDULE.search(words) or relative and re.match(r"^(within|in) ", words, re.I))


_DURATION = re.compile(
    r"\b(?:\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|"
    r"sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|sixty|ninety)[\s-]+"
    r"(?:(?:calendar|business|working|clear|court)[\s-]+)?(?:hours?|days?|weeks?|months?|years?)\b", re.I)
_COUNT = re.compile(r"\b(?:within|in)\s+([0-9]{1,4})\s+(?:calendar\s+)?days?\s+(?:of|after|from)\s+", re.I)
_MESSAGE = re.compile(r"(?:the date of )?this (?:letter|email|message)\b", re.I)
_RANGE_START = re.compile(r"\b\d{1,2}(?:st|nd|rd|th)?\s*(?:[-–—]|to\b|or\b|and\b)\s*$", re.I)
_RANGE_END = re.compile(r"\s*(?:[-–—]|to\b|or\b|and\b)\s*\d{1,2}\b", re.I)


def day_of(quote, sent_day):
    """Count calendar days only from the date immediately following the count or from this message."""
    days = find_dates(quote)
    if len(days) > 1 or days and (days[0].precision != "day" or days[0].ambiguous):
        return None
    durations = list(_DURATION.finditer(quote))
    if not durations:
        if not days:
            return None
        before, after = quote[:days[0].start], quote[days[0].end:]
        if _RANGE_START.search(before) or _RANGE_END.match(after) or _CHANGE.search(after):
            return None
        return days[0].readings[0], ""
    count = _COUNT.search(quote)
    if len(durations) != 1 or not count or count.start(1) != durations[0].start() or not int(count[1]):
        return None
    if days:
        if days[0].start != count.end():
            return None
        base = days[0].readings[0]
    else:
        if not sent_day or not _MESSAGE.match(quote, count.end()):
            return None
        base = sent_day
    try:
        due = date.fromisoformat(base) + timedelta(days=int(count[1]))
    except (ValueError, OverflowError):
        return None
    return due.isoformat(), f"{int(count[1])} calendar days after {base}"


# Match the whole time before checking the numbers. A bad minute must not turn into a second, valid hour.
_SUFFIX = r"[ap]\.?m\.?"
_CLOCK = re.compile(
    rf"(?<![\w:])(?:(\d+)\s*([:.])\s*(\d+)(?:(:\d+)|\s*({_SUFFIX}))?|(\d+)\s*({_SUFFIX})|(?:(\d{{1,2}})\s+)?(noon))(?!\w)",
    re.I,
)
_UNCLEAR = re.compile(
    r"\b(?:midnight|close of business|end of (?:the )?day|o['’]clock)\b"
    rf"|\b\d{{1,2}}\s*(?:[-–—]|to\b|or\b)\s*\d{{1,2}}(?:[:.]\d+|\s*{_SUFFIX})"
    rf"|(?:{_SUFFIX}|\b\d{{1,2}}:\d\d)\s*(?:[-–—]|to\b|or\b)\s*\d"
    r"|\bat\s+\d{1,4}\b(?!\s*(?::|\.\d|[ap]\.?m\b|noon\b))", re.I)


def time_of(quote):
    if _UNCLEAR.search(quote):
        return None
    times = set()
    for match in _CLOCK.finditer(quote):
        hour, separator, minute, seconds, suffix, bare_hour, bare_suffix, noon_hour, noon = match.groups()
        if noon:
            if noon_hour and noon_hour != "12":
                return None
            times.add("12:00")
            continue
        if separator == "." and not suffix:
            if re.search(r"\b(?:at|by|before)\s*$", quote[:match.start()], re.I) and len(hour) <= 2:
                return None
            continue  # amounts, dates or reference numbers
        hour, minute, suffix = hour or bare_hour, minute or "00", suffix or bare_suffix
        if seconds or len(hour) > 2 or len(minute) != 2 or int(minute) > 59:
            return None
        h = int(hour)
        if suffix:
            if not 1 <= h <= 12:
                return None
            h = h % 12 + (12 if suffix.lower().startswith("p") else 0)
        elif h > 23:
            return None
        times.add(f"{h:02}:{minute}")
    return next(iter(times), "") if len(times) <= 1 else None
