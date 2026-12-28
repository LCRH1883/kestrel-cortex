"""A court time must identify one instant before it reaches any calendar."""

from datetime import UTC, datetime

import pytest
from django.test import override_settings

from caseorg_legal.applications.models import HearingOccurrence

from .connectors import graph
from .connectors.base import render_ics
from .connectors.graph import _event_to_graph_body
from .models import CalendarAccount, CalendarSyncEvent, CourtDate
from .sync import collect_court_events, sync_proceeding_calendar
from .tests import client, proceeding, user  # noqa: F401

pytestmark = pytest.mark.django_db
DATES = "/api/proceedings/C1/court-dates"
TRIAL = {"kind": "trial", "title": "Sample hearing", "timezone": "America/Toronto", "start_at": "2024-03-10T01:30"}


@pytest.mark.parametrize(("patch", "field"), [
    ({"start_at": "2024-03-10T02:00"}, "start_at"),
    ({"end_at": "2024-03-10T02:59:59"}, "end_at"),
    ({"timezone": "Europe/London", "start_at": "2024-03-31T01:15"}, "start_at"),
    ({"timezone": "America/Torontoo"}, "timezone"),
    ({"timezone": "Asia/Seoull", "start_at": "2024-08-08T12:00Z"}, "timezone"),
    ({"start_at": "2024-08-08T12:00+05:70"}, "start_at"),
    ({"start_at": "2024-02-30"}, "start_at"),
    ({"start_at": "2024-05-02X13:45"}, "start_at"),
])
def test_invalid_clock_reading_never_saves_a_date(client, proceeding, patch, field):
    result = client.post(DATES, {**TRIAL, **patch}, format="json")
    assert result.status_code == 400
    assert result.json()["field"] == field and result.json()["detail"]
    assert not result.json().get("time_choices")
    assert not CourtDate.objects.exists()


def test_repeated_hour_requires_a_choice_for_each_endpoint_and_compares_instants(client, proceeding):
    row = {**TRIAL, "start_at": "2024-11-03T01:45", "end_at": "2024-11-03T01:15"}
    result = client.post(DATES, row, format="json")
    assert result.status_code == 400 and result.json()["field"] == "start_at"
    early, late = result.json()["time_choices"]
    assert early == "2024-11-03T01:45:00-04:00" and late == "2024-11-03T01:45:00-05:00"
    result = client.post(DATES, {**row, "start_at": early}, format="json")
    assert result.status_code == 400 and result.json()["field"] == "end_at"
    first, second = result.json()["time_choices"]
    assert not CourtDate.objects.exists()
    result = client.post(DATES, {**row, "start_at": early, "end_at": second}, format="json")
    assert result.status_code == 201
    date = CourtDate.objects.get()
    assert date.start_at == datetime(2024, 11, 3, 5, 45, tzinfo=UTC)
    assert date.end_at == datetime(2024, 11, 3, 6, 15, tzinfo=UTC)
    assert result.json()["start_occurrence"] == "First occurrence (UTC-04:00)"
    assert result.json()["end_occurrence"] == "Second occurrence (UTC-05:00)"
    for invalid in [{"end_at": first}, {"timezone": "Not/AZone"}, {"start_at": row["start_at"]}]:
        response = client.patch(f"{DATES}/{date.id}", {"title": "Should not apply", **invalid}, format="json")
        assert response.status_code == 400
        date.refresh_from_db()
        assert date.title == TRIAL["title"] and date.end_at.hour == 6
    assert client.patch(f"{DATES}/{date.id}", {"title": "Changed title"}, format="json").status_code == 200
    date.refresh_from_db()
    assert date.title == "Changed title" and date.end_at.hour == 6


