from datetime import UTC, datetime

from django.test import override_settings
from rest_framework.test import APIClient

from caseorg_core.platform.time_zone import offset_periods


def _offset_at(periods, when: datetime) -> int:
    ms = when.timestamp() * 1000
    return [off for start, off in periods if start <= ms][-1]


def test_offset_periods_follow_the_server_rules():
    periods = offset_periods("America/Vancouver")
    assert _offset_at(periods, datetime(2025, 1, 15, 12, tzinfo=UTC)) == -480  # PST
    assert _offset_at(periods, datetime(2025, 7, 15, 12, tzinfo=UTC)) == -420  # PDT
    # The change lands on the exact minute (2025-03-09 02:00 PST = 10:00 UTC).
    assert _offset_at(periods, datetime(2025, 3, 9, 9, 59, tzinfo=UTC)) == -480
    assert _offset_at(periods, datetime(2025, 3, 9, 10, 0, tzinfo=UTC)) == -420


@override_settings(TIME_ZONE="America/Vancouver")
def test_time_zone_endpoint_needs_no_sign_in(db):
    body = APIClient().get("/api/time-zone").json()
    assert body["zone"] == "America/Vancouver"
    assert body["periods"][0][0] == 0
