"""What the orders require: the case-wide list, what it hides, and the application list's next hearing. All made up."""

from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from caseorg_core.documents.models import DocumentVersion
from caseorg_core.review.models import Restriction
from caseorg_core.search import service as search_service
from caseorg_core.tasks.models import Task
from caseorg_legal.analysis.test_court import _order, call
from caseorg_legal.analysis.test_proof import _source, w  # noqa: F401  (w is the fixture)
from caseorg_legal.register.models import DocumentFamilyVersion, ParagraphAnchor, ProceduralEvent

from . import pinpoints
from .models import Application, CourtDetermination, HearingOccurrence, OrderTerm
from .requirements import ENDED, NEWER, live_terms

pytestmark = pytest.mark.django_db
WORDS = "ZQX-DUTY produce the site diaries"


@pytest.fixture
def r(w):  # noqa: F811
    """A case with one application and result, a readable order in the vault, and one that can be hidden."""
    item, _, anchor = _source(w["user"], "EV-ORDER", [w["x1"]])
    secret, _, _ = _source(w["user"], "EV-SECRET", [w["x1"]])
    app = Application.objects.create(proceeding=w["x1"], title="Document production", created_by=w["user"])
    det = CourtDetermination.objects.create(application=app, created_by=w["user"])

    def term(determination=det, **kw):
        return OrderTerm.objects.create(determination=determination, **{
            "term_number": OrderTerm.objects.count() + 1, "exact_text": WORDS, "party_bound": w["northgate"], **kw})

    return {**w, "app": app, "det": det, "term": term, "item": item, "secret_item": secret, "anchor": anchor,
            "order": _order(w, "Consent order", version=DocumentVersion.objects.get(evidence_item=item)),
            "secret": _order(w, "ZQX-SECRET order", version=DocumentVersion.objects.get(evidence_item=secret))}


def hide(r):
    Restriction.objects.create(item=r["secret_item"], category=Restriction.Category.SEALED, created_by=r["user"],
                               basis="Synthetic")


def listed(r, code="X1"):
    return call(r, "get", "order-requirements", status=200, code=code)


def only(r):
    [row] = listed(r)["requirements"]
    return row


# ------------------------------------------------------------------ live_terms


def test_live_terms_are_those_still_to_be_met(r):
    kept = {s: r["term"](status=s).id for s in ("active", "breach_alleged", "extended", "varied", "appealed")}
    for status in ("complied", "satisfied", "stayed"):
        r["term"](status=status)
    r["term"](kind="factual_finding")
    r["term"](party_bound=None)  # asks nothing of anyone
    assert set(live_terms(r["x1"]).values_list("id", flat=True)) == set(kept.values())
    assert not live_terms(r["x2"]).exists()


def test_live_terms_with_only_a_date_a_start_or_a_task_count_and_dates_come_first(r):
    today = timezone.localdate()
    task = Task.objects.create(proceeding=r["x1"], title="Check", created_by=r["user"])
    undated = r["term"](party_bound=None, linked_task=task)
    starts = r["term"](party_bound=None, trigger_event="30 days after costs are assessed")
    later = r["term"](party_bound=None, due_date=today + timedelta(days=3))
    past = r["term"](party_bound=None, due_date=today - timedelta(days=3))
    assert [t.id for t in live_terms(r["x1"])] == [past.id, later.id, undated.id, starts.id]


def test_live_terms_leave_out_a_hidden_order_and_keep_a_withdrawn_one(r):
    by_place = r["term"](source_version=r["secret"], source_page=1)
    result = CourtDetermination.objects.create(application=r["app"], order_family=r["secret"].family, created_by=r["user"])
    by_result = r["term"](result)
    stays = r["term"](source_version=r["order"], source_page=1)
    assert {t.id for t in live_terms(r["x1"])} == {by_place.id, by_result.id, stays.id}
    hide(r)
    DocumentFamilyVersion.objects.filter(id=r["order"].id).update(status="withdrawn")
    assert [t.id for t in live_terms(r["x1"])] == [stays.id]


