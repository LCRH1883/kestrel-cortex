"""The chronology grid: qualified dates, filter rows, bulk changes with Undo, merge, copy. Synthetic data only."""

import json
from datetime import date, timedelta

import pytest
from django.apps import apps
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from caseorg_core.cases.models import ClaimIssue, Party, Proceeding
from caseorg_core.platform import filter_rows

from . import services
from .models import (
    ClaimEvent,
    DateQualifier,
    Event,
    EventAccount,
    EventLink,
    EventRole,
    EventTag,
    Precision,
)

pytestmark = pytest.mark.django_db
URL = "/api/proceedings/G1"


@pytest.fixture
def case():
    return Proceeding.objects.create(code="G1", court_file_number="F-G1", court="Test court", title="Grid v. Rows")


@pytest.fixture
def user():
    return get_user_model().objects.create_superuser("grid-owner", password="a-long-test-password")


@pytest.fixture
def api(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def _event(case, user, text, day=None, qualifier=DateQualifier.ON, notes="", **extra):
    dates = {"precision": Precision.DAY, "date_start": day, "date_qualifier": qualifier} if day else {
        "precision": Precision.UNKNOWN}
    return services.create_event(proceeding=case, user=user, description=text, dates={**dates, **extra},
                                 notes=notes)


def _rows(api, query=""):
    resp = api.get(f"{URL}/chronology{query}")
    assert resp.status_code == 200, resp.content
    return resp.json()


# ------------------------------------------------------------------ dates


def test_about_and_before_sort_and_print_as_written(case, user, api):
    _event(case, user, "Booking", date(2025, 3, 3))
    _event(case, user, "Delivery due", date(2025, 3, 10))
    _event(case, user, "Wrong terminal", date(2025, 3, 10), DateQualifier.BEFORE)
    _event(case, user, "Complaint", date(2025, 3, 10), DateQualifier.AFTER)
    _event(case, user, "Promise by phone", date(2025, 3, 6), DateQualifier.ABOUT)
    _event(case, user, "Inspection", date(2025, 3, 9))
    _event(case, user, "Undated, second", manual_order=2)
    _event(case, user, "Undated, no place")
    _event(case, user, "Undated, first", manual_order=1)
    body = _rows(api)
    assert [e["description"] for e in body["events"]] == [
        "Booking", "Promise by phone", "Inspection", "Wrong terminal", "Delivery due", "Complaint",
        "Undated, first", "Undated, second", "Undated, no place",
    ]
    labels = {e["description"]: e["date_label"] for e in body["events"]}
    assert labels["Promise by phone"] == "about March 6, 2025"
    assert labels["Wrong terminal"] == "before March 10, 2025"
    assert labels["Delivery due"] == "March 10, 2025"
    # Through the API, and a range ignores a qualifier (it says lasted or between instead).
    made = api.post(f"{URL}/events", {"description": "Letter", "precision": "day", "date_start": "2025-03-06",
                                      "date_qualifier": "about"}, format="json")
    assert made.status_code == 201, made.content
    assert made.json()["date_label"] == "about March 6, 2025"
    ranged = api.post(f"{URL}/events", {"description": "Talks", "precision": "day", "date_start": "2025-03-01",
                                        "date_end": "2025-03-04", "date_qualifier": "before"}, format="json")
    assert ranged.json()["date_qualifier"] == "on"
    # Newest first keeps the undated rows last, in their own order.
    newest = [e["description"] for e in _rows(api, "?sort=-date")["events"]]
    assert newest[0] == "Complaint" and newest[-3:] == ["Undated, first", "Undated, second", "Undated, no place"]


# ------------------------------------------------------------------ filter rows


def test_filter_rows_and_count_line(case, user, api):
    claim = ClaimIssue.objects.create(proceeding=case, local_id="A2", title="Late delivery")
    chen = Party.objects.create(name="Maria Chen", kind="person")
    first = _event(case, user, "Booked", date(2025, 3, 3))
    second = _event(case, user, "Still at the pier", date(2025, 3, 4), notes="Check the gate log")
    _event(case, user, "Moved to wrong terminal", date(2025, 3, 8))
    ClaimEvent.objects.create(claim=claim, event=second)
    EventRole.objects.create(event=second, party=chen, role=EventRole.Role.ACTOR)
    api.post(f"{URL}/events/bulk", {"op": "add_tag", "tag": "key", "ids": [first.pk, second.pk]}, format="json")

    def shown(rows):
        body = _rows(api, "?filters=" + json.dumps(rows))
        return body["total"], [e["description"] for e in body["events"]]

    assert shown([{"field": "issue", "op": "any", "values": ["A2"]}]) == (3, ["Still at the pier"])
    assert shown([{"field": "tag", "op": "all", "values": ["KEY"]}]) == (3, ["Booked", "Still at the pier"])
    assert shown([{"field": "tag", "op": "none", "values": ["key"]}])[1] == ["Moved to wrong terminal"]
    assert shown([{"field": "notes", "op": "not_empty"}])[1] == ["Still at the pier"]
    assert shown([{"field": "person", "op": "any", "values": [str(chen.pk)]},
                  {"field": "issue", "op": "empty"}])[1] == []
    bad = api.get(f"{URL}/chronology?filters=" + json.dumps([{"field": "secret", "op": "any", "values": ["x"]}]))
    assert bad.status_code == 400


def test_filter_operators():
    assert filter_rows.matches(["A2", "A3"], "any", ["a3"])
    assert not filter_rows.matches(["A2"], "all", ["A2", "A3"])
    assert filter_rows.matches([], "empty") and filter_rows.matches(["x"], "not_empty")
    assert filter_rows.matches(["A1"], "none", ["A2"])
    with pytest.raises(filter_rows.FilterError):
        filter_rows.clean([{"field": "tag", "op": "any", "values": []}], {"tag": "Tags"})


# ------------------------------------------------------------------ bulk


def test_bulk_tagging_1000_events_previews_applies_and_undoes(case, user, api):
    start = date(2024, 1, 1)
    events = Event.objects.bulk_create([
        Event(description=f"Synthetic event {n}", precision=Precision.DAY, date_start=start + timedelta(days=n),
              created_by=user) for n in range(1000)
    ])
    EventLink.objects.bulk_create([EventLink(event=e, proceeding=case) for e in events])
    ids = [e.pk for e in events]

    preview = api.post(f"{URL}/events/bulk", {"op": "add_tag", "tag": "reviewed", "ids": ids, "preview": True},
                       format="json")
    assert preview.status_code == 200, preview.content
    assert len(preview.json()["changed"]) == 1000 and preview.json()["preview"] is True
    assert not EventTag.objects.exists()  # a preview writes nothing

    done = api.post(f"{URL}/events/bulk", {"op": "add_tag", "tag": "reviewed", "ids": ids}, format="json").json()
    assert len(done["changed"]) == 1000 and EventTag.objects.count() == 1000
    again = api.post(f"{URL}/events/bulk", {"op": "add_tag", "tag": "reviewed", "ids": ids}, format="json").json()
    assert again["changed"] == [] and len(again["unchanged"]) == 1000  # a retry changes nothing more

    undone = api.post(f"{URL}/events/bulk", {"undo": done["undo"]}, format="json")
    assert undone.status_code == 200, undone.content
    assert not EventTag.objects.exists()


def test_bulk_never_reaches_another_case(case, user, api):
    other = Proceeding.objects.create(code="G2", court_file_number="F-G2", court="Test court", title="Other")
    theirs = _event(other, user, "Not ours", date(2025, 1, 1))
    mine = _event(case, user, "Ours", date(2025, 1, 2))
    body = api.post(f"{URL}/events/bulk", {"op": "archive", "ids": [mine.pk, theirs.pk]}, format="json").json()
    assert body["changed"] == [mine.pk] and body["missing"] == [theirs.pk]
    theirs.refresh_from_db()
    assert theirs.archived_at is None
    assert [e["description"] for e in _rows(api, "?archived=only")["events"]] == ["Ours"]
    api.post(f"{URL}/events/bulk", {"undo": body["undo"]}, format="json")
    assert [e["description"] for e in _rows(api)["events"]] == ["Ours"]


def test_bulk_issue_and_person_changes_undo_to_their_roles(case, user, api):
    claim = ClaimIssue.objects.create(proceeding=case, local_id="A1", title="Contract")
    chen = Party.objects.create(name="Maria Chen", kind="person")
    a, b = _event(case, user, "One", date(2025, 1, 1)), _event(case, user, "Two", date(2025, 1, 2))
    ClaimEvent.objects.create(claim=claim, event=a, role=ClaimEvent.Role.EARLIER_CONTEXT)
    removed = api.post(f"{URL}/events/bulk", {"op": "remove_issue", "issue": "A1", "ids": [a.pk, b.pk]},
                       format="json").json()
    assert removed["changed"] == [a.pk] and not ClaimEvent.objects.exists()
    api.post(f"{URL}/events/bulk", {"undo": removed["undo"]}, format="json")
    assert ClaimEvent.objects.get().role == ClaimEvent.Role.EARLIER_CONTEXT
    added = api.post(f"{URL}/events/bulk", {"op": "add_person", "person": chen.pk, "role": "witness",
                                           "ids": [a.pk, b.pk]}, format="json").json()
    assert EventRole.objects.filter(party=chen, role="witness").count() == 2
    api.post(f"{URL}/events/bulk", {"undo": added["undo"]}, format="json")
    assert not EventRole.objects.exists()


# ------------------------------------------------------------------ merge and copy


def _freeze_citing(case, user, event):
    """A frozen binder edition whose analysis export records ``event`` (by app label: no product import)."""
    binder = apps.get_model("binders", "Binder").objects.create(proceeding=case, title="Hearing binder")
    edition = apps.get_model("binders", "BinderEdition").objects.create(
        binder=binder, number=1, status="frozen", frozen_at=timezone.now(), manifest={"leaves": []},
        manifest_sha256="0" * 64)
    apps.get_model("analysis", "GraphSnapshot").objects.create(
        proceeding=case, local_id="EX1", title="Chronology", kind="chronology", audience="private",
        binder_edition=edition, status="ready", created_by=user,
        data={"revisions": {"records": [{"kind": "event", "id": event.pk, "revision": None}]}})


def test_merge_is_refused_when_a_frozen_binder_cites_an_event(case, user, api):
    base = _event(case, user, "Containers still at the pier", date(2025, 3, 4))
    other = _event(case, user, "Boxes sitting at Pier 7", date(2025, 3, 4))
    _freeze_citing(case, user, other)
    refused = api.post(f"{URL}/events/merge", {"ids": [base.pk, other.pk]}, format="json")
    assert refused.status_code == 409 and "frozen binder edition" in refused.json()["detail"]
    other.refresh_from_db()
    assert other.archived_at is None and other.merged_into is None
    # Archive and other bulk changes leave the cited event alone and say why.
    body = api.post(f"{URL}/events/bulk", {"op": "archive", "ids": [base.pk, other.pk]}, format="json").json()
    assert body["changed"] == [base.pk]
    assert body["locked"] == [{"id": other.pk, "reason": "a frozen binder edition cites it"}]


def test_merge_combines_and_undo_puts_everything_back(case, user, api):
    claim = ClaimIssue.objects.create(proceeding=case, local_id="A2", title="Late delivery")
    chen = Party.objects.create(name="Maria Chen", kind="person")
    base = _event(case, user, "Containers still at the pier", date(2025, 3, 4), notes="Base note")
    other = _event(case, user, "Boxes sitting at Pier 7", date(2025, 3, 5), notes="Gate log")
    EventAccount.objects.create(event=other, created_by=user, wording="Both boxes are still sitting at Pier 7.",
                                precision=Precision.DAY, date_start=date(2025, 3, 5))
    EventRole.objects.create(event=other, party=chen, role=EventRole.Role.AUTHOR)
    ClaimEvent.objects.create(claim=claim, event=other)
    api.post(f"{URL}/events/bulk", {"op": "add_tag", "tag": "key", "ids": [other.pk]}, format="json")

    preview = api.post(f"{URL}/events/merge", {"ids": [base.pk, other.pk], "preview": True}, format="json").json()
    assert (preview["accounts"], preview["people"], preview["issues"], preview["tags"]) == (1, 1, 1, 1)
    assert not Event.objects.filter(archived_at__isnull=False).exists()

    done = api.post(f"{URL}/events/merge", {"ids": [base.pk, other.pk]}, format="json")
    assert done.status_code == 200, done.content
    rows = _rows(api)["events"]
    assert [e["id"] for e in rows] == [base.pk]
    merged = rows[0]
    assert merged["date_label"] == "March 4, 2025"  # the base keeps its date
    assert merged["account_count"] == 1 and merged["tags"] == ["key"]
    assert [c["claim"] for c in merged["claims"]] == ["A2"] and merged["roles"][0]["party"]["name"] == "Maria Chen"
    assert "Gate log" in merged["notes"]
    other.refresh_from_db()
    assert other.merged_into_id == base.pk and other.archived_at is not None

    undone = api.post(f"{URL}/events/merge", {"undo": done.json()["undo"]}, format="json")
    assert undone.status_code == 200, undone.content
    rows = {e["id"]: e for e in _rows(api)["events"]}
    assert set(rows) == {base.pk, other.pk}
    assert rows[base.pk]["account_count"] == 0 and rows[base.pk]["tags"] == [] and rows[base.pk]["claims"] == []
    assert rows[base.pk]["notes"] == "Base note"
    assert rows[other.pk]["account_count"] == 1 and rows[other.pk]["tags"] == ["key"]
    # Undo twice is refused rather than doing anything odd.
    assert api.post(f"{URL}/events/merge", {"undo": done.json()["undo"]}, format="json").status_code == 409


def test_copy_makes_an_independent_event(case, user, api):
    source = _event(case, user, "Booked two containers", date(2025, 3, 3), DateQualifier.ABOUT, notes="n")
    api.post(f"{URL}/events/bulk", {"op": "add_tag", "tag": "booking", "ids": [source.pk]}, format="json")
    made = api.post(f"{URL}/events/{source.pk}/copy", format="json")
    assert made.status_code == 201, made.content
    body = made.json()
    assert body["id"] != source.pk and body["date_label"] == "about March 3, 2025"
    assert body["tags"] == ["booking"] and body["notes"] == "n"
    api.patch(f"{URL}/events/{body['id']}", {"description": "Booked one container"}, format="json")
    source.refresh_from_db()
    assert source.description == "Booked two containers"


def test_inline_edit_of_notes_and_order(case, user, api):
    event = _event(case, user, "Undated call")
    resp = api.patch(f"{URL}/events/{event.pk}", {"notes": "Ask about the log", "manual_order": 5}, format="json")
    assert resp.status_code == 200, resp.content
    assert (resp.json()["notes"], resp.json()["manual_order"]) == ("Ask about the log", 5)
    assert api.patch(f"{URL}/events/{event.pk}", {"description": "  "}, format="json").status_code == 400


# ------------------------------------------------------------------ activity log and archived citations


def test_grid_changes_are_audited_with_counts_and_ids_only(case, user, api):
    from caseorg_core.audit import actions
    from caseorg_core.audit.models import AuditEvent

    a = _event(case, user, "Secret wording alpha", date(2025, 3, 4))
    b = _event(case, user, "Secret wording beta", date(2025, 3, 5))
    done = api.post(f"{URL}/events/bulk", {"op": "add_tag", "tag": "key", "ids": [a.pk, b.pk]}, format="json").json()
    api.post(f"{URL}/events/bulk", {"op": "add_tag", "tag": "key", "ids": [a.pk], "preview": True}, format="json")
    api.post(f"{URL}/events/bulk", {"undo": done["undo"]}, format="json")
    api.post(f"{URL}/events/bulk", {"op": "archive", "ids": [b.pk]}, format="json")
    api.post(f"{URL}/events/bulk", {"op": "restore", "ids": [b.pk]}, format="json")
    merged = api.post(f"{URL}/events/merge", {"ids": [a.pk, b.pk]}, format="json").json()
    api.post(f"{URL}/events/merge", {"undo": merged["undo"]}, format="json")
    copy = api.post(f"{URL}/events/{a.pk}/copy", format="json").json()

    rows = list(AuditEvent.objects.filter(action__startswith="chronology.").order_by("id"))
    assert [r.action for r in rows] == [
        actions.EVENTS_CHANGED, actions.EVENTS_CHANGE_UNDONE, actions.EVENTS_ARCHIVED, actions.EVENTS_RESTORED,
        actions.EVENTS_MERGED, actions.EVENTS_MERGE_UNDONE, actions.EVENT_COPIED,
    ]  # previews record nothing
    assert rows[0].detail == {"op": "add_tag", "count": 2, "ids": [a.pk, b.pk], "locked": 0}
    assert rows[4].detail["base"] == a.pk and rows[4].detail["merged"] == [b.pk]
    assert rows[6].detail == {"source": a.pk, "copy": copy["id"]}
    assert all(r.proceeding_id == case.pk and r.actor_id == user.pk for r in rows)
    assert not any("Secret" in json.dumps(r.detail) + r.target_label for r in rows)
    assert all(actions.label(r.action) != r.action for r in rows)


def test_archived_event_a_court_record_cites_stays_in_every_list(case, user, api):
    claim = ClaimIssue.objects.create(proceeding=case, local_id="A3", title="Late delivery")
    cited = _event(case, user, "Cited after archiving", date(2025, 3, 4))
    plain = _event(case, user, "Archived and uncited", date(2025, 3, 5))
    for e in (cited, plain):
        ClaimEvent.objects.create(claim=claim, event=e)
    api.post(f"{URL}/events/bulk", {"op": "archive", "ids": [cited.pk, plain.pk]}, format="json")
    _freeze_citing(case, user, cited)  # a citation that came after the archive

    shown = {e["id"]: e for e in _rows(api)["events"]}
    assert set(shown) == {cited.pk} and shown[cited.pk]["archived"] is True
    assert [e["id"] for e in services.claim_events(case, claim)] == [cited.pk]
    assert {e["id"] for e in _rows(api, "?archived=include")["events"]} == {cited.pk, plain.pk}
