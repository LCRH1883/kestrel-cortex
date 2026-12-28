"""Reply dates: never without a source, never changed by the app, and no trace of what a case may not see."""

from datetime import date

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from caseorg_core.cases.models import Party, Proceeding, ProceedingParty
from caseorg_core.sync import applier, rows
from caseorg_core.sync.identity import uuid_for
from caseorg_legal.court_calendar import reply, sync
from caseorg_legal.court_calendar.models import CourtDate
from caseorg_legal.court_calendar.proposal_handlers import _accept_deadline
from caseorg_legal.register import doc_files
from caseorg_legal.register.models import (
    DocumentFamily,
    DocumentFamilyVersion,
    DocumentType,
    ProceduralEvent,
    ProceduralRecipient,
)
from caseorg_legal.register.services import ensure_catalogue
from caseorg_legal.register.tests import _make_evidence

pytestmark = pytest.mark.django_db

URL = "/api/proceedings/reply/court-dates"
WORKED = {"basis": "worked_out", "basis_note": "Rule 8-1(9), 21 days", "counted_from": "2026-12-16"}


class Case:
    def __init__(self):
        ensure_catalogue()
        self.user = get_user_model().objects.create_superuser("replier", password="pw")
        self.api = APIClient()
        self.api.force_authenticate(user=self.user)
        self.proc = Proceeding.objects.create(code="reply", label="Made-up case")
        self.lee = ProceedingParty.objects.create(
            proceeding=self.proc, party=Party.objects.create(name="Jordan Lee"), role="plaintiff", side="ours"
        )
        self.doc = self.document("Notice of application")
        self.served = ProceduralEvent.objects.create(
            proceeding=self.proc, family=self.doc, event_kind="served", event_date=date(2026, 12, 16),
            recorded_by=self.user,
        )

    def document(self, label, file=None):
        family = DocumentFamily.objects.create(
            proceeding=self.proc, display_label=label, doc_type=DocumentType.objects.get(code="notice_of_application"),
            home_class=2, created_by=self.user,
        )
        DocumentFamilyVersion.objects.create(
            family=family, version_number=1, is_current=True, document_version=file, created_by=self.user
        )
        return family

    def post(self, expect=201, **data):
        body = {"reply_to": self.doc.id, "reply_party": self.lee.id, "start_at": "2027-01-06", "all_day": True, **data}
        res = self.api.post(URL, body, format="json")
        assert res.status_code == expect, res.content
        return res.json()

    def patch(self, pk, expect=200, **data):
        res = self.api.patch(f"{URL}/{pk}", data, format="json")
        assert res.status_code == expect, res.content
        return res.json()

    def rows(self):
        return self.api.get(URL).json()["court_dates"]


@pytest.fixture
def case():
    return Case()


def test_a_reply_date_says_who_what_and_where_it_comes_from(case):
    row = case.post(**WORKED, counted_event=case.served.id)
    assert case.rows()[0] == {**row, "start_at": "2027-01-06T07:00:00+00:00"}
    assert row["reply_to"] == {"id": case.doc.id, "label": "Notice of application"}
    assert row["reply_party"] == {"id": case.lee.id, "name": "Jordan Lee", "side": "ours"}
    assert (row["kind"], row["status"], row["title"]) == ("deadline", "tentative", "Reply due from Jordan Lee")
    assert (row["basis"], row["basis_note"], row["counted_from"]) == tuple(WORKED.values())
    assert row["counted_event"] == {"id": case.served.id, "label": "Served"} and row["counted_changed"] is False
    assert row["created_by"] == "replier"


@pytest.mark.parametrize("left_out", ["basis_note", "counted_from"])
def test_a_worked_out_date_needs_a_rule_and_a_starting_day(case, left_out):
    case.post(400, **{k: v for k, v in WORKED.items() if k != left_out})
    assert not CourtDate.objects.exists()
    pk = case.post(basis="court")["id"]
    case.patch(pk, 400, **{k: v for k, v in WORKED.items() if k != left_out})
    pk = case.post(**WORKED)["id"]
    case.patch(pk, 400, **{left_out: None if left_out == "counted_from" else ""})
    assert CourtDate.objects.get(pk=pk).basis_note == WORKED["basis_note"]


@pytest.mark.parametrize("data", [
    {"basis": "guess"}, {"basis": "none"}, {"basis_note": "Order, page 2"}, {"basis": "court", "counted_from": "2026-12-16"},
    {"reply_to": 0}, {"reply_party": 0}, {"counted_event": 0, **WORKED}, {"kind": "trial"},
])
def test_what_does_not_fit_together_is_refused(case, data):
    case.post(400, **data)
    assert not CourtDate.objects.exists()