# ------------------------------------------------------------------ the two faults


def test_the_application_panel_leaves_out_terms_of_a_hidden_order(r):
    by_place = r["term"](source_version=r["secret"], source_page=1)
    result = CourtDetermination.objects.create(application=r["app"], order_family=r["secret"].family, created_by=r["user"])
    r["term"](result, exact_text="ZQX-BY-RESULT")
    shown = r["term"](exact_text="Plain term", compliance_family=r["secret"].family)
    path = f"applications/{r['app'].id}"
    assert "ZQX-SECRET" in str(call(r, "get", path, status=200))
    hide(r)
    detail = call(r, "get", path, status=200)
    assert [t["id"] for d in detail["determinations"] for t in d["terms"]] == [shown.id]
    assert "ZQX" not in str(detail)
    # Nor by its number.
    call(r, "patch", f"{path}/terms/{by_place.id}", {"status": "complied"}, 404)
    call(r, "post", f"{path}/terms/{by_place.id}/create-task", {}, 404)
    assert not Task.objects.exists()
    assert "ZQX" not in str(call(r, "patch", f"{path}/terms/{shown.id}", {"notes": "Seen"}, 200))


def test_what_was_typed_about_a_hidden_order_waits_out_of_sight(r):
    result = CourtDetermination.objects.create(application=r["app"], order_family=r["secret"].family, summary="ZQX-SUMMARY",
                                               costs_treatment="ZQX-COSTS", judicial_officer="Judge Sample",
                                               created_by=r["user"])
    path = f"applications/{r['app'].id}"
    assert "ZQX-SUMMARY" in str(call(r, "get", path, status=200))
    hide(r)
    assert [d["id"] for d in call(r, "get", path, status=200)["determinations"]] == [r["det"].id]
    assert call(r, "get", "applications", status=200)["applications"][0]["determination_count"] == 1
    # A term read from an order this case may read keeps the result, without the words about the other order.
    r["term"](result, source_version=r["order"], source_page=1, exact_text="Plain")
    detail = call(r, "get", path, status=200)
    assert len(detail["determinations"]) == 2 and "ZQX" not in str(detail)
    Restriction.objects.all().delete()
    assert "ZQX-SUMMARY" in str(call(r, "get", path, status=200))


def test_a_task_made_from_a_hidden_order_waits_out_of_sight(r):
    term = r["term"](source_version=r["secret"], source_page=1)
    task = call(r, "post", f"applications/{r['app'].id}/terms/{term.id}/create-task", {}, 201)["task"]
    own = Task.objects.create(proceeding=r["x1"], title="My own task", created_by=r["user"])

    def seen():
        found = search_service.search(r["user"], r["x1"], "ZQX-DUTY", kinds=["task"])["results"]
        return {t["id"] for t in call(r, "get", "tasks", status=200)["results"]}, len(found)

    assert seen() == ({task["id"], own.id}, 1)
    hide(r)
    assert seen() == ({own.id}, 0)
    call(r, "get", f"tasks/{task['id']}", status=404)
    assert call(r, "get", "tasks", status=200)["counts"]["total"] == 1
    Restriction.objects.all().delete()
    assert seen() == ({task["id"], own.id}, 1)


def test_the_panel_keeps_terms_of_a_withdrawn_order(r):
    kept = r["term"](source_version=r["order"], source_page=1)
    DocumentFamilyVersion.objects.filter(id=r["order"].id).update(status="withdrawn")
    detail = call(r, "get", f"applications/{r['app'].id}", status=200)
    assert [t["id"] for d in detail["determinations"] for t in d["terms"]] == [kept.id]


