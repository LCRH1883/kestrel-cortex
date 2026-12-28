"""What is next in court: hearings count, deadlines stand apart, and only what is still ahead shows."""

from datetime import date, datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from caseorg_core.cases.models import Proceeding
from caseorg_legal.applications.models import Application, CourtDetermination, HearingOccurrence, OrderTerm
from caseorg_legal.court_calendar.models import CourtDate
from caseorg_legal.register.models import DocumentFamily, DocumentFamilyVersion, DocumentType
from caseorg_legal.register.services import ensure_catalogue
from caseorg_legal.register.tests import _make_evidence

pytestmark = pytest.mark.django_db

VANCOUVER = ZoneInfo("America/Vancouver")
NOW = datetime(2026, 12, 17, 15, 0, tzinfo=VANCOUVER)


class Case:
    def __init__(self):
        self.user = get_user_model().objects.create_user("ahead", password="pw")
        self.api = APIClient()
        self.api.force_authenticate(user=self.user)
        self.proc = Proceeding.objects.create(code="ahead", label="Made-up case")
        self.app = Application.objects.create(proceeding=self.proc, title="Application for documents", created_by=self.user)

    def date(self, title, start, kind="trial", status="scheduled", **extra):
        return CourtDate.objects.create(
            proceeding=self.proc, title=title, start_at=start, kind=kind, status=status, created_by=self.user, **extra
        )

    def hearing(self, start, status="set", **extra):
        return HearingOccurrence.objects.create(application=self.app, scheduled_for=start, status=status, **extra)

    def term(self, due, status="active", text="Deliver the list of documents.", **extra):
        det = CourtDetermination.objects.create(application=self.app, created_by=self.user, **extra)
        return OrderTerm.objects.create(determination=det, exact_text=text, due_date=due, status=status)

    def ahead(self, now=NOW):
        with patch("django.utils.timezone.now", return_value=now):
            res = self.api.get("/api/proceedings/ahead/court-ahead")
        assert res.status_code == 200, res.content
        return res.json()


@pytest.fixture
def case():
    return Case()


def at(day, hour=10, zone=VANCOUVER, month=1, year=2027):
    return datetime(year, month, day, hour, tzinfo=zone)


def test_nothing_ahead(case):
    assert case.ahead() == {"next_court": None, "next_deadline": None}


def test_a_hearing_set_on_an_application_is_the_next_court_date(case):
    case.date("Trial", at(1, month=3))
    hearing = case.hearing(at(14), location="Courtroom 12")
    body = case.ahead()
    assert body["next_deadline"] is None
    row = body["next_court"]
    assert (row["source"], row["id"], row["title"]) == ("hearing", hearing.id, "Application for documents")
    assert (row["status"], row["location"], row["all_day"]) == ("set", "Courtroom 12", False)
    assert datetime.fromisoformat(row["start_at"]) == at(14)


def test_a_deadline_is_never_the_next_court_date(case):
    deadline = case.date("File the trial brief", at(4), kind="deadline")
    body = case.ahead()
    assert body["next_court"] is None
    assert (body["next_deadline"]["source"], body["next_deadline"]["id"]) == ("court_date", deadline.id)


@pytest.mark.parametrize("status", ["cancelled", "completed", "adjourned"])
def test_a_court_date_no_longer_ahead_is_left_out(case, status):
    case.date("Conference", at(2), kind="case_planning", status=status)
    case.date("Filing", at(2), kind="deadline", status=status)
    assert case.ahead() == {"next_court": None, "next_deadline": None}


@pytest.mark.parametrize(
    "status", ["removed", "consent_resolved", "heard", "decision_reserved", "adjourned_date", "adjourned_generally"]
)
def test_a_hearing_no_longer_ahead_is_left_out(case, status):
    case.hearing(at(2), status=status)
    case.hearing(None)
    assert case.ahead()["next_court"] is None


def test_a_tentative_date_shows_with_its_status(case):
    case.date("Trial", at(2), status="tentative")
    assert case.ahead()["next_court"]["status"] == "tentative"