def test_a_source_that_is_not_worked_out_may_have_a_note_and_stays_scheduled(case):
    row = case.post(basis="court", basis_note="Order made 2 Dec 2026, para. 3")
    assert (row["status"], row["basis_note"]) == ("scheduled", "Order made 2 Dec 2026, para. 3")


def test_changing_the_source_drops_the_old_working(case):
    pk = case.post(**WORKED, counted_event=case.served.id)["id"]
    row = case.patch(pk, basis="agreed", basis_note="")
    assert (row["basis"], row["counted_from"], row["counted_event"], row["status"]) == ("agreed", None, None, "scheduled")


def test_the_calendar_form_can_change_a_worked_out_date_without_losing_its_source(case):
    pk = case.post(**WORKED)["id"]
    row = case.patch(pk, kind="deadline", title="My reply", status="scheduled", start_at="2027-01-07T00:00")
    assert (row["title"], row["status"], row["basis"]) == ("My reply", "tentative", "worked_out")
    assert case.patch(pk, status="completed")["status"] == "completed"


def test_nothing_recalculates_when_the_starting_step_changes(case):
    pk = case.post(**WORKED, counted_event=case.served.id)["id"]
    before = CourtDate.objects.get(pk=pk)
    ProceduralEvent.objects.filter(pk=case.served.pk).update(event_date=date(2026, 12, 18))
    assert case.rows()[0]["counted_changed"] is True
    after = CourtDate.objects.get(pk=pk)
    assert (after.start_at, after.counted_from) == (before.start_at, before.counted_from)
    # The day one person was served is as good as the event's own day.
    ProceduralRecipient.objects.create(event=case.served, recipient_name="Jordan Lee", served_on=date(2026, 12, 16))
    assert case.rows()[0]["counted_changed"] is False


def test_a_hidden_document_gives_no_name_note_or_step(case):
    other = Proceeding.objects.create(code="other", label="Another case")
    _item, file = _make_evidence(case.user, other, "EV-9003", "Sealed notice")
    hidden = case.document("Sealed notice", file)
    case.post(400, reply_to=hidden.id)
    pk = case.post(**WORKED, counted_event=case.served.id)["id"]
    ProceduralEvent.objects.filter(pk=case.served.pk).update(family=hidden)
    CourtDate.objects.filter(pk=pk).update(reply_to=hidden, basis_note="Sealed notice, page 2", source_label="EV-9003")
    row = case.rows()[0]
    assert (row["reply_to"], row["basis_note"], row["counted_event"], row["source_label"]) == (None, "", None, "")
    assert "Sealed" not in str(row)
    ahead = case.api.get("/api/proceedings/reply/court-ahead")
    assert "Sealed" not in ahead.content.decode()
    # Marking it as replied still works, and does not cut the link.
    assert case.patch(pk, status="completed")["reply_to"] is None
    assert CourtDate.objects.get(pk=pk).reply_to_id == hidden.id


def test_another_cases_document_party_or_step_is_refused(case):
    other = Proceeding.objects.create(code="other", label="Another case")
    party = ProceedingParty.objects.create(
        proceeding=other, party=Party.objects.create(name="Someone"), role="defendant", side="opposing"
    )
    step = ProceduralEvent.objects.create(
        proceeding=other, event_kind="served", event_date=date(2026, 12, 16), recorded_by=case.user
    )
    case.post(400, reply_party=party.id)
    case.post(400, **WORKED, counted_event=step.id)


def test_outside_calendars_get_no_source_and_no_document_name(case):
    case.post(**WORKED, counted_event=case.served.id)
    sent = _sent(case)
    assert "Reply due from Jordan Lee" in sent and "TENTATIVE" in sent
    for private in ("8-1(9)", "2026-12-16", "20261216", "16 Dec", "Notice of application", "worked_out"):
        assert private not in sent


def test_deleting_the_document_keeps_the_date(case):
    pk = case.post(**WORKED, counted_event=case.served.id)["id"]
    case.doc.versions.all().delete()
    ProceduralEvent.objects.filter(family=case.doc).delete()
    case.doc.delete()
    row = next(r for r in case.rows() if r["id"] == pk)
    assert (row["reply_to"], row["counted_event"], row["counted_from"]) == (None, None, "2026-12-16")