def test_search_leaves_out_terms_of_a_hidden_order(r):
    r["term"](source_version=r["secret"], source_page=1)

    def found():
        return search_service.search(r["user"], r["x1"], "ZQX-DUTY", kinds=["application"])["results"]

    assert len(found()) == 1
    hide(r)
    assert found() == []


def test_the_list_gives_the_next_hearing_of_each_application(r):
    now = timezone.now()

    def hearing(days, status="set", app=r["app"]):
        return HearingOccurrence.objects.create(application=app, status=status, scheduled_for=now + timedelta(days=days))

    other = Application.objects.create(proceeding=r["x1"], title="No date", created_by=r["user"])
    hearing(-5, "set", other)
    HearingOccurrence.objects.create(application=other, status="proposed")
    hearing(-20, "heard")
    for status in ("removed", "consent_resolved", "adjourned_generally", "heard", "decision_reserved", "adjourned_date"):
        hearing(1, status)
    hearing(9)
    soonest = hearing(4)
    rows = {a["id"]: a for a in call(r, "get", "applications", status=200)["applications"]}
    assert rows[r["app"].id]["next_hearing_date"] == timezone.localtime(soonest.scheduled_for).isoformat()
    assert rows[other.id]["next_hearing_date"] is None
    # On the day itself it still shows, whatever the hour.
    today = HearingOccurrence.objects.create(application=other, status="set", scheduled_for=timezone.localtime().replace(
        hour=0, minute=0, second=0, microsecond=0))
    rows = {a["id"]: a for a in call(r, "get", "applications", status=200)["applications"]}
    assert rows[other.id]["next_hearing_date"] == timezone.localtime(today.scheduled_for).isoformat()


# ------------------------------------------------------------------ the list


def test_a_row_says_what_who_when_and_where(r):
    today = timezone.localdate()
    ParagraphAnchor.objects.create(family_version=r["order"], label="1", text="Produce", page=5, order=1,
                                   anchor=r["anchor"], created_by=r["user"])
    task = Task.objects.create(proceeding=r["x1"], title="Check", due_date=today, created_by=r["user"])
    term = r["term"](source_version=r["order"], source_paragraph="1", due_date=today - timedelta(days=1), linked_task=task,
                     compliance_family=r["order"].family)
    out = listed(r)
    assert out["today"] == today.isoformat()
    assert out["counts"] == {"open": 1, "on_hold": 0, "done": 0, "changed": 0, "overdue": 1, "unassigned": 0}
    [row] = out["requirements"]
    assert row["id"] == term.id and row["text"] == WORDS and row["application"]["title"] == "Document production"
    assert row["order"] == {"family_id": r["order"].family_id, "label": "Consent order"}
    assert row["place"] == {"version_id": r["order"].id, "page": None, "paragraph": "1", "missing": False, "warning": None,
                            "reader": {"label": "EV-ORDER", "version": 1, "page": 5, "anchor": r["anchor"].id}}
    assert row["bound"] == {"id": r["northgate"].id, "name": r["northgate"].party.display_name, "side": "opposing"}
    assert row["task"] == {"id": task.id, "title": "Check", "status": task.status, "status_label": task.get_status_display(),
                           "due_date": today.isoformat()}
    assert row["proof"]["title"] == "Consent order"
    assert listed(r, "X2")["requirements"] == []


@pytest.mark.parametrize("status,days,state,overdue", [
    ("active", -1, "open", True), ("active", 0, "open", False), ("active", None, "open", False),
    ("appealed", -1, "open", True), ("stayed", -1, "on_hold", False), ("complied", -1, "done", False),
])
def test_overdue_means_the_date_passed_and_it_is_still_open(r, status, days, state, overdue):
    r["term"](status=status, due_date=None if days is None else timezone.localdate() + timedelta(days=days))
    row = only(r)
    assert (row["state"], row["overdue"]) == (state, overdue)
    assert row["place"]["missing"] is True and row["order"] is None


