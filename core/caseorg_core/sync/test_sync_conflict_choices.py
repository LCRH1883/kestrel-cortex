"""Every kind of sync conflict says which choices are possible and why the others are not, and the desktop's version
is never written over a server row the person was not shown. Synthetic data only. The kinds a product adds (two links
to one passage, a linked review) are in analysis/test_link_duplicates.py and arguments/test_review_sync.py."""

import pytest

from caseorg_core.cases.models import Party, ProceedingParty
from caseorg_core.sync import applier, conflict_choices, serializer
from caseorg_core.sync.identity import uuid_for
from caseorg_core.sync.models import SyncCasePolicy, SyncConflict
from caseorg_core.tasks.models import Task

from .test_sync_multi_replica import DESK_A, Desk, _case, _change, _hub_delete, _new_tasks, _pulled, staff  # noqa: F401

pytestmark = pytest.mark.django_db
URL = "/api/settings/sync/conflicts"
KEEP, APPLY, MERGE, BOTH = "keep_server", "apply_desktop", "merge", "keep_both"


def _shown(staff):  # noqa: F811
    row, = staff.get(URL).json()["conflicts"]
    return row


def _allowed(row) -> set:
    """The possible choices; checks that each of the others gives a plain reason."""
    for option in row["choices"]:
        assert option["allowed"] == (option["reason"] == "") == (option["choice"] is not None), option
    assert {o["key"] for o in row["choices"]} == {KEEP, APPLY, MERGE, BOTH}
    assert row["can_keep_server"] == (KEEP in {o["key"] for o in row["choices"] if o["allowed"]})
    return {o["key"] for o in row["choices"] if o["allowed"]}


def _reason(row, key) -> str:
    return next(o["reason"] for o in row["choices"] if o["key"] == key)


def _resolve(staff, row, choice, **extra):  # noqa: F811
    return staff.post(f"{URL}/{row['id']}/resolve", {"choice": choice, "shown_token": row["shown_token"], **extra},
                      format="json")


def _edited_both(staff, code="CH", op="U"):  # noqa: F811
    """A task changed on the server and changed (or deleted) on the desktop since it last synced."""
    desk = Desk(staff, DESK_A, "Laptop")
    task = Task.objects.create(proceeding=_case(code), title="Original", created_by=staff.user)
    cursor = serializer.latest_cursor()
    Task.objects.filter(pk=task.pk).update(title="Server title")
    desk.push([_change(task, op, title="Desktop title") if op == "U" else _change(task, "D")], cursor=cursor)
    return task


# --------------------------------------------------------------------------- one test for each kind


def test_changed_in_two_places(staff):  # noqa: F811
    _edited_both(staff)
    row = _shown(staff)
    assert row["kind"] == "edited_both" and _allowed(row) == {KEEP, APPLY, BOTH}
    assert "Only one detail" in _reason(row, MERGE) and row["merge_details"] == []


def test_deleted_on_the_server_changed_on_the_desktop(staff):  # noqa: F811
    desk = Desk(staff, DESK_A, "Laptop")
    task = Task.objects.create(proceeding=_case("CH"), title="Original", created_by=staff.user)
    change = _change(task, title="Desktop title")
    task.delete()
    desk.push([change])
    row = _shown(staff)
    assert row["kind"] == "deleted_on_server" and _allowed(row) == {KEEP, APPLY}
    assert "nothing to combine" in _reason(row, MERGE) and "not two" in _reason(row, BOTH)
    assert _resolve(staff, row, APPLY).status_code == 200
    assert Task.objects.get().title == "Desktop title"


def test_deleted_on_the_desktop_changed_on_the_server(staff):  # noqa: F811
    task = _edited_both(staff, op="D")
    row = _shown(staff)
    assert row["kind"] == "deleted_on_desktop" and _allowed(row) == {KEEP, APPLY}
    task.delete()  # the server deletes it as well
    row = _shown(staff)
    assert row["server_gone"] and _allowed(row) == {KEEP} and "deleted it too" in _reason(row, APPLY)
    assert _resolve(staff, row, KEEP).status_code == 200


def test_a_delete_that_would_break_other_work_says_so_instead_of_failing(staff):  # noqa: F811
    desk = Desk(staff, DESK_A, "Laptop")
    party = Party.objects.create(name="Synthetic witness", kind="person")
    cursor = serializer.latest_cursor()
    Party.objects.filter(pk=party.pk).update(name="Renamed on the server")
    desk.push([_change(party, "D")], cursor=cursor)
    ProceedingParty.objects.create(proceeding=_case("CH"), party=party, role="witness", side="neutral")
    row = _shown(staff)
    assert _allowed(row) == {KEEP} and "still use this item" in _reason(row, APPLY)
    assert _resolve(staff, row, APPLY).status_code == 400 and Party.objects.filter(pk=party.pk).exists()


def test_its_parent_record_is_missing(staff):  # noqa: F811
    desk = Desk(staff, DESK_A, "Laptop")
    gone = _case("CH")
    offline, = _new_tasks(gone, staff.user, "Offline", 1)
    gone.delete()
    desk.push([offline])
    row = _shown(staff)
    assert row["kind"] == "missing_target" and _allowed(row) == {KEEP}
    assert "not on the server" in _reason(row, APPLY) and "nothing to attach it to" in _reason(row, MERGE)


