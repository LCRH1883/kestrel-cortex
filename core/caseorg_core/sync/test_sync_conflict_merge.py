"""Merging a record changed in two places, detail by detail, and keeping both versions. Synthetic data only."""

from datetime import date

import pytest
from django.apps import apps
from django.db import models

from caseorg_core.chronology.models import Event, EventAccount, EventLink
from caseorg_core.citations.models import SourceComment
from caseorg_core.sync import conflict_choices, conflict_merge, hooks, rows, serializer
from caseorg_core.sync.conflicts import describe as conflict_describe
from caseorg_core.sync.identity import uuid_for
from caseorg_core.sync.models import SyncCasePolicy, SyncConflict
from caseorg_core.tasks.models import Task

from .test_sync_conflict_choices import APPLY, BOTH, KEEP, MERGE, _allowed, _reason, _resolve, _shown
from .test_sync_multi_replica import DESK_A, DESK_B, Desk, _case, _change, staff  # noqa: F401

pytestmark = pytest.mark.django_db


def _task(staff, desktop, server, code="CM", **made):  # noqa: F811
    """A task whose two copies were changed since the desktops last synced. Returns (task, both desktops)."""
    desks = Desk(staff, DESK_A, "Laptop"), Desk(staff, DESK_B, "Other")
    task = Task.objects.create(proceeding=_case(code), title="Original", created_by=staff.user, **made)
    cursor = serializer.latest_cursor()
    for desk in desks:
        desk.pulled = cursor
    sent = _change(task, **desktop)
    Task.objects.filter(pk=task.pk).update(**server)
    desks[0].push([sent], cursor=cursor)
    return task, desks


def _event(staff, **server):  # noqa: F811
    desk = Desk(staff, DESK_A, "Laptop")
    event = Event.objects.create(description="Site manager told the contractor to pause work", precision="day",
                                 date_start=date(2024, 5, 8), created_by=staff.user)
    EventLink.objects.create(event=event, proceeding=_case("CM"))
    cursor = serializer.latest_cursor()
    sent = _change(event, time="09:30:00", timezone="America/Vancouver", description="Told to stop work")
    Event.objects.filter(pk=event.pk).update(**server)
    desk.push([sent], cursor=cursor)
    return event


def _fields_in(q) -> set:
    out = set()
    for child in q.children:
        out |= _fields_in(child) if isinstance(child, models.Q) else {child[0].split("__")[0]}
    return out


def _faults(model) -> list[str]:
    """What is wrong with the parts an app registered for ``model``."""
    found = conflict_merge.parts(model)
    names = [f for _, fields in found for f in fields]
    out = [f"{name} is not a field that syncs" for name in set(names) - {f.name for f in rows.synced_fields(model)}]
    out += [f"{name} is in two parts" for name in set(names) if names.count(name) > 1]
    out += [f"{name} names no field" for name, fields in found if not fields]
    for rule in model._meta.constraints:
        if isinstance(rule, models.CheckConstraint) and not any(
                _fields_in(rule.condition) <= set(fields) for _, fields in found):
            out.append(f"{rule.name} spans details")
    return out


def test_every_database_rule_of_a_registered_record_falls_inside_one_part():
    registered = hooks.mergeable_models()
    assert {Task, SourceComment, Event, EventAccount} <= set(registered)
    assert {m._meta.label: found for m in registered if (found := _faults(m))} == {}
    assert conflict_merge.merge_problem(apps.get_model("documents.Blob"), {}, {}) == conflict_merge.NOT_SPLIT


def test_a_wrong_registration_is_found(monkeypatch):
    monkeypatch.setattr(hooks, "_MERGE_PARTS", {})
    hooks.register_merge_parts(Task, (("Status", ("status", "no_such_field")), ("Again", ("status",))))
    faults = _faults(Task)
    assert "no_such_field is not a field that syncs" in faults and "status is in two parts" in faults
    hooks.register_merge_parts(Event)
    assert any("spans details" in fault for fault in _faults(Event))


