"""Shared calendar connector types, secret resolution, and RFC 5545 .ics rendering."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone as dt_timezone
from zoneinfo import ZoneInfo


class CalendarConnectorError(Exception):
    def __init__(self, message: str, *, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


@dataclass
class ExternalCalendar:
    id: str
    name: str
    can_edit: bool = True
    is_default: bool = False
    owner: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class CalendarEventPayload:
    """Court-safe calendar event payload (never contains evidence or privileged notes)."""

    source_kind: str
    source_id: int
    uid: str
    proceeding_code: str
    summary: str
    start_at: datetime
    end_at: datetime
    all_day: bool = False
    timezone: str = "America/Vancouver"
    location: str = ""
    description: str = ""
    status: str = "CONFIRMED"  # CONFIRMED | TENTATIVE | CANCELLED
    categories: list[str] = field(default_factory=list)
    reminder_minutes: int | None = 60

    def payload_hash(self) -> str:
        canonical = json.dumps(
            {
                "uid": self.uid,
                "summary": self.summary,
                "start_at": self.start_at.isoformat(),
                "end_at": self.end_at.isoformat(),
                "all_day": self.all_day,
                "timezone": self.timezone,
                "location": self.location,
                "description": self.description,
                "status": self.status,
                "categories": self.categories,
                "reminder_minutes": self.reminder_minutes,
            },
            sort_keys=True,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def to_preview_dict(self) -> dict:
        return {
            "source_kind": self.source_kind,
            "source_id": self.source_id,
            "uid": self.uid,
            "proceeding_code": self.proceeding_code,
            "summary": self.summary,
            "start_at": self.start_at.isoformat(),
            "end_at": self.end_at.isoformat(),
            "all_day": self.all_day,
            "timezone": self.timezone,
            "location": self.location,
            "description": self.description,
            "status": self.status,
            "categories": self.categories,
            "reminder_minutes": self.reminder_minutes,
        }


def resolve_secret(env_var: str) -> str:
    name = (env_var or "").strip()
    if not name:
        raise CalendarConnectorError("Calendar account has no secret_env_var configured.", status_code=400)
    value = os.environ.get(name, "").strip()
    if not value:
        raise CalendarConnectorError(
            f"Environment variable '{name}' is not set on the server. "
            "Configure it in the server environment (credentials are never stored in the database).",
            status_code=400,
        )
    return value


def _ics_escape(text: str) -> str:
    return (
        (text or "")
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


def _fold_ics_line(line: str) -> str:
    """RFC 5545 line folding at 75 octets."""
    encoded = line.encode("utf-8")
    if len(encoded) <= 75:
        return line
    parts: list[str] = []
    buf = ""
    limit = 75
    for ch in line:
        if len((buf + ch).encode("utf-8")) > limit:
            parts.append(buf)
            buf = " " + ch
            limit = 75
        else:
            buf += ch
    if buf:
        parts.append(buf)
    return "\r\n".join(parts)


def _local_dt(dt: datetime, tz_name: str) -> datetime:
    try:
        tz = ZoneInfo(tz_name or "America/Vancouver")
    except Exception:  # noqa: BLE001
        tz = dt_timezone.utc
    if dt.tzinfo is None:
        return dt.replace(tzinfo=tz)
    return dt.astimezone(tz)


def _format_ics_utc(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=dt_timezone.utc)
    return dt.astimezone(dt_timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _vevent_lines(event: CalendarEventPayload, *, dtstamp: str) -> list[str]:
    lines = [
        "BEGIN:VEVENT",
        f"UID:{_ics_escape(event.uid)}",
        f"DTSTAMP:{dtstamp}",
        f"SUMMARY:{_ics_escape(event.summary)}",
        f"STATUS:{event.status}",
    ]
    if event.all_day:
        start_d: date = _local_dt(event.start_at, event.timezone).date()
        end_d: date = _local_dt(event.end_at, event.timezone).date()
        if end_d <= start_d:
            end_d = start_d + timedelta(days=1)
        lines.append(f"DTSTART;VALUE=DATE:{start_d.strftime('%Y%m%d')}")
        lines.append(f"DTEND;VALUE=DATE:{end_d.strftime('%Y%m%d')}")
    else:
        lines.append(f"DTSTART:{_format_ics_utc(event.start_at)}")
        lines.append(f"DTEND:{_format_ics_utc(event.end_at)}")
    if event.location:
        lines.append(f"LOCATION:{_ics_escape(event.location)}")
    if event.description:
        lines.append(f"DESCRIPTION:{_ics_escape(event.description)}")
    if event.categories:
        lines.append(f"CATEGORIES:{','.join(_ics_escape(c) for c in event.categories)}")
    if event.reminder_minutes is not None and event.reminder_minutes > 0:
        lines.extend(
            [
                "BEGIN:VALARM",
                "ACTION:DISPLAY",
                f"DESCRIPTION:{_ics_escape(event.summary)}",
                f"TRIGGER:-PT{int(event.reminder_minutes)}M",
                "END:VALARM",
            ]
        )
    lines.append("END:VEVENT")
    return lines


def render_ics(events: list[CalendarEventPayload], *, cal_name: str = "Court & Trial Dates") -> str:
    """Render one or more court-safe events as a valid RFC 5545 iCalendar string."""
    dtstamp = datetime.now(dt_timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Kestrel Cortex//Court Calendar//EN",
        "CALSCALE:GREGORIAN",
        f"X-WR-CALNAME:{_ics_escape(cal_name)}",
    ]
    for ev in events:
        lines.extend(_vevent_lines(ev, dtstamp=dtstamp))
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold_ics_line(line) for line in lines) + "\r\n"
