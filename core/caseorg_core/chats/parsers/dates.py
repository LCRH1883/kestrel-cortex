"""Timestamps in chat exports: date order, 12/24-hour time, timezone and DST.

Exports write device-local times with no offset. The date order (``ymd``, ``dmy``, ``mdy``) is
decided per file: a four-digit first part means year first; a value above 12 settles day vs month;
otherwise the order that keeps time moving forward wins; otherwise the profile's hint, flagged as
ambiguous for the user to confirm. Times keep their precision (minute or second).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .patterns import AMPM, AMPM_WORDS

DIGITS = re.compile(r"\d+")
NAMED = re.compile(r"([A-Za-z]{3,9}\.?)\s(\d{1,2}),\s(\d{4})")  # "March 2, 2026": no order to decide
ORDERS = ("ymd", "dmy", "mdy")
_CLOCK = re.compile(rf"({AMPM})? *(\d{{1,2}})[:.](\d{{2}})(?:[:.](\d{{2}}))? *({AMPM})?")


class BadTimestamp(ValueError):
    pass


@dataclass(frozen=True)
class LocalTime:
    value: datetime  # naive, device-local
    precision: str  # "second" | "minute"


@dataclass(frozen=True)
class DateDecision:
    order: str
    ambiguous: bool
    reason: str


def date_parts(raw: str) -> tuple[int, int, int]:
    parts = DIGITS.findall(raw or "")
    if len(parts) != 3 or any(len(p) > 4 for p in parts):
        raise BadTimestamp(f"Not a date: {raw!r}")
    return tuple(int(p) for p in parts)  # type: ignore[return-value]


def month_number(text: str) -> int:
    """1-12 from "10", "Oct", "Oct." or "October" (English names; other languages write numbers)."""
    from .patterns import MONTHS

    text = (text or "").strip().rstrip(".").lower()
    if text.isdigit():
        return int(text)
    for i, name in enumerate(MONTHS, start=1):
        if name == text or name[:3] == text:
            return i
    raise BadTimestamp(f"Not a month: {text!r}")


def _year(n: int, digits: int) -> int:
    return n + 2000 if digits <= 2 else n


def to_date(raw: str, order: str) -> tuple[int, int, int]:
    """(year, month, day) for a raw date under an order."""
    named = NAMED.fullmatch(raw or "")
    if named:
        return int(named[3]), month_number(named[1]), int(named[2])
    digits = [len(p) for p in DIGITS.findall(raw or "")]
    a, b, c = date_parts(raw)
    if order == "ymd":
        y, m, d = _year(a, digits[0]), b, c
    elif order == "dmy":
        y, m, d = _year(c, digits[2]), b, a
    elif order == "mdy":
        y, m, d = _year(c, digits[2]), a, b
    else:
        raise BadTimestamp(f"Unknown date order {order!r}")
    try:
        date(y, m, d)
    except ValueError as exc:
        raise BadTimestamp(f"{raw!r} is not a valid {order} date") from exc
    return y, m, d


def parse_time(raw: str) -> tuple[int, int, int | None]:
    match = _CLOCK.fullmatch(" ".join((raw or "").split()))
    if not match or (match[1] and match[5]):
        raise BadTimestamp(f"Not a time: {raw!r}")
    h, mi = int(match[2]), int(match[3])
    s = int(match[4]) if match[4] else None
    marker = match[1] or match[5]
    if marker:
        if not 1 <= h <= 12:
            raise BadTimestamp(f"{raw!r}: hour out of range for a 12-hour clock")
        h = h % 12 + (12 if marker in AMPM_WORDS["pm"] else 0)
    if not (0 <= h <= 23 and 0 <= mi <= 59 and (s is None or 0 <= s <= 59)):
        raise BadTimestamp(f"{raw!r} is not a valid time")
    return h, mi, s


def local_time(raw_date: str, raw_time: str, order: str) -> LocalTime:
    y, m, d = to_date(raw_date, order)
    h, mi, s = parse_time(raw_time)
    try:
        value = datetime(y, m, d, h, mi, s or 0)
    except ValueError as exc:
        raise BadTimestamp(str(exc)) from exc
    return LocalTime(value, "second" if s is not None else "minute")


def _fits(raw: str, order: str) -> bool:
    try:
        to_date(raw, order)
    except BadTimestamp:
        return False
    return True


def decide_order(samples: list[tuple[str, str]], hint: str = "dmy", forced: str = "") -> DateDecision:
    """Pick the date order for a file from its (raw_date, raw_time) pairs, in export order.

    Dates that fit no order at all are left out of the decision (they are reported as unreadable
    timestamps by the parser), so one malformed line cannot overturn the rest of the file.
    """
    if forced:
        return DateDecision(forced, False, "set by you")
    usable = [(d, t) for d, t in samples if any(_fits(d, o) for o in ORDERS)]
    if not usable:
        return DateDecision(hint, bool(samples), "no dates" if not samples else "no date order fits any date")
    candidates = [o for o in ORDERS if all(_fits(d, o) for d, _ in usable)]
    if not candidates:
        fits = {o: sum(_fits(d, o) for d, _ in usable) for o in ORDERS}
        best = max(fits.values())
        winners = [o for o in ORDERS if fits[o] == best]
        return DateDecision(hint if hint in winners else winners[0], True, "no date order fits every date")
    if all(NAMED.fullmatch(d) for d, _ in usable):
        return DateDecision("ymd", False, "month written as a word")
    four_first = all(len(DIGITS.findall(d)[0]) == 4 for d, _ in usable)
    if four_first and "ymd" in candidates:
        return DateDecision("ymd", False, "year first")
    if len(candidates) == 1:
        return DateDecision(candidates[0], False, "only one order gives valid dates")
    backwards = {c: _backward_steps(usable, c) for c in candidates}
    best = min(backwards.values())
    winners = [c for c in candidates if backwards[c] == best]
    if len(winners) == 1:
        return DateDecision(winners[0], False, "keeps time moving forward")
    # No evidence either way. A two-digit year first ("20.01.05") is possible but rare, so it is
    # never the silent pick; the user is asked to confirm whichever order is shown.
    if hint in winners:
        pick = hint
    else:
        pick = next((c for c in winners if c != "ymd"), winners[0])
    return DateDecision(pick, True, "day, month and year can't be told apart in this file")


def _backward_steps(samples: list[tuple[str, str]], order: str) -> int:
    prev = None
    steps = 0
    for d, t in samples:
        try:
            cur = local_time(d, t, order).value
        except BadTimestamp:
            continue
        if prev is not None and cur < prev:
            steps += 1
        prev = cur
    return steps


def zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise BadTimestamp(f"Unknown timezone {name!r}") from exc


def to_utc(local: datetime, tz: ZoneInfo) -> tuple[datetime, str]:
    """UTC instant and status: ok, ambiguous (DST fold; first occurrence used) or nonexistent."""
    first = local.replace(tzinfo=tz, fold=0)
    second = local.replace(tzinfo=tz, fold=1)
    status = "ok"
    if first.utcoffset() != second.utcoffset():
        roundtrip = first.astimezone(UTC).astimezone(tz).replace(tzinfo=None)
        status = "ambiguous" if roundtrip == local else "nonexistent"
    return first.astimezone(UTC), status
