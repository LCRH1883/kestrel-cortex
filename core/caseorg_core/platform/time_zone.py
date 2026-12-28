"""The app's time zone rules, for displaying date-times the same way on every computer.

Browsers carry their own copy of the time zone database, which can be older than the server's
(BC moved to permanent UTC−7 in 2026; an older browser still applies −8 in winter). Screens
convert instants with these rules instead, so a time reads the same as the server stores it.
"""

from datetime import UTC, datetime, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

from django.conf import settings
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

FIRST_YEAR, LAST_YEAR = 1970, 2060


def _offset_minutes(zone: ZoneInfo, at: datetime) -> int:
    return int(at.astimezone(zone).utcoffset().total_seconds() // 60)


@lru_cache(maxsize=4)
def offset_periods(zone_name: str) -> list[list[int]]:
    """[[start_epoch_ms, offset_minutes], ...]: each offset applies from its start until the next."""
    zone = ZoneInfo(zone_name)
    at = datetime(FIRST_YEAR, 1, 1, tzinfo=UTC)
    end = datetime(LAST_YEAR, 1, 1, tzinfo=UTC)
    current = _offset_minutes(zone, at)
    periods = [[int(at.timestamp() * 1000), current]]
    step = timedelta(hours=6)
    while at < end:
        nxt = at + step
        off = _offset_minutes(zone, nxt)
        if off != current:
            lo, hi = at, nxt  # the change happens in (lo, hi]; narrow it to the minute
            while hi - lo > timedelta(minutes=1):
                mid = lo + (hi - lo) / 2
                if _offset_minutes(zone, mid) == current:
                    lo = mid
                else:
                    hi = mid
            hi = hi.replace(second=0, microsecond=0)
            periods.append([int(hi.timestamp() * 1000), off])
            current = off
        at = nxt
    return periods


@api_view(["GET"])
@permission_classes([AllowAny])
def time_zone(request: Request) -> Response:
    """The app's zone and its UTC offsets, and this installation's date format (no case data; also used before
    signing in)."""
    from .models import DisplaySettings

    name = settings.TIME_ZONE
    return Response({"zone": name, "periods": offset_periods(name),
                     "date_format": DisplaySettings.current().date_format})


@api_view(["GET", "PATCH"])
def date_format(request: Request) -> Response:
    """Settings → Date format. GET {date_format, choices}; PATCH {date_format}: how dates are shown here."""
    from .models import DisplaySettings

    choices = [value for value, _ in DisplaySettings.DateFormat.choices]
    if request.method == "PATCH":
        wanted = request.data.get("date_format") if isinstance(request.data, dict) else None
        if wanted not in choices:
            return Response({"detail": f"Choose one of: {', '.join(choices)}."}, status=400)
        row = DisplaySettings.objects.order_by("id").first() or DisplaySettings()
        row.date_format = wanted
        row.save()
    return Response({"date_format": DisplaySettings.current().date_format, "choices": choices})
