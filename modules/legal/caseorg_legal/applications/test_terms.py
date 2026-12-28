"""Adding, changing and removing what an order requires, and a later order taking an earlier one's place."""

from datetime import timedelta

import pytest
from django.utils import timezone

from caseorg_core.tasks.models import Task
from caseorg_legal.analysis.models import RulingLink
from caseorg_legal.analysis.test_court import _order, call
from caseorg_legal.analysis.test_proof import w  # noqa: F401  (a fixture)

from .models import Application, CourtDetermination, OrderTerm
from .requirements import LOOP, live_terms
from .test_requirements import hide, listed, r  # noqa: F401  (r is the fixture)

pytestmark = pytest.mark.django_db
TODAY = timezone.localdate


def add(r, status=201, /, det=None, **body):  # noqa: F811
    return call(r, "post", f"applications/{r['app'].id}/determinations/{(det or r['det']).id}/terms", {
        "exact_text": "The defendant shall deliver the photographs", "source_version_id": r["order"].id, "source_page": 2,
        "source_paragraph": "4", "party_bound_id": r["northgate"].id, "due_basis": "none", **body}, status)


def patch(r, term_id, status=200, /, **body):  # noqa: F811
    return call(r, "patch", f"applications/{r['app'].id}/terms/{term_id}", body, status)


def row(r, term_id):  # noqa: F811
    return next(x for x in listed(r)["requirements"] if x["id"] == term_id)


def live(r):  # noqa: F811
    return set(live_terms(r["x1"]).values_list("id", flat=True))


# ------------------------------------------------------------------ adding


def test_a_requirement_can_be_added_to_a_recorded_result(r):  # noqa: F811
    first = r["term"]()
    due, start = TODAY() + timedelta(days=14), TODAY() - timedelta(days=7)
    out = add(r, summary="Hand over the photographs", due_date=due.isoformat(), due_basis="worked_out", make_task=True,
              due_counted_from=start.isoformat(), due_basis_note="21 days after the order was served")
    shown = row(r, out["id"])
    assert out["term_number"] == first.term_number + 1
    assert shown["summary"] == "Hand over the photographs" and shown["state"] == "open"
    assert (shown["due_date"], shown["due_basis"], shown["due_counted_from"], shown["due_basis_note"]) == (
        due.isoformat(), "worked_out", start.isoformat(), "21 days after the order was served")
    assert shown["place"]["page"] == 2 and shown["place"]["version_id"] == r["order"].id
    assert shown["task"]["id"] == Task.objects.get().id
    [result] = listed(r)["results"]
    assert result["id"] == r["det"].id and result["written"] is False


def test_a_written_order_needs_its_place_and_a_note_does_not(r):  # noqa: F811
    nowhere = {"source_version_id": None, "source_page": None, "source_paragraph": ""}
    add(r, **nowhere)  # the fixture's result is a provisional note
    entered = CourtDetermination.objects.create(application=r["app"], source_quality="entered_order", created_by=r["user"])
    assert "Choose the order" in add(r, 400, det=entered, **nowhere)["detail"]
    add(r, 400, det=entered, source_page=None, source_paragraph="")
    add(r, det=entered)


def test_it_is_added_only_to_a_result_this_case_may_read(r):  # noqa: F811
    result = CourtDetermination.objects.create(application=r["app"], order_family=r["secret"].family, created_by=r["user"])
    other_app = Application.objects.create(proceeding=r["x2"], title="Other case", created_by=r["user"])
    other = CourtDetermination.objects.create(application=other_app, created_by=r["user"])
    hide(r)
    add(r, 404, det=result)
    add(r, 404, det=other)
    add(r, 400, source_version_id=r["secret"].id)
    assert not OrderTerm.objects.exists()


# ------------------------------------------------------------------ the date