@override_settings(TIME_ZONE="America/Toronto")
def test_application_hearing_uses_the_same_clock_checks(client, proceeding):
    base = "/api/proceedings/C1/applications"
    pk = client.post(base, {"title": "Synthetic motion"}, format="json").json()["id"]
    hearings = f"{base}/{pk}/hearings"
    response = client.post(hearings, {"scheduled_for": "2024-11-03T01:20"}, format="json")
    assert response.status_code == 400 and response.json()["field"] == "scheduled_for"
    first, second = response.json()["time_choices"]
    assert not HearingOccurrence.objects.exists()
    response = client.post(hearings, {"scheduled_for": second}, format="json")
    assert response.status_code == 201
    assert response.json()["scheduled_occurrence"] == "Second occurrence (UTC-05:00)"
    saved = HearingOccurrence.objects.get()
    assert saved.scheduled_for == datetime(2024, 11, 3, 6, 20, tzinfo=UTC)
    url = f"{hearings}/{saved.pk}"
    assert client.patch(url, {"scheduled_for": "2024-03-10T02:15"}, format="json").status_code == 400
    saved.refresh_from_db()
    assert saved.scheduled_for.hour == 6
    assert client.patch(url, {"scheduled_for": first}, format="json").status_code == 200
    saved.refresh_from_db()
    assert saved.scheduled_for.hour == 5


def test_calendar_exports_do_not_lose_the_chosen_occurrence(client, proceeding):
    result = client.post(DATES, {**TRIAL, "start_at": "2024-11-03T01:45-04:00",
                                 "end_at": "2024-11-03T01:15-05:00"}, format="json")
    assert result.status_code == 201
    event, = collect_court_events(proceeding)
    ics = render_ics([event])
    assert "DTSTART:20241103T054500Z" in ics and "DTEND:20241103T061500Z" in ics
    graph = _event_to_graph_body(event)
    assert graph["start"] == {"dateTime": "2024-11-03T05:45:00", "timeZone": "UTC"}
    assert graph["end"] == {"dateTime": "2024-11-03T06:15:00", "timeZone": "UTC"}
    assert event.timezone == "America/Toronto"


def test_all_day_event_ends_on_the_next_local_day_even_when_clocks_jump(client, proceeding):
    result = client.post(DATES, {**TRIAL, "start_at": "2024-03-09T23:30", "all_day": True}, format="json")
    assert result.status_code == 201
    event, = collect_court_events(proceeding)
    ics = render_ics([event])
    assert "DTSTART;VALUE=DATE:20240309" in ics and "DTEND;VALUE=DATE:20240310" in ics
    graph = _event_to_graph_body(event)
    assert graph["start"] == {"dateTime": "2024-03-09T00:00:00", "timeZone": "America/Toronto"}
    assert graph["end"] == {"dateTime": "2024-03-10T00:00:00", "timeZone": "America/Toronto"}


def test_graph_corrects_a_previously_synced_fold_once(client, proceeding, user, monkeypatch):
    result = client.post(DATES, {**TRIAL, "start_at": "2024-11-03T01:30-05:00"}, format="json")
    assert result.status_code == 201
    event, = collect_court_events(proceeding)
    account = CalendarAccount.objects.create(
        name="Mock calendar", kind=CalendarAccount.Kind.MICROSOFT_GRAPH, calendar_id="demo", created_by=user,
    )
    previous = CalendarSyncEvent.objects.create(
        account=account, proceeding=proceeding, source_kind=event.source_kind, source_id=event.source_id,
        calendar_id="demo", external_event_id="previous", payload_hash=event.payload_hash(),
    )
    calls = []

    def update(_account, calendar, payload, *, external_event_id):
        calls.append((calendar, external_event_id, _event_to_graph_body(payload)["start"]))
        return external_event_id, "updated"

    monkeypatch.setattr(graph, "upsert_event", update)
    sync_proceeding_calendar(account, proceeding, dry_run=True)
    assert not calls
    sync_proceeding_calendar(account, proceeding)
    sync_proceeding_calendar(account, proceeding)
    previous.refresh_from_db()
    assert previous.external_etag == "updated"
    assert calls == [("demo", "previous", {"dateTime": "2024-11-03T06:30:00", "timeZone": "UTC"})]