def test_a_delete_that_waits_for_work_on_this_computer(staff):  # noqa: F811
    case = _pulled(lambda: _case("CH"))
    party = _pulled(lambda: Party.objects.create(name="Synthetic witness", kind="person"))
    offline = ProceedingParty.objects.create(proceeding=case, party=party, role="witness", side="neutral")
    applier.apply_batch([_hub_delete(party)], default_user=staff.user)
    row = _shown(staff)
    assert row["kind"] == "deferred_delete" and _allowed(row) == set()
    assert "First remove" in _reason(row, KEEP) and "out of step" in _reason(row, APPLY)
    offline.delete()
    assert _allowed(_shown(staff)) == {KEEP}


@pytest.mark.parametrize("kind", ["waiting_parent", "waiting_link"])
def test_a_record_waiting_for_another_finishes_by_itself(kind):
    options = conflict_choices.choices(kind)
    assert len(options) == 4 and all(not o["allowed"] and "by itself" in o["reason"] for o in options)


def test_two_decisions_on_one_link_and_two_links():
    linked = conflict_choices.choices("linked_review", linked={"token": "t"}, linked_required=True)
    assert {o["key"] for o in linked if o["allowed"]} == {KEEP, APPLY}
    assert "nobody's decision" in next(o["reason"] for o in linked if o["key"] == MERGE)
    pair = conflict_choices.choices("duplicate_link", linked={"merge_problem": None}, linked_required=True)
    assert [(o["key"], o["choice"]) for o in pair] == [(MERGE, APPLY), (BOTH, KEEP)]
    cited = conflict_choices.choices("duplicate_link", linked={"merge_problem": "A frozen export cites the newer link."},
                                     linked_required=True)
    assert [(o["allowed"], o["reason"]) for o in cited] == [(False, "A frozen export cites the newer link."), (True, "")]
    unseen = conflict_choices.choices("duplicate_link", withheld=True, linked_required=True)
    assert not any(o["allowed"] for o in unseen)


def test_a_record_you_may_not_see_or_a_finished_review(staff):  # noqa: F811
    task = _edited_both(staff)
    SyncCasePolicy.objects.create(proceeding_uuid=uuid_for(task.proceeding), keep_local_only=True)
    row = _shown(staff)
    assert row["withheld"] and _allowed(row) == {KEEP} and "cannot see" in _reason(row, APPLY)
    for hidden in ("Server title", "Desktop title", "CH", row["shown_token"] or "Original"):
        assert hidden not in str({k: v for k, v in row.items() if k != "choices"})
    assert _resolve(staff, row, APPLY).status_code == 400
    assert _resolve(staff, row, KEEP).status_code == 200
    done, = staff.get(f"{URL}?resolved=1").json()["resolved"]
    assert "title" not in str(done["server_fields"]) and done["choices"] == []
    finished = conflict_choices.choices("edited_both", protected=True)
    assert [o["key"] for o in finished if o["allowed"]] == [KEEP] and "finished review" in finished[1]["reason"]


# --------------------------------------------------------------------------- the server's row changed meanwhile


def test_the_desktop_version_is_refused_when_the_server_row_changed_since_it_was_shown(staff):  # noqa: F811
    task = _edited_both(staff)
    row = _shown(staff)
    Task.objects.filter(pk=task.pk).update(title="Changed again on the server")
    refused = _resolve(staff, row, APPLY)
    assert refused.status_code == 409 and "copies changed. Look again" in refused.json()["detail"]
    task.refresh_from_db()
    assert task.title == "Changed again on the server" and SyncConflict.objects.get().status == "pending"

    again = _shown(staff)  # the list now shows the newer row, and choosing works
    assert again["server_fields"]["title"] == "Changed again on the server" and again["changed_fields"] == ["title"]
    assert _resolve(staff, again, APPLY).status_code == 200
    task.refresh_from_db()
    assert task.title == "Desktop title"
    assert SyncConflict.objects.get().server_fields["title"] == "Changed again on the server"  # what was replaced


def test_without_a_token_the_row_must_still_be_the_one_stored(staff):  # noqa: F811
    task = _edited_both(staff)
    row = {**_shown(staff), "shown_token": None}
    Task.objects.filter(pk=task.pk).update(title="Changed again on the server")
    assert _resolve(staff, row, APPLY).status_code == 409
    Task.objects.filter(pk=task.pk).update(title="Server title")
    assert _resolve(staff, row, APPLY).status_code == 200


def test_a_delete_is_refused_when_the_server_row_changed_and_keeping_never_is(staff):  # noqa: F811
    task = _edited_both(staff, op="D")
    row = _shown(staff)
    Task.objects.filter(pk=task.pk).update(title="Changed again on the server")
    assert _resolve(staff, row, APPLY).status_code == 409 and Task.objects.filter(pk=task.pk).exists()
    assert _resolve(staff, row, KEEP).status_code == 200


def test_a_row_deleted_meanwhile_is_shown_as_deleted(staff):  # noqa: F811
    task = _edited_both(staff)
    row = _shown(staff)
    task.delete()
    assert _resolve(staff, row, APPLY).status_code == 409 and not Task.objects.exists()
    again = _shown(staff)
    assert again["kind"] == "deleted_on_server" and again["server_fields"] == {}
    assert _resolve(staff, again, APPLY).status_code == 200 and Task.objects.get().title == "Desktop title"
