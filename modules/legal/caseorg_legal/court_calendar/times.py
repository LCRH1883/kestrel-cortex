"""Resolve a court's local time before saving a court date or a hearing."""

import re
from datetime import UTC, datetime, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings

DEFAULT_TZ = settings.TIME_ZONE or "America/Vancouver"

# Date, datetime-local, or an explicit instant. fromisoformat alone accepts any
# single separator and silently carries an offset like +05:70 into the next hour.
_FORMAT = re.compile(
    r"[0-9]{4}-?[0-9]{2}-?[0-9]{2}(?:[Tt ][0-9]{2}(?::?[0-9]{2}(?::?[0-9]{2}(?:[.,][0-9]{1,6})?)?)?"
    r"(?:Z|[+-][0-9]{2}(?::?[0-5][0-9](?::?[0-5][0-9])?)?)?)?"
)
_LABEL = {"start_at": "start time", "end_at": "end time", "scheduled_for": "hearing time"}


class CourtTimeError(ValueError):
    def __init__(self, field: str, detail: str, choices: tuple[datetime, ...] = ()):
        super().__init__(detail)
        self.payload = {"detail": detail, "field": field}
        if choices:
            self.payload["time_choices"] = [item.isoformat() for item in choices]


def court_zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise CourtTimeError("timezone", "Unknown time zone. Check the court’s time zone.") from exc


def repeated_hour(local: datetime) -> bool:
    """For a known instant in the local zone, is its wall time repeated?"""
    return local.replace(fold=0).utcoffset() != local.replace(fold=1).utcoffset()


def occurrence(instant: datetime | None, zone: tzinfo) -> str:
    if instant is None:
        return ""
    local = instant.astimezone(zone)
    if not repeated_hour(local):
        return ""
    order = "Second" if local.fold else "First"
    offset = local.strftime("%z")
    return f"{order} occurrence (UTC{offset[:3]}:{offset[3:5]})"


def court_instant(value: str | datetime | None, zone: tzinfo, field: str) -> datetime | None:
    """An offset specifies an instant. Without one, require a unique local reading."""
    if value in (None, ""):
        return None
    label = _LABEL[field]
    try:
        if isinstance(value, datetime):
            parsed = value
        elif isinstance(value, str) and _FORMAT.fullmatch(value.strip()):
            parsed = datetime.fromisoformat(value.strip())
        else:
            raise ValueError
        if parsed.tzinfo is not None:
            parsed.astimezone(UTC).astimezone(zone)  # also check the representable range
            return parsed
        first = parsed.replace(tzinfo=zone, fold=0)
        back = first.astimezone(UTC).astimezone(zone).replace(tzinfo=None)
    except (ValueError, OverflowError) as exc:
        raise CourtTimeError(field, f"Check the date and {label}. Use a calendar date and a valid time.") from exc
    if back != parsed:
        raise CourtTimeError(field, f"This {label} does not exist in {zone} because the clocks move forward. "
                                    "Choose a time before or after the change.")
    if repeated_hour(first):
        second = first.replace(fold=1)
        raise CourtTimeError(field, f"This {label} occurs twice in {zone}. Choose which one to save.", (first, second))
    return first
