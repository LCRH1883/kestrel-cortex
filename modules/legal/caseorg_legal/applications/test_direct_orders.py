"""Orders made without an application, such as a case plan order: listed, followed, hidden and synced. All made up."""

from datetime import timedelta

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from caseorg_core.cases import trash as case_trash
from caseorg_core.search import service as search_service
from caseorg_core.tasks.models import Task
from caseorg_core.tasks.services import scoped_tasks
from caseorg_legal.analysis.test_court import call
from caseorg_legal.analysis.test_proof import w  # noqa: F401  (a fixture)
from caseorg_legal.court_calendar import sync as calendar
from caseorg_legal.court_calendar.ahead import court_ahead

from .models import Application, CourtDetermination, OrderTerm
from .requirements import live_terms
from .test_requirements import hide, listed, r  # noqa: F401  (r is the fixture)

pytestmark = pytest.mark.django_db
WORDS = "ZQX-PLAN the plaintiff shall list the witnesses"


def add(r, status=201, /, **body):  # noqa: F811
    return call(r, "post", "order-requirements", {
        "exact_text": WORDS, "source_version_id": r["order"].id, "source_page": 1, "source_paragraph": "2",
        "party_bound_id": r["northgate"].id, "due_basis": "court",
        "due_date": (timezone.localdate() + timedelta(days=9)).isoformat(), **body}, status)


NOTED = {"source_version_id": None, "source_page": None, "source_paragraph": "", "order_name": "Case plan order"}


def row(r, term_id):  # noqa: F811
    return next(x for x in listed(r)["requirements"] if x["id"] == term_id)


def test_what_an_order_without_an_application_requires_is_listed(r):  # noqa: F811
    first = add(r, pronounced_on="2026-11-02")
    second = add(r, source_paragraph="3")
    det = CourtDetermination.objects.get(application=None)  # the same document: one record of the order
    assert {first["determination_id"], second["determination_id"]} == {det.id} and det.case == r["x1"]
    assert (det.source_quality, det.pronounced_on.isoformat(), det.order_family) == (
        "entered_order", "2026-11-02", r["order"].family)
    shown = row(r, first["id"])
    assert shown["application"] is None and shown["order_name"] == shown["order"]["label"] == "Consent order"
    assert shown["place"]["reader"]["page"] == 1
    result = next(x for x in listed(r)["results"] if x["id"] == det.id)
    assert (result["application"], result["name"], result["written"]) == (None, "Consent order", True)
    third = call(r, "post", f"order-results/{det.id}/terms", {
        "exact_text": WORDS, "source_version_id": r["order"].id, "source_page": 3}, 201)
    assert third["term_number"] == 3
    call(r, "post", f"order-results/{r['det'].id}/terms", {"exact_text": WORDS}, 404)  # that one has an application


def test_before_the_written_order_arrives_it_needs_a_name_and_a_note(r):  # noqa: F811
    assert "name" in add(r, 400, **{**NOTED, "order_name": " "})["detail"]
    add(r, 400, **NOTED, source_quality="entered_order")
    assert not CourtDetermination.objects.filter(application=None).exists()
    out = add(r, **NOTED, source_quality="clerk_note")
    shown = row(r, out["id"])
    assert shown["order"] is None and shown["order_name"] == "Case plan order" and shown["source_quality"] == "clerk_note"


def test_nothing_is_kept_when_the_requirement_is_refused(r):  # noqa: F811
    for bad in ({"exact_text": ""}, {"source_version_id": 999999}, {"due_basis": "none"}, {"request_id": 1},
                {"kind": "factual_finding"}, {"changes": {"term_id": 999999}}):
        add(r, 400, **bad)
    assert not CourtDetermination.objects.filter(application=None).exists() and not OrderTerm.objects.exists()


def test_it_can_be_changed_done_replaced_and_removed(r):  # noqa: F811
    old, new = add(r), add(r, source_paragraph="3")
    path = f"order-terms/{old['id']}"
    call(r, "patch", path, {"summary": "List the witnesses"}, 200)
    call(r, "patch", path, {"kind": "legal_ruling"}, 400)
    call(r, "patch", path, {"status": "complied", "done_on": timezone.localdate().isoformat()}, 200)
    assert row(r, old["id"])["state"] == "done"
    call(r, "patch", path, {"status": "replaced", "changed_by_id": new["id"]}, 200)
    assert row(r, old["id"])["state"] == "changed"
    assert "changed" in call(r, "patch", f"order-terms/{new['id']}", {"changed_by_id": old["id"]}, 400)["detail"]
    call(r, "delete", f"order-terms/{old['id']}", None, 204)
    assert CourtDetermination.objects.filter(application=None).exists()
    call(r, "delete", f"order-terms/{new['id']}", None, 204)
    assert not CourtDetermination.objects.filter(application=None).exists()  # it held nothing else
    kept = r["term"]()
    call(r, "delete", f"order-terms/{kept.id}", None, 204)  # the same address works for a term of an application
    assert CourtDetermination.objects.filter(id=r["det"].id).exists()


