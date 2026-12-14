"""Deemed receipt date calculation for emails and correspondence (configurable cutoff & timezone)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from caseorg_core.correspondence.models import Correspondence, CorrespondenceReceiptSettings

HHMM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")

COMMON_TIMEZONES = [
    "America/Vancouver",
    "America/Edmonton",
    "America/Regina",
    "America/Winnipeg",
    "America/Toronto",
    "America/Halifax",
    "America/St_Johns",
    "America/Los_Angeles",
    "America/Denver",
    "America/Chicago",
    "America/New_York",
    "UTC",
]


@dataclass(frozen=True)
class DeemedReceipt:
    date: date
    raw_local: str
    timezone: str
    rolled: bool
    reason: str


def parse_cutoff(value: str) -> time:
    m = HHMM_RE.match((value or "").strip())
    if not m:
        raise ValueError("Cutoff time must be in 24-hour HH:MM format (e.g. 16:00).")
    return time(int(m.group(1)), int(m.group(2)))


def parse_timezone(tz_name: str) -> ZoneInfo:
    name = (tz_name or "").strip() or "America/Vancouver"
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Unknown timezone '{name}'. Use an IANA timezone such as America/Vancouver.") from exc


def next_weekday(d: date) -> date:
    cur = d + timedelta(days=1)
    while cur.weekday() >= 5:
        cur += timedelta(days=1)
    return cur


def compute_deemed_received_date(
    dt: datetime | None,
    settings_obj: CorrespondenceReceiptSettings | None = None,
) -> DeemedReceipt | None:
    """Apply the configured cutoff time and timezone to a UTC/aware timestamp."""
    if dt is None:
        return None
    cfg = settings_obj or CorrespondenceReceiptSettings.current()
    tz = parse_timezone(cfg.timezone)
    local_dt = dt.astimezone(tz) if dt.tzinfo is not None else dt.replace(tzinfo=tz)
    local_date = local_dt.date()
    raw_local = local_dt.strftime("%Y-%m-%d %H:%M")

    if not cfg.enabled:
        return DeemedReceipt(
            date=local_date,
            raw_local=raw_local,
            timezone=cfg.timezone,
            rolled=False,
            reason=f"Received {raw_local} ({cfg.timezone}); cutoff rule disabled.",
        )

    cutoff = parse_cutoff(cfg.cutoff_time)
    is_weekend = local_date.weekday() >= 5
    if cfg.roll_weekends and is_weekend:
        rolled_date = next_weekday(local_date)
        return DeemedReceipt(
            date=rolled_date,
            raw_local=raw_local,
            timezone=cfg.timezone,
            rolled=True,
            reason=f"Received on a weekend ({raw_local} {cfg.timezone}) → deemed next weekday {rolled_date.isoformat()}.",
        )

    if local_dt.timetz().replace(tzinfo=None) >= cutoff:
        rolled_date = next_weekday(local_date) if cfg.roll_weekends else (local_date + timedelta(days=1))
        return DeemedReceipt(
            date=rolled_date,
            raw_local=raw_local,
            timezone=cfg.timezone,
            rolled=True,
            reason=(
                f"Received at/after {cfg.cutoff_time} ({raw_local} {cfg.timezone}) "
                f"→ deemed next {'weekday' if cfg.roll_weekends else 'day'} {rolled_date.isoformat()}."
            ),
        )

    day_desc = "on a weekend (weekend rolling off)" if is_weekend else "on a weekday"
    return DeemedReceipt(
        date=local_date,
        raw_local=raw_local,
        timezone=cfg.timezone,
        rolled=False,
        reason=f"Received before {cfg.cutoff_time} {day_desc} ({raw_local} {cfg.timezone}).",
    )


def deemed_date_for_correspondence(
    corr: Correspondence | None,
    settings_obj: CorrespondenceReceiptSettings | None = None,
) -> DeemedReceipt | None:
    """Compute deemed received date from a Correspondence record (preferring received_at, falling back to sent_at)."""
    if corr is None:
        return None
    ts = corr.received_at or corr.sent_at
    return compute_deemed_received_date(ts, settings_obj=settings_obj)


def local_sent_date(
    corr: Correspondence | None,
    settings_obj: CorrespondenceReceiptSettings | None = None,
) -> date | None:
    """The calendar day a message was sent, in the receipt settings' time zone."""
    if corr is None or corr.sent_at is None:
        return None
    cfg = settings_obj or CorrespondenceReceiptSettings.current()
    try:
        tz = parse_timezone(cfg.timezone)
    except ValueError:
        tz = ZoneInfo("UTC")
    ts = corr.sent_at
    return (ts.astimezone(tz) if ts.tzinfo is not None else ts).date()


def serialize_receipt_settings(cfg: CorrespondenceReceiptSettings) -> dict:
    return {
        "enabled": cfg.enabled,
        "cutoff_time": cfg.cutoff_time,
        "timezone": cfg.timezone,
        "roll_weekends": cfg.roll_weekends,
        "updated_at": cfg.updated_at.isoformat() if cfg.updated_at else None,
        "common_timezones": COMMON_TIMEZONES,
    }