def test_a_merge_takes_each_detail_from_the_chosen_copy_and_reaches_every_desktop(staff):  # noqa: F811
    task, desks = _task(staff, {"title": "Desktop title", "description": "Desktop text", "priority": "high"},
                        {"title": "Server title", "description": "Server text"})
    row = _shown(staff)
    assert _allowed(row) == {KEEP, APPLY, MERGE, BOTH}
    assert row["merge_details"] == [
        {"key": "title", "label": "Title", "server": "Server title", "desktop": "Desktop title"},
        {"key": "description", "label": "Description", "server": "Server text", "desktop": "Desktop text"},
        {"key": "priority", "label": "Priority", "server": "Normal", "desktop": "High"}]
    for picks in (None, {}, {"title": "desktop"}, {"title": "desktop", "description": "mine", "priority": "server"},
                  {"title": "desktop", "description": "server", "priority": "server", "status": "desktop"}):
        assert _resolve(staff, row, MERGE, picks=picks).status_code == 400
    before = task.updated_at
    done = _resolve(staff, row, MERGE, picks={"title": "desktop", "description": "server", "priority": "desktop"})
    assert done.status_code == 200 and done.json()["status"] == "merge"
    task.refresh_from_db()
    assert (task.title, task.description, task.priority) == ("Desktop title", "Server text", "high")
    assert task.updated_at > before and Task.objects.count() == 1
    for desk in desks:  # the one that sent its version too
        change = [c for c in desk.pull() if c["model"] == "tasks.Task"][-1]
        assert (change["fields"]["title"], change["fields"]["description"]) == ("Desktop title", "Server text")


def test_all_from_one_copy_is_not_called_a_merge(staff):  # noqa: F811
    task, _ = _task(staff, {"title": "Desktop", "description": "Desktop"}, {"title": "Server", "description": "Server"})
    row = _shown(staff)
    done = _resolve(staff, row, MERGE, picks={"title": "server", "description": "server"})
    assert done.json()["status"] == "keep_server"
    task.refresh_from_db()
    assert task.title == "Server"


def test_a_status_moves_with_when_and_why(staff):  # noqa: F811
    task, _ = _task(staff, {"status": "done", "completed_at": "2026-12-01T10:00:00+00:00", "title": "Desktop"},
                    {"status": "not_pursued", "rationale": "Settled", "title": "Server"})
    row = _shown(staff)
    assert [d["key"] for d in row["merge_details"]] == ["status", "title"]
    assert "Done" in row["merge_details"][0]["desktop"] and "Settled" in row["merge_details"][0]["server"]
    assert _resolve(staff, row, MERGE, picks={"status": "desktop", "title": "server"}).status_code == 200
    task.refresh_from_db()
    assert (task.status, task.rationale, task.title) == ("done", "", "Server") and task.completed_at is not None


def test_a_date_moves_whole_and_an_event_is_never_kept_twice(staff):  # noqa: F811
    event = _event(staff, precision="month", date_start=date(2024, 5, 1), description="Told to pause work")
    row = _shown(staff)
    assert _allowed(row) == {KEEP, APPLY, MERGE} and "in the chronology twice" in _reason(row, BOTH)
    when = row["merge_details"][0]
    assert when["label"] == "Date and time" and when["server"] == "May 2024"
    assert when["desktop"] == "May 8, 2024, 09:30 (America/Vancouver)"
    assert _resolve(staff, row, BOTH).status_code == 400 and Event.objects.count() == 1
    assert _resolve(staff, row, MERGE, picks={"precision": "desktop", "description": "server"}).status_code == 200
    event.refresh_from_db()
    assert (event.date_label, event.description) == ("May 8, 2024, 09:30 (America/Vancouver)", "Told to pause work")


@pytest.mark.parametrize("side", ["server", "desktop"])
@pytest.mark.parametrize("choice", [MERGE, BOTH])
def test_refused_when_either_copy_changed_while_deciding(staff, choice, side):  # noqa: F811
    task, desks = _task(staff, {"title": "Desktop", "description": "Desktop"}, {"title": "Server"})
    row = _shown(staff)
    if side == "server":
        Task.objects.filter(pk=task.pk).update(title="Changed again")
    else:
        desks[0].push([_change(task, title="Desktop again", description="Desktop")])
    refused = _resolve(staff, row, choice, picks={"title": "desktop", "description": "server"})
    assert refused.status_code == 409 and "Look again" in refused.json()["detail"]
    assert Task.objects.count() == 1 and SyncConflict.objects.get().status == "pending"