@pytest.mark.parametrize("body", [
    {"due_basis": "court"},
    {"due_basis": "none", "due_date": "2026-12-01"},
    {"due_basis": "worked_out", "due_date": "2026-12-01"},
    {"due_basis": "worked_out", "due_date": "2026-12-01", "due_counted_from": "2026-11-01"},
    {"due_basis": "worked_out", "due_counted_from": "2026-11-01", "due_basis_note": "30 days"},
    {"due_basis": "court", "due_date": "2026-12-01", "due_basis_note": "30 days"},
    {"due_basis": "agreed", "due_date": "2026-12-01"},
    {"due_basis": "guess", "due_date": "2026-12-01"},
    {"summary": "x" * 241},
])
def test_a_date_must_say_where_it_comes_from(r, body):  # noqa: F811
    add(r, 400, **body)
    assert not OrderTerm.objects.exists()


def test_the_date_is_checked_together_when_it_is_changed(r):  # noqa: F811
    out = add(r, due_basis="none")
    patch(r, out["id"], 400, due_date="2026-12-01")
    patch(r, out["id"], due_date="2026-12-01", due_basis="court")
    old = r["term"](due_date=TODAY())  # recorded before anyone was asked
    patch(r, old.id, notes="Seen")
    patch(r, old.id, due_date="2026-12-02")
    assert row(r, old.id)["due_basis"] == ""


# ------------------------------------------------------------------ done


def test_done_keeps_its_day_and_opening_it_again_clears_it(r):  # noqa: F811
    term = r["term"](due_date=TODAY() - timedelta(days=3))
    patch(r, term.id, 400, status="complied", done_on=(TODAY() + timedelta(days=1)).isoformat())
    patch(r, term.id, done_on=TODAY().isoformat(), compliance_family_id=r["order"].family_id)
    shown = row(r, term.id)
    assert (shown["state"], shown["done_on"], shown["overdue"]) == ("done", TODAY().isoformat(), False)
    assert shown["proof"]["family_id"] == r["order"].family_id and live(r) == set()
    patch(r, term.id, 400, status="active", done_on=TODAY().isoformat())
    patch(r, term.id, status="active")
    assert row(r, term.id)["done_on"] is None and live(r) == {term.id}


# ------------------------------------------------------------------ a later order


def test_a_later_order_takes_the_place_of_an_earlier_term(r):  # noqa: F811
    old = r["term"](due_date=TODAY() - timedelta(days=30), exact_text="File by November")
    new = add(r, changes={"term_id": old.id, "status": "extended"}, due_basis="court", due_date=TODAY().isoformat())
    shown = row(r, old.id)
    assert (shown["state"], shown["changed_by"], shown["status"], shown["overdue"]) == ("changed", new["id"], "extended", False)
    assert shown["text"] == "File by November" and shown["due_date"] == (TODAY() - timedelta(days=30)).isoformat()
    assert live(r) == {new["id"]} and listed(r)["counts"]["changed"] == 1
    # Its state can't be set apart from the link, and taking the link off makes it count again.
    patch(r, old.id, 400, status="active")
    patch(r, old.id, 400, status="complied")
    patch(r, old.id, changed_by_id=None, status="active")
    assert live(r) == {old.id, new["id"]}


def test_marked_changed_without_saying_which_order_did_it(r):  # noqa: F811
    kept = {r["term"](status=s).id for s in ("extended", "varied")}
    for status in ("replaced", "set_aside"):
        assert row(r, r["term"](status=status).id)["state"] == "changed"
    assert live(r) == kept
    link = r["term"]()
    patch(r, link.id, changed_by_id=min(kept))
    assert row(r, link.id)["status"] == "replaced"
    patch(r, link.id, changed_by_id=None)
    assert row(r, link.id)["status"] == "active"


def test_a_circle_is_refused_and_one_made_by_sync_silences_nobody(r):  # noqa: F811
    a, b, c = (r["term"]() for _ in range(3))
    patch(r, a.id, 400, changed_by_id=a.id)
    patch(r, a.id, changed_by_id=b.id)
    patch(r, b.id, changed_by_id=c.id)
    patch(r, c.id, 400, changed_by_id=a.id)
    assert live(r) == {c.id}
    OrderTerm.objects.filter(id=c.id).update(changed_by=a, status="replaced")
    assert live(r) == {a.id, b.id, c.id}
    assert row(r, a.id)["state"] == "open" and row(r, a.id)["place"]["warning"] == LOOP