def test_terms_that_name_nobody_are_listed_apart(r):
    r["term"](party_bound=None, exact_text="The application is dismissed")
    out = listed(r)
    assert out["requirements"] == [] and out["counts"]["unassigned"] == 1 and out["counts"]["open"] == 0
    assert out["unassigned"][0]["text"] == "The application is dismissed"


def test_a_hidden_order_leaves_no_row_count_or_name(r):
    result = CourtDetermination.objects.create(application=r["app"], order_family=r["secret"].family, created_by=r["user"])
    past = timezone.localdate() - timedelta(days=9)
    r["term"](source_version=r["secret"], source_page=1, due_date=past)
    r["term"](result, due_date=past)
    r["term"](result, party_bound=None)
    # Read from an order this case may read, though the result and the proof name one it may not.
    kept = r["term"](result, source_version=r["order"], source_page=1, exact_text="Plain", compliance_family=r["secret"].family)
    assert listed(r)["counts"] == {"open": 3, "on_hold": 0, "done": 0, "changed": 0, "overdue": 2, "unassigned": 1}
    hide(r)
    out = listed(r)
    assert out["counts"] == {"open": 1, "on_hold": 0, "done": 0, "changed": 0, "overdue": 0, "unassigned": 0}
    assert [x["id"] for x in out["requirements"]] == [kept.id] and out["requirements"][0]["proof"] is None
    assert "ZQX" not in str(out) and "EV-SECRET" not in str(out)


@pytest.mark.parametrize("pinned", [True, False])
def test_a_withdrawn_order_keeps_its_row_and_says_so(r, pinned):
    if pinned:
        r["term"](source_version=r["order"], source_page=1)
    else:
        r["term"](CourtDetermination.objects.create(application=r["app"], order_family=r["order"].family,
                                                    created_by=r["user"]))
    assert only(r)["place"]["warning"] is None
    event = ProceduralEvent.objects.create(proceeding=r["x1"], family=r["order"].family, event_kind="struck_out",
                                           recorded_by=r["user"])
    assert only(r)["place"]["warning"] == ENDED
    event.delete()
    DocumentFamilyVersion.objects.filter(id=r["order"].id).update(status="withdrawn")
    assert only(r)["place"]["warning"] == "The order is marked withdrawn. Check this."
    assert listed(r)["counts"]["open"] == 1
    # The proof map is stricter: a withdrawn order is not shown there as a ruling.
    if pinned:
        assert not pinpoints.case_terms(r["x1"]).exists()


def test_a_newer_version_is_mentioned_only_when_this_case_may_read_it(r):
    r["term"](source_version=r["order"], source_page=1)
    DocumentFamilyVersion.objects.filter(id=r["order"].id).update(status="superseded", is_current=False)
    DocumentFamilyVersion.objects.create(
        family=r["order"].family, version_number=2, predecessor=r["order"], role="amended", created_by=r["user"],
        document_version=r["secret"].document_version)
    assert only(r)["place"]["warning"] == NEWER
    hide(r)
    assert only(r)["place"]["warning"] is None


def test_the_number_of_queries_does_not_grow(r):
    def add(n):
        for i in range(n):
            item, _, _ = _source(r["user"], f"EV-{OrderTerm.objects.count()}-{i}", [r["x1"]])
            order = _order(r, f"Order {i}", version=DocumentVersion.objects.get(evidence_item=item))
            det = CourtDetermination.objects.create(application=r["app"], order_family=order.family, created_by=r["user"])
            task = Task.objects.create(proceeding=r["x1"], title="Check", created_by=r["user"])
            r["term"](det, source_version=order, source_paragraph=str(i + 1), linked_task=task,
                      compliance_family=order.family, due_date=timezone.localdate())

    def queries():
        with CaptureQueriesContext(connection) as seen:
            count = len(listed(r)["requirements"])
        return count, len(seen)

    add(1)
    one, few = queries()
    add(19)
    twenty, many = queries()
    assert (one, twenty) == (1, 20) and few == many