def test_a_date_counts_until_its_own_day_ends_in_its_own_time_zone(case):
    # 23:00 on 17 December in Vancouver is already 18 December in Toronto.
    late = datetime(2026, 12, 17, 23, 0, tzinfo=VANCOUVER)
    toronto = ZoneInfo("America/Toronto")
    case.date("Toronto", datetime(2026, 12, 17, 9, tzinfo=toronto), timezone="America/Toronto")
    assert case.ahead(late)["next_court"] is None
    case.date("Vancouver", datetime(2026, 12, 17, 9, tzinfo=VANCOUVER))
    row = case.ahead(late)["next_court"]
    assert (row["title"], row["timezone"]) == ("Vancouver", "America/Vancouver")


def test_a_trial_already_under_way_is_next_until_it_ends(case):
    case.date("Trial", at(14, month=12, year=2026), end_at=at(18, 16, month=12, year=2026))
    case.date("Conference", at(19, month=12, year=2026), kind="case_planning")
    assert case.ahead()["next_court"]["title"] == "Trial"
    assert case.ahead(NOW + timedelta(days=2))["next_court"]["title"] == "Conference"


def test_the_soonest_of_an_order_term_and_a_deadline_is_next(case):
    case.date("File the trial brief", at(9), kind="deadline")
    term = case.term(date(2027, 1, 8))
    row = case.ahead()["next_deadline"]
    assert (row["source"], row["id"], row["title"], row["all_day"]) == (
        "order_term", term.id, "Deliver the list of documents.", True)
    assert datetime.fromisoformat(row["start_at"]).astimezone(VANCOUVER).date() == date(2027, 1, 8)


def test_an_order_term_due_today_is_ahead_and_yesterdays_is_not(case):
    case.term(date(2026, 12, 16))
    assert case.ahead()["next_deadline"] is None
    today = case.term(date(2026, 12, 17))
    assert case.ahead()["next_deadline"]["id"] == today.id


@pytest.mark.parametrize("status", ["complied", "satisfied", "stayed"])
def test_an_order_term_done_or_on_hold_is_left_out(case, status):
    case.term(date(2027, 1, 8), status=status)
    assert case.ahead()["next_deadline"] is None


def test_an_order_term_changed_by_a_later_one_gives_way_to_it(case):
    first, later = case.term(date(2027, 1, 8)), case.term(date(2027, 1, 20))
    OrderTerm.objects.filter(pk=first.pk).update(status="varied", changed_by=later)
    assert case.ahead()["next_deadline"]["id"] == later.id


def test_a_term_of_an_order_this_case_may_not_read_leaves_no_trace(case):
    ensure_catalogue()
    other = Proceeding.objects.create(code="other", label="Another case")
    _item, file = _make_evidence(case.user, other, "EV-9002", "Hidden order")
    doc_type = DocumentType.objects.filter(is_order=True).first()
    family = DocumentFamily.objects.create(
        proceeding=case.proc, display_label="Hidden order", doc_type=doc_type, home_class=7, created_by=case.user
    )
    version = DocumentFamilyVersion.objects.create(
        family=family, version_number=1, document_version=file, created_by=case.user
    )
    term = case.term(date(2027, 1, 8), order_family=family)
    OrderTerm.objects.filter(pk=term.pk).update(source_version=version)
    assert case.ahead() == {"next_court": None, "next_deadline": None}


def test_another_case_adds_nothing_and_queries_do_not_grow(case):
    other = Proceeding.objects.create(code="other", label="Another case")
    CourtDate.objects.create(proceeding=other, title="Not ours", start_at=at(1), created_by=case.user)
    assert case.ahead()["next_court"] is None
    case.date("Trial", at(20))
    case.hearing(at(21))
    case.term(date(2027, 1, 22))
    with CaptureQueriesContext(connection) as one:
        case.ahead()
    for day in range(1, 15):
        case.date("Trial", at(day, month=2))
        case.hearing(at(day, month=2))
        case.term(date(2027, 2, day))
    with CaptureQueriesContext(connection) as many:
        case.ahead()
    assert len(many) == len(one)
