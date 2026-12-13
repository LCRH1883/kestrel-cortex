"""Tests for court & trial dates and one-way external calendar sync (Graph, CalDAV, .ics)."""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.cases.models import Proceeding
from caseorg_core.chronology.models import Event, EventLink
from caseorg_legal.applications.models import Application, CourtDetermination, HearingOccurrence, OrderTerm
from caseorg_legal.court_calendar.models import (
    CalendarAccount,
    CalendarSyncEvent,
    CourtDate,
    ProceedingCalendarTarget,
)

pytestmark = pytest.mark.django_db


class FakeHTTPResponse:
    def __init__(self, body: bytes, status: int = 200, headers: dict[str, str] | None = None):
        self._body = body
        self.status = status
        self.headers = headers or {}

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


@pytest.fixture
def user():
    User = get_user_model()
    return User.objects.create_user(username="cal_tester", password="pw")


@pytest.fixture
def client(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


@pytest.fixture
def proceeding():
    return Proceeding.objects.create(
        code="C1",
        label="Smith v. Jones",
        court="Supreme Court of British Columbia",
        registry="Vancouver",
        court_file_number="S-240100",
    )


def test_only_court_and_trial_dates_are_collected_never_evidence_chronology(client, user, proceeding):
    # Create a factual chronology event (evidence) — must NEVER be included in court calendar sync
    ev = Event.objects.create(
        description="Privileged factual event from evidence — must not sync",
        date_start=date(2026, 6, 1),
        created_by=user,
    )
    EventLink.objects.create(event=ev, proceeding=proceeding)

    # Create a Trial CourtDate, an Application Hearing, and an OrderTerm due date
    r_cd = client.post(
        "/api/proceedings/C1/court-dates",
        {
            "kind": "trial",
            "title": "5-Day Civil Trial",
            "status": "scheduled",
            "start_at": "2026-11-02T10:00",
            "end_at": "2026-11-06T16:00",
            "location": "Vancouver Law Courts, Courtroom 55",
            "judicial_officer": "Justice Doe",
        },
        format="json",
    )
    assert r_cd.status_code == 201, r_cd.content

    app = Application.objects.create(proceeding=proceeding, title="Document Production", created_by=user)
    HearingOccurrence.objects.create(
        application=app,
        sequence_number=1,
        status=HearingOccurrence.Status.SET,
        scheduled_for=datetime(2026, 9, 15, 16, 45, tzinfo=timezone.utc),
        duration_minutes=60,
        location="Chambers Room 20",
    )
    det = CourtDetermination.objects.create(application=app, created_by=user)
    OrderTerm.objects.create(
        determination=det,
        term_number=1,
        exact_text="Defendant to produce accounting records",
        due_date=date(2026, 10, 1),
    )

    prev = client.get("/api/proceedings/C1/calendar/preview")
    assert prev.status_code == 200
    events = prev.json()["events"]
    kinds = [e["source_kind"] for e in events]
    assert sorted(kinds) == ["court_date", "hearing", "order_deadline"]
    summaries = " ".join(e["summary"] for e in events)
    assert "5-Day Civil Trial" in summaries
    assert "Document Production" in summaries
    assert "Order Deadline: Term #1" in summaries
    assert "Privileged factual event" not in summaries

    # .ics export includes the 3 court/trial events and excludes factual chronology
    ics_resp = client.get("/api/proceedings/C1/calendar/export.ics")
    assert ics_resp.status_code == 200
    assert "text/calendar" in ics_resp["Content-Type"]
    ics_text = ics_resp.content.decode("utf-8")
    assert "BEGIN:VCALENDAR" in ics_text
    assert ics_text.count("BEGIN:VEVENT") == 3
    assert "5-Day Civil Trial" in ics_text
    assert "Privileged factual event" not in ics_text


def test_graph_list_calendars_choose_per_case_target_and_idempotent_one_way_sync(client, user, proceeding, monkeypatch):
    monkeypatch.setenv("TEST_GRAPH_CAL_TOKEN", "graph-cal-token")

    acc_resp = client.post(
        "/api/calendar/accounts",
        {
            "name": "Firm Outlook",
            "kind": "microsoft_graph",
            "username": "counsel@example.invalid",
            "secret_env_var": "TEST_GRAPH_CAL_TOKEN",
            "calendar_id": "cal-default",
            "calendar_name": "Calendar",
        },
        format="json",
    )
    assert acc_resp.status_code == 201, acc_resp.content
    acc_id = acc_resp.json()["id"]

    # 1. List calendars so user can choose which calendar to sync to
    def fake_list_urlopen(req, timeout=30):
        assert req.get_method() == "GET"
        assert "/me/calendars" in req.full_url
        return FakeHTTPResponse(
            json.dumps(
                {
                    "value": [
                        {"id": "cal-default", "name": "Calendar", "canEdit": True, "isDefaultCalendar": True},
                        {"id": "cal-court", "name": "Court & Trial Dates", "canEdit": True, "isDefaultCalendar": False},
                    ]
                }
            ).encode("utf-8")
        )

    with patch("caseorg_legal.court_calendar.connectors.graph.urllib.request.urlopen", side_effect=fake_list_urlopen):
        cals_resp = client.get(f"/api/calendar/accounts/{acc_id}/calendars")
    assert cals_resp.status_code == 200
    assert [c["id"] for c in cals_resp.json()["calendars"]] == ["cal-default", "cal-court"]

    # 2. Choose "Court & Trial Dates" as this case's target calendar
    tgt_resp = client.put(
        "/api/proceedings/C1/calendar/target",
        {"account_id": acc_id, "calendar_id": "cal-court", "calendar_name": "Court & Trial Dates"},
        format="json",
    )
    assert tgt_resp.status_code == 200
    assert ProceedingCalendarTarget.objects.filter(proceeding=proceeding, calendar_id="cal-court").exists()

    cd = CourtDate.objects.create(
        proceeding=proceeding,
        kind=CourtDate.Kind.PRE_TRIAL,
        title="Trial Management Conference",
        start_at=datetime(2026, 10, 10, 17, 0, tzinfo=timezone.utc),
        created_by=user,
    )

    calls: list[tuple[str, str]] = []

    def fake_sync_urlopen(req, timeout=30):
        calls.append((req.get_method(), req.full_url))
        if req.get_method() == "POST":
            return FakeHTTPResponse(json.dumps({"id": "graph-ev-1", "changeKey": "ck1"}).encode("utf-8"), status=201)
        if req.get_method() == "PATCH":
            return FakeHTTPResponse(json.dumps({"id": "graph-ev-1", "changeKey": "ck2"}).encode("utf-8"), status=200)
        if req.get_method() == "DELETE":
            return FakeHTTPResponse(b"", status=204)
        raise AssertionError(f"Unexpected method {req.get_method()}")

    # 3. First sync creates the event in cal-court
    with patch("caseorg_legal.court_calendar.connectors.graph.urllib.request.urlopen", side_effect=fake_sync_urlopen):
        sync1 = client.post("/api/proceedings/C1/calendar/sync", {"account_id": acc_id}, format="json")
    assert sync1.status_code == 200, sync1.content
    assert sync1.json()["calendar_id"] == "cal-court"
    assert len(sync1.json()["created"]) == 1
    assert calls[-1][0] == "POST"
    assert "/calendars/cal-court/events" in calls[-1][1]

    # 4. Second sync with no changes makes ZERO HTTP requests
    with patch(
        "caseorg_legal.court_calendar.connectors.graph.urllib.request.urlopen",
        side_effect=AssertionError("Should not call Graph when unchanged"),
    ):
        sync2 = client.post("/api/proceedings/C1/calendar/sync", {"account_id": acc_id}, format="json")
    assert sync2.status_code == 200
    assert len(sync2.json()["unchanged"]) == 1

    # 5. Editing the court date pushes a PATCH update
    cd.location = "Courtroom 40"
    cd.save()
    with patch("caseorg_legal.court_calendar.connectors.graph.urllib.request.urlopen", side_effect=fake_sync_urlopen):
        sync3 = client.post("/api/proceedings/C1/calendar/sync", {"account_id": acc_id}, format="json")
    assert sync3.status_code == 200
    assert len(sync3.json()["updated"]) == 1
    assert calls[-1][0] == "PATCH"

    # 6. Cancelling the court date removes ONLY the app-tracked event
    cd.status = CourtDate.Status.CANCELLED
    cd.save()
    with patch("caseorg_legal.court_calendar.connectors.graph.urllib.request.urlopen", side_effect=fake_sync_urlopen):
        sync4 = client.post("/api/proceedings/C1/calendar/sync", {"account_id": acc_id}, format="json")
    assert sync4.status_code == 200
    assert len(sync4.json()["removed"]) == 1
    assert calls[-1][0] == "DELETE"
    assert CalendarSyncEvent.objects.count() == 0


def test_caldav_discover_calendars_and_push_vevent(client, user, proceeding, monkeypatch):
    monkeypatch.setenv("TEST_CALDAV_PASS", "app-pw")
    acc = CalendarAccount.objects.create(
        name="iCloud CalDAV",
        kind=CalendarAccount.Kind.CALDAV,
        caldav_url="https://caldav.example.invalid/123/calendars/",
        username="counsel@example.invalid",
        secret_env_var="TEST_CALDAV_PASS",
        calendar_id="https://caldav.example.invalid/123/calendars/court/",
        calendar_name="Court Dates",
        created_by=user,
    )
    CourtDate.objects.create(
        proceeding=proceeding,
        kind=CourtDate.Kind.TRIAL,
        title="Trial Day 1",
        start_at=datetime(2026, 12, 1, 18, 0, tzinfo=timezone.utc),
        created_by=user,
    )

    multistatus = b"""<?xml version="1.0" encoding="utf-8"?>
    <d:multistatus xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">
      <d:response>
        <d:href>/123/calendars/court/</d:href>
        <d:propstat>
          <d:prop>
            <d:displayname>Court Dates</d:displayname>
            <d:resourcetype><d:collection/><c:calendar/></d:resourcetype>
            <c:supported-calendar-component-set><c:comp name="VEVENT"/></c:supported-calendar-component-set>
          </d:prop>
        </d:propstat>
      </d:response>
    </d:multistatus>"""

    seen: list[tuple[str, str, bytes | None]] = []

    def fake_caldav(req, timeout=30):
        seen.append((req.get_method(), req.full_url, req.data))
        if req.get_method() == "PROPFIND":
            return FakeHTTPResponse(multistatus, status=207)
        if req.get_method() == "PUT":
            return FakeHTTPResponse(b"", status=201, headers={"ETag": '"etag-1"'})
        raise AssertionError(f"Unexpected {req.get_method()}")

    with patch("caseorg_legal.court_calendar.connectors.caldav.urllib.request.urlopen", side_effect=fake_caldav):
        cals = client.get(f"/api/calendar/accounts/{acc.id}/calendars")
        sync_resp = client.post("/api/proceedings/C1/calendar/sync", {"account_id": acc.id}, format="json")

    assert cals.status_code == 200
    assert cals.json()["calendars"][0]["name"] == "Court Dates"
    assert sync_resp.status_code == 200
    assert len(sync_resp.json()["created"]) == 1
    put_call = [c for c in seen if c[0] == "PUT"][0]
    assert put_call[1].startswith("https://caldav.example.invalid/123/calendars/court/")
    assert b"BEGIN:VEVENT" in (put_call[2] or b"")
    assert b"Trial Day 1" in (put_call[2] or b"")


def test_calendar_test_dry_run_and_sync_all_cases(client, user, proceeding, monkeypatch):
    monkeypatch.setenv("TEST_GRAPH_CAL_ALL", "tok-cal-all")
    p2 = Proceeding.objects.create(code="C2", title="Case Two", status=Proceeding.Status.ACTIVE)
    p3 = Proceeding.objects.create(code="C3", title="Case Three Disabled", status=Proceeding.Status.ACTIVE)

    acc = CalendarAccount.objects.create(
        name="Firm Graph",
        kind=CalendarAccount.Kind.MICROSOFT_GRAPH,
        secret_env_var="TEST_GRAPH_CAL_ALL",
        calendar_id="cal-default",
        calendar_name="Firm Court Dates",
        created_by=user,
    )
    ProceedingCalendarTarget.objects.create(
        proceeding=p2, account=acc, calendar_id="cal-c2", calendar_name="C2 Dedicated", enabled=True
    )
    ProceedingCalendarTarget.objects.create(
        proceeding=p3, account=acc, calendar_id="cal-c3", calendar_name="C3 Disabled", enabled=False
    )

    CourtDate.objects.create(
        proceeding=proceeding,
        kind=CourtDate.Kind.TRIAL,
        title="C1 Trial",
        start_at=datetime(2026, 11, 2, 17, 0, tzinfo=timezone.utc),
        created_by=user,
    )
    CourtDate.objects.create(
        proceeding=p2,
        kind=CourtDate.Kind.PRE_TRIAL,
        title="C2 Pre-Trial",
        start_at=datetime(2026, 11, 10, 17, 0, tzinfo=timezone.utc),
        created_by=user,
    )
    CourtDate.objects.create(
        proceeding=p3,
        kind=CourtDate.Kind.TRIAL,
        title="C3 Should Skip",
        start_at=datetime(2026, 11, 15, 17, 0, tzinfo=timezone.utc),
        created_by=user,
    )

    writes: list[tuple[str, str]] = []

    def fake_graph(req, timeout=30):
        method = req.get_method()
        if method == "GET" and "/calendars?" in req.full_url:
            return FakeHTTPResponse(
                json.dumps(
                    {
                        "value": [
                            {"id": "cal-default", "name": "Firm Court Dates", "isDefaultCalendar": True, "canEdit": True},
                            {"id": "cal-ro", "name": "Holidays", "isDefaultCalendar": False, "canEdit": False},
                        ]
                    }
                ).encode()
            )
        writes.append((method, req.full_url))
        return FakeHTTPResponse(json.dumps({"id": f"ev-{len(writes)}"}).encode(), status=201)

    with patch("caseorg_legal.court_calendar.connectors.graph.urllib.request.urlopen", side_effect=fake_graph):
        test_resp = client.post(f"/api/calendar/accounts/{acc.id}/test", {}, format="json")
        dry_resp = client.post(
            "/api/proceedings/C1/calendar/sync",
            {"account_id": acc.id, "dry_run": True},
            format="json",
        )
        assert writes == []  # dry-run must perform zero remote writes

        all_resp = client.post(f"/api/calendar/accounts/{acc.id}/sync-all", {}, format="json")

    assert test_resp.status_code == 200, test_resp.content
    assert test_resp.json()["ok"] is True
    assert test_resp.json()["calendar_count"] == 2
    assert test_resp.json()["editable_count"] == 1

    assert dry_resp.status_code == 200, dry_resp.content
    assert dry_resp.json()["dry_run"] is True
    assert len(dry_resp.json()["created"]) == 1

    assert all_resp.status_code == 200, all_resp.content
    data = all_resp.json()
    assert data["cases_synced"] == 2
    assert data["cases_skipped"] == ["C3"]
    assert data["created"] == 2
    assert any("/calendars/cal-default/events" in u for _, u in writes)
    assert any("/calendars/cal-c2/events" in u for _, u in writes)
    assert not any("cal-c3" in u for _, u in writes)

    # Cross-case .ics export includes all active cases' court & trial dates
    all_ics = client.get("/api/calendar/export.ics")
    assert all_ics.status_code == 200
    body = all_ics.content.decode("utf-8")
    assert "C1 Trial" in body
    assert "C2 Pre-Trial" in body

    # Pausing a case without an explicit calendar_id is allowed
    pause_resp = client.put(
        "/api/proceedings/C1/calendar/target",
        {"account_id": acc.id, "calendar_id": "", "enabled": False},
        format="json",
    )
    assert pause_resp.status_code == 200, pause_resp.content
    assert pause_resp.json()["enabled"] is False



def test_a_court_date_taken_from_a_letter_links_back_to_it(client, proceeding):
    """Send to → Calendar date on a letter: the date records which letter it came from; only one this case sees."""
    import uuid

    from django.core.files.uploadedfile import SimpleUploadedFile

    from caseorg_core.documents import fixtures

    pdf = fixtures.text_pdf([["Dear Ms Lee,", "The hearing is set for 3 March 2026."]])
    r = client.post("/api/imports/mail-files", {"files": [SimpleUploadedFile("2026-01-21 Ltr.pdf", pdf)],
                                                "request_ids": [uuid.uuid4().hex], "proceeding": "C1"},
                    format="multipart")
    assert r.status_code == 200, r.content
    letter = r.json()["results"][0]["label"]
    body = {"kind": "appearance", "title": "Hearing (from the letter)", "start_at": "2026-03-03T09:30",
            "source_label": letter}
    r = client.post("/api/proceedings/C1/court-dates", body, format="json")
    assert r.status_code == 201, r.content
    assert r.json()["source_label"] == letter
    assert CourtDate.objects.get(id=r.json()["id"]).source_label == letter

    r = client.post("/api/proceedings/C1/court-dates", {**body, "source_label": "MSG-9999"}, format="json")
    assert r.status_code == 404
