"""One rule for whether two recorded dates can both be right. Pure: no queries, nothing stored.

Each date becomes the earliest and latest day it can mean. ``compare(a, b)`` returns ``{"mark", "days_apart", "hint"}``:

- ``same_date``: the same day, month, year or range, at the same exactness;
- ``different_date``: no day fits both. ``days_apart`` counts between the nearest days; one day is a difference;
- ``different_time``: the same day, both with a time, and the times differ (to the minute when one has no seconds);
- ``less_exact``: some day fits both ("March 2024" and "18 March 2024", a day inside a range). Not a difference;
- ``approximate``: either side says "about". How wide "about" is, is not recorded, so it is never called different;
- ``None``: either date is unknown.

``hint`` is ``check_time_zone`` when only one side names its time zone and that could explain the difference.

Ranges: "between" is one day somewhere inside; "lasted" is the whole period, so two of them are compared by start and by
end. Time zones: both known, the moments are compared; both blank, as written; one missing, only the days.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import NamedTuple
from zoneinfo import ZoneInfo

from .models import DateQualifier, Precision, RangeMeaning

SAME, DIFFERENT, DIFFERENT_TIME = "same_date", "different_date", "different_time"
LESS_EXACT, APPROXIMATE = "less_exact", "approximate"
CHECK_ZONE = "check_time_zone"
# From "agrees" to "differs": which of several accounts of one person comes closest.
CLOSENESS = {SAME: 0, LESS_EXACT: 1, APPROXIMATE: 2, DIFFERENT_TIME: 3, DIFFERENT: 4, None: 5}


class Recorded(NamedTuple):
    precision: str
    start: date | None
    end: date | None
    lasted: bool
    qualifier: str
    time: time | None
    zone: str


class Days(NamedTuple):
    first: date
    last: date


def recorded(source) -> Recorded:
    """From a model with the date fields, or from its payload."""
    get = source.get if isinstance(source, dict) else lambda name: getattr(source, name, None)
    start, end, clock = get("date_start"), get("date_end"), get("time")
    if isinstance(clock, str):
        clock = time.fromisoformat(clock) if clock else None
    end = end if end and end != start else None
    return Recorded(get("precision"), start, end, bool(end) and get("range_meaning") != RangeMeaning.BETWEEN,
                    (get("date_qualifier") or DateQualifier.ON) if not end else DateQualifier.ON,
                    clock if get("precision") == Precision.DAY and not end else None, get("timezone") or "")


def _span(day: date, precision: str) -> Days:
    """The days one date can mean at its exactness."""
    if precision == Precision.YEAR:
        return Days(date(day.year, 1, 1), date(day.year, 12, 31))
    if precision == Precision.MONTH:
        following = date(day.year + (day.month == 12), day.month % 12 + 1, 1) if day < date(9999, 12, 1) else None
        return Days(day.replace(day=1), following - timedelta(days=1) if following else date.max)
    return Days(day, day)


def _possible(d: Recorded) -> Days:
    days = _span(d.start, d.precision)
    if d.end:
        return Days(days.first, _span(d.end, d.precision).last)
    if d.qualifier == DateQualifier.BEFORE and days.first > date.min:
        return Days(date.min, days.first - timedelta(days=1))
    if d.qualifier == DateQualifier.AFTER and days.last < date.max:
        return Days(days.last + timedelta(days=1), date.max)
    return days


def _gap(a: Days, b: Days) -> int:
    """Days between the nearest days of the two; 0 when some day is in both."""
    return max((b.first - a.last).days, (a.first - b.last).days, 0)


def _result(mark: str | None, days: int | None = None, hint: str | None = None) -> dict:
    return {"mark": mark, "days_apart": days, "hint": hint}


def _zone(name: str) -> ZoneInfo | None:
    try:
        return ZoneInfo(name) if name else None
    except (ValueError, OSError, KeyError):  # an unknown zone is as good as none
        return None


def _moments(d: Recorded, zone: ZoneInfo, clock: time) -> set[datetime]:
    """The moments a clock reading can mean: two of them in the hour that repeats when clocks go back."""
    return {datetime.combine(d.start, clock.replace(fold=fold), zone).astimezone(UTC) for fold in (0, 1)}


def _clocks(a: Recorded, b: Recorded) -> tuple[time, time]:
    if a.time.second and b.time.second:
        return a.time, b.time
    return a.time.replace(second=0, microsecond=0), b.time.replace(second=0, microsecond=0)


def _single_days(a: Recorded, b: Recorded) -> dict:
    """Two exact days, each with or without a time."""
    apart = abs((a.start - b.start).days)
    zones = _zone(a.zone) if a.time else None, _zone(b.zone) if b.time else None
    if a.time and b.time and all(zones):
        clock_a, clock_b = _clocks(a, b)
        at_a, at_b = _moments(a, zones[0], clock_a), _moments(b, zones[1], clock_b)
        if at_a & at_b:
            return _result(SAME)
        # The same day when it is one in either place; otherwise the nearest count.
        apart = min(abs((x.astimezone(zone).date() - y.astimezone(zone).date()).days)
                    for zone in zones for x in at_a for y in at_b)
        return _result(DIFFERENT, apart) if apart else _result(DIFFERENT_TIME)
    one_zone = bool(zones[0]) != bool(zones[1])
    if apart:
        return _result(DIFFERENT, apart, CHECK_ZONE if one_zone and apart == 1 else None)
    if a.time is None and b.time is None:
        return _result(SAME)
    if a.time is None or b.time is None:
        return _result(LESS_EXACT)
    clock_a, clock_b = _clocks(a, b)
    if clock_a == clock_b:
        return _result(SAME)
    return _result(LESS_EXACT, None, CHECK_ZONE) if one_zone else _result(DIFFERENT_TIME)


def _periods(a: Recorded, b: Recorded) -> dict:
    """Two periods that lasted: different when the starts or the ends cannot be the same."""
    gaps = [gap for one, two in ((a.start, b.start), (a.end, b.end))
            if (gap := _gap(_span(one, a.precision), _span(two, b.precision)))]
    if not gaps:
        return _result(LESS_EXACT)
    return _result(DIFFERENT, _gap(_possible(a), _possible(b)) or min(gaps))


def compare(first, second) -> dict:
    a, b = recorded(first), recorded(second)
    if Precision.UNKNOWN in (a.precision, b.precision) or a.start is None or b.start is None:
        return _result(None)
    if DateQualifier.ABOUT in (a.qualifier, b.qualifier):
        return _result(APPROXIMATE)
    plain = all(d.precision == Precision.DAY and d.end is None and d.qualifier == DateQualifier.ON for d in (a, b))
    if plain:
        return _single_days(a, b)
    if (a.precision, a.lasted, a.qualifier) == (b.precision, b.lasted, b.qualifier) and bool(a.end) == bool(b.end) and (
            _possible(a) == _possible(b)):
        return _result(SAME)
    if a.lasted and b.lasted:
        return _periods(a, b)
    gap = _gap(_possible(a), _possible(b))
    return _result(DIFFERENT, gap) if gap else _result(LESS_EXACT)


def differs(first, second) -> bool:
    """No day, or no time, fits both. "Less exact" and "about" are never a difference."""
    return compare(first, second)["mark"] in (DIFFERENT, DIFFERENT_TIME)


def conflicting(event, accounts) -> set[int]:
    """The ids of the accounts whose date cannot fit the event's, or cannot fit another account's.

    The one test for "Disputed" by date, on every screen. ``accounts`` are the ones the reader may open: models or
    payloads. Equal dates are compared once, however many accounts give them."""
    by_date: dict[Recorded, list] = {}
    for account in accounts:
        by_date.setdefault(recorded(account), []).append(account)
    given = [(key, rows[0]) for key, rows in by_date.items()]
    found = {key for key, account in given if differs(event, account)}
    for n, (key, account) in enumerate(given):
        for other, second in given[n + 1:]:
            if not (key in found and other in found) and differs(account, second):
                found |= {key, other}
    return {account["id"] if isinstance(account, dict) else account.id for key in found for account in by_date[key]}