def test_a_frozen_record_and_one_deleted_meanwhile_cannot_be_merged(staff, monkeypatch):  # noqa: F811
    task, _ = _task(staff, {"title": "Desktop", "description": "Desktop"}, {"title": "Server"})
    row = _shown(staff)
    picks = {"title": "desktop", "description": "server"}

    class Frozen:
        requires_snapshot = staticmethod(lambda fields: True)

    with monkeypatch.context() as patched:
        patched.setattr(hooks, "snapshot_handler", lambda model: Frozen)
        frozen = _shown(staff)
        assert _allowed(frozen) == {KEEP} and "frozen" in _reason(frozen, MERGE) and "frozen" in _reason(frozen, BOTH)
        assert _resolve(staff, frozen, MERGE, picks=picks).status_code == 400
        assert _resolve(staff, frozen, BOTH).status_code == 400
    task.delete()
    assert _resolve(staff, row, MERGE, picks=picks).status_code == 409
    gone = _shown(staff)
    assert _resolve(staff, gone, MERGE, picks=picks).status_code == 400
    assert _resolve(staff, gone, BOTH).status_code == 400 and not Task.objects.exists()


def test_a_hidden_record_is_not_merged_or_copied(staff):  # noqa: F811
    task, _ = _task(staff, {"title": "Desktop", "description": "Desktop"}, {"title": "Server"})
    SyncCasePolicy.objects.create(proceeding_uuid=uuid_for(task.proceeding), keep_local_only=True)
    row = _shown(staff)
    assert _allowed(row) == {KEEP} and row["merge_details"] == []
    assert _resolve(staff, row, BOTH).status_code == 400
    assert _resolve(staff, row, MERGE, picks={"title": "desktop", "description": "server"}).status_code == 400


def test_keeping_both_makes_a_second_record_of_its_own(staff):  # noqa: F811
    task, desks = _task(staff, {"title": "Desktop title"}, {"title": "Server title"}, gap_type="unknown_date",
                        gap_key="event:1:unknown_date", target_kind="event", target_id=1)
    done = _resolve(staff, _shown(staff), BOTH)
    assert done.status_code == 200 and done.json()["status"] == "keep_both", done.content
    task.refresh_from_db()
    copy = Task.objects.exclude(pk=task.pk).get()
    assert (task.title, copy.title) == ("Server title", "Desktop title")
    assert uuid_for(copy) != uuid_for(task) and copy.created_by == staff.user
    assert task.gap_key and copy.gap_type == copy.gap_key == "" and copy.target_id is None
    for desk in desks:
        got = {c["uuid"]: c["fields"]["title"] for c in desk.pull() if c["model"] == "tasks.Task"}
        assert got == {str(uuid_for(task)): "Server title", str(uuid_for(copy)): "Desktop title"}


def test_which_kinds_may_be_kept_twice():
    problems = {m: conflict_merge.keep_both_problem(m) for m in (Task, SourceComment, EventAccount, Event)}
    assert [m for m, problem in problems.items() if problem is None] == [Task, SourceComment, EventAccount]
    assert conflict_merge.keep_both_problem(apps.get_model("cases.Party")) == conflict_merge.ONE_RECORD
    assert hooks.keep_both(SourceComment).prepare({"body": "x", "saved_note_id": 4}) == {"body": "x", "saved_note_id": None}
    assert conflict_choices.allowed(conflict_choices.choices("edited_both"), BOTH)


def test_a_conflict_whose_computer_is_gone_offers_no_merge_or_second_copy(staff):  # noqa: F811
    _task(staff, {"title": "Desktop title", "description": "Desktop text"}, {"title": "Server title"})
    SyncConflict.objects.update(device=None)
    row = conflict_describe(SyncConflict.objects.get(), staff.user)
    assert not {MERGE, BOTH} & _allowed(row) and row["merge_details"] == []