def test_a_reply_date_follows_a_document_joined_to_another(case):
    pk = case.post(basis="court")["id"]
    target = case.document("Amended notice of application")
    doc_files.move_version(case.proc, case.doc.id, case.doc.versions.get().id, target.id, case.user)
    assert CourtDate.objects.get(pk=pk).reply_to_id == target.id


def test_old_dates_keep_an_empty_source(case):
    res = case.api.post(URL, {"title": "Trial", "start_at": "2027-03-01T10:00"}, format="json")
    assert res.status_code == 201
    row = res.json()
    assert (row["kind"], row["basis"], row["reply_to"], row["reply_party"]) == ("trial", "", None, None)
    assert case.api.post(URL, {"start_at": "2027-03-01T10:00"}, format="json").status_code == 400


@pytest.mark.parametrize(("worked_out", "basis", "counted_from", "note"), [
    ("", "document", None, ""),
    ("14 calendar days after 2026-12-01", "worked_out", date(2026, 12, 1), "14 calendar days after 2026-12-01"),
    ("13 calendar days after 2026-12-01", "", None, "Worked out by AI: 13 calendar days after 2026-12-01"),
    ("two weeks after the letter", "", None, "Worked out by AI: two weeks after the letter"),
])
def test_an_accepted_ai_date_keeps_its_working_inside_the_app(case, worked_out, basis, counted_from, note):
    _item, _file = _make_evidence(case.user, case.proc, "COR-0061", "Letter")
    payload = {"date": "2026-12-15", "time": "", "kind": "deadline", "from": "COR-0061", "worked_out": worked_out}
    _accept_deadline(case.user, case.proc, payload, title="Reply")
    row = CourtDate.objects.get()
    assert (row.basis, row.counted_from, row.basis_note) == (basis, counted_from, note)
    assert row.status == ("tentative" if worked_out else "scheduled")
    shown = case.rows()[0]
    assert (shown["source_label"], shown["basis_note"]) == ("COR-0061", note)
    # Neither the letter nor how the date was counted leaves the app.
    sent = _sent(case)
    assert "Found by AI" in sent
    for private in ("COR-0061", "orked out", "calendar days", "two weeks", "2026-12-01"):
        assert private not in sent
    # The calendar's own form can still change it.
    assert case.patch(row.id, title="My reply", status="scheduled")["basis_note"] == note


def test_the_working_of_a_letter_this_case_may_not_see_is_not_shown(case):
    payload = {"date": "2026-12-15", "time": "", "kind": "deadline", "from": "COR-0999", "worked_out": "two weeks after it"}
    _accept_deadline(case.user, case.proc, payload, title="Reply")
    row = case.rows()[0]
    assert (row["source_label"], row["basis_note"]) == ("", "")


def _sent(case) -> str:
    """Everything that leaves for an outside calendar: each event, and the .ics file with its folded lines joined."""
    ics = case.api.get("/api/proceedings/reply/calendar/export.ics").content.decode()
    return "".join(map(str, sync.collect_court_events(case.proc))) + ics.replace("\r\n ", "").replace("\n ", "")


def test_the_reply_fields_travel_between_copies(case):
    pk = case.post(**WORKED, counted_event=case.served.id)["id"]
    row = CourtDate.objects.get(pk=pk)
    fields = rows.encode_row(row, rows.UuidCache())
    change = {"seq": 1, "op": "U", "table": CourtDate._meta.db_table, "model": CourtDate._meta.label,
              "uuid": str(uuid_for(row)), "fields": fields}
    CourtDate.objects.filter(pk=pk).update(reply_to=None, reply_party=None, basis="", basis_note="",
                                           counted_from=None, counted_event=None)
    assert not applier.apply_batch([change], default_user=case.user)["errors"]
    row.refresh_from_db()
    assert (row.reply_to_id, row.reply_party_id, row.counted_event_id) == (case.doc.id, case.lee.id, case.served.id)
    assert (row.basis, row.basis_note, row.counted_from) == ("worked_out", WORKED["basis_note"], date(2026, 12, 16))


def test_a_long_list_takes_the_same_number_of_queries(case):
    case.post(**WORKED, counted_event=case.served.id)
    with CaptureQueriesContext(connection) as one:
        case.rows()
    for _ in range(12):
        case.post(**WORKED, counted_event=case.served.id)
    with CaptureQueriesContext(connection) as many:
        assert len(case.rows()) == 13
    assert len(many) == len(one)


def test_the_ai_working_is_read_only_when_it_adds_up():
    assert reply.from_ai(date(2026, 12, 15), "14 calendar days after 2026-13-40") == {
        "basis_note": "Worked out by AI: 14 calendar days after 2026-13-40"
    }