def test_it_can_change_a_term_of_an_application(r):  # noqa: F811
    old = r["term"]()
    new = add(r, changes={"term_id": old.id, "status": "extended"})
    assert row(r, old.id)["changed_by"] == new["id"]
    assert set(live_terms(r["x1"]).values_list("id", flat=True)) == {new["id"]}


def test_its_task_calendar_date_deadline_and_search_result_name_the_order(r):  # noqa: F811
    out = add(r, summary="List the witnesses")
    task = Task.objects.get(id=call(r, "post", f"order-terms/{out['id']}/create-task", {}, 201)["task"]["id"])
    url = f"/c/X1/applications?term={out['id']}"
    assert (task.source_label, task.source_url, task.assignee) == ("Consent order · Term 1", url, "")
    [event] = [e for e in calendar.collect_court_events(r["x1"]) if e.source_kind == "order_deadline"]
    assert "Order: Consent order" in event.description and "Application:" not in event.description
    ahead = court_ahead(r["x1"])["next_deadline"]
    assert (ahead["source"], ahead["id"], ahead["application_id"]) == ("order_term", out["id"], None)
    hits = search_service.search(r["user"], r["x1"], "ZQX-PLAN")["results"]
    assert url in {h["url"] for h in hits} and any(h["title"].startswith("Consent order") for h in hits)


def test_it_can_go_on_the_proof_map(r):  # noqa: F811
    out = add(r, scope="The parties, until trial")
    records = {x["id"]: x for x in call(r, "get", "analysis/court-records", status=200)["rulings"]}
    assert records[out["id"]]["application_id"] is None and not records[out["id"]]["missing"]
    assert "Made without an application" in records[out["id"]]["context"]
    call(r, "post", "analysis/ruling-links", {"term_id": out["id"], "target": {"kind": "claim", "id": r["a1"].id}}, 201)
    node = next(n for n in call(r, "get", "analysis/proof?claim=A1", status=200)["nodes"] if n["kind"] == "ruling")
    assert node["href"].endswith(f"/applications?term={out['id']}")


def test_a_hidden_order_leaves_nothing_behind(r):  # noqa: F811
    out = add(r, source_version_id=r["secret"].id, make_task=True)
    kept = add(r)
    before = scoped_tasks(r["x1"]).count()
    hide(r)
    body = listed(r)
    assert [x["id"] for x in body["requirements"]] == [kept["id"]] and "ZQX-SECRET" not in str(body)
    assert body["counts"]["open"] == 1 and len([x for x in body["results"] if not x["application"]]) == 1
    assert scoped_tasks(r["x1"]).count() == before - 1
    assert [e.source_id for e in calendar.collect_court_events(r["x1"]) if e.source_kind == "order_deadline"] == [kept["id"]]
    call(r, "patch", f"order-terms/{out['id']}", {"summary": "x"}, 404)
    call(r, "post", f"order-terms/{out['id']}/create-task", {}, 404)
    call(r, "post", f"order-results/{out['determination_id']}/terms", {"exact_text": WORDS}, 404)
    assert "ZQX-SECRET" not in str(search_service.search(r["user"], r["x1"], "ZQX-PLAN"))


def test_another_case_never_sees_it(r):  # noqa: F811
    out = add(r)
    assert not live_terms(r["x2"]).exists() and not listed(r, "X2")["requirements"]
    call(r, "patch", f"order-terms/{out['id']}", {"summary": "x"}, 404, code="X2")


def test_a_result_has_an_application_or_a_case_never_both_or_neither(r):  # noqa: F811
    for bad in ({}, {"application": r["app"], "proceeding": r["x1"]}):
        with pytest.raises(IntegrityError), transaction.atomic():
            CourtDetermination.objects.create(created_by=r["user"], **bad)


def test_erasing_the_case_takes_it_too(r):  # noqa: F811
    add(r)
    other = Application.objects.create(proceeding=r["x2"], title="Other case", created_by=r["user"])
    CourtDetermination.objects.create(application=other, created_by=r["user"])
    case_trash.trash(r["x1"], reason="", user=r["user"])
    counts = case_trash.preview(case_trash.trashed_case("X1"))["counts"]
    assert sum(n for name, n in counts.items() if "determination" in name) == 2  # the application's and the direct one