def test_a_later_order_that_is_hidden_is_not_named(r):  # noqa: F811
    old, new = r["term"](), r["term"](source_version=r["secret"], source_page=1, exact_text="ZQX-LATER")
    patch(r, old.id, changed_by_id=new.id, status="varied")
    hide(r)
    out = listed(r)
    [shown] = out["requirements"]
    assert (shown["state"], shown["status_label"], shown["changed_by"]) == ("changed", "Varied", None)
    assert "ZQX-LATER" not in str(out) and str(new.id) not in str(shown["changed_by"])
    patch(r, r["term"]().id, 400, changed_by_id=new.id)


def test_a_later_order_must_be_of_this_case(r):  # noqa: F811
    app = Application.objects.create(proceeding=r["x2"], title="Other case", created_by=r["user"])
    other = r["term"](CourtDetermination.objects.create(application=app, created_by=r["user"]), party_bound=None)
    patch(r, r["term"]().id, 400, changed_by_id=other.id)
    add(r, 400, changes={"term_id": other.id})
    assert OrderTerm.objects.count() == 2  # the refused one left nothing behind


# ------------------------------------------------------------------ removing


def test_a_mistake_can_be_removed_unless_something_rests_on_it(r):  # noqa: F811
    path = f"applications/{r['app'].id}/terms/"
    old, new, mapped = r["term"](), r["term"](), r["term"]()
    patch(r, old.id, changed_by_id=new.id)
    RulingLink.objects.create(term=mapped, proposition=r["P5"], created_by=r["user"])
    assert "changed it" in call(r, "delete", f"{path}{new.id}", status=400)["detail"]
    assert "proof map" in call(r, "delete", f"{path}{mapped.id}", status=400)["detail"]
    call(r, "delete", f"{path}{old.id}", status=204)
    call(r, "delete", f"{path}{new.id}", status=204)
    hidden = r["term"](source_version=r["secret"], source_page=1)
    hide(r)
    call(r, "delete", f"{path}{hidden.id}", status=404)
    assert set(OrderTerm.objects.values_list("id", flat=True)) == {mapped.id, hidden.id}


def test_recording_a_result_takes_the_same_fields(r):  # noqa: F811
    paper = _order(r, "Paper order")
    body = {"terms": [{"exact_text": "Pay", "summary": "Pay the costs", "due_basis": "none", "source_version_id": paper.id,
                       "source_page": 1, "trigger_event": "After costs are assessed", "party_bound_id": r["lee"].id}]}
    call(r, "post", f"applications/{r['app'].id}/determinations", body, 201)
    [shown] = listed(r)["requirements"]
    assert (shown["summary"], shown["due_basis"], shown["trigger_event"]) == ("Pay the costs", "none", "After costs are assessed")
    call(r, "post", f"applications/{r['app'].id}/determinations", {"terms": [{"exact_text": "Pay", "due_basis": "court"}]}, 400)
    assert CourtDetermination.objects.count() == 2


# ------------------------------------------------------------------ the task


def task_of(r, term):  # noqa: F811
    return call(r, "post", f"applications/{r['app'].id}/terms/{term.id}/create-task", {}, 201)["task"]


def test_a_task_for_the_other_side_is_to_check_on_them_and_is_nobodys(r):  # noqa: F811
    theirs = task_of(r, r["term"](summary="Hand over the photographs"))
    assert theirs["title"] == "Check that Northgate has done this: Hand over the photographs"
    assert theirs["assignee"] == ""
    ours = task_of(r, r["term"](party_bound=r["lee"], exact_text="File a list"))
    assert ours["assignee"] == "Pat Lee" and "Check that" not in ours["title"] and "File a list" in ours["title"]
    assert task_of(r, r["term"](party_bound=None, due_date=TODAY()))["assignee"] == ""


def test_an_open_task_follows_the_date_unless_someone_moved_it(r):  # noqa: F811
    first, second = (TODAY() + timedelta(days=n) for n in (5, 9))

    def moved(**task):
        term = r["term"](due_date=first)
        pk = task_of(r, term)["id"]
        Task.objects.filter(pk=pk).update(**task)
        patch(r, term.id, due_date=second.isoformat())
        return Task.objects.get(pk=pk).due_date

    assert moved() == second
    assert moved(due_date=TODAY()) == TODAY()
    assert moved(status="done") == first
