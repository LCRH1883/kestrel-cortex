"""Settings → Sync explains each conflict kind and offers only choices that can work. Synthetic data only."""

import uuid

import pytest

from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.cases.models import Party, ProceedingParty
from caseorg_core.sync import applier, conflicts, serializer
from caseorg_core.sync.models import SyncConflict
from caseorg_core.tasks.models import Task

from .test_sync_multi_replica import DESK_A, Desk, _case, _change, _hub_delete, _new_tasks, _pulled, staff  # noqa: F401

pytestmark = pytest.mark.django_db

URL = "/api/settings/sync/conflicts"


def _listed(staff):  # noqa: F811
    body = staff.get(URL).json()
    return {c["id"]: c for c in body["conflicts"]}


def test_deferred_hub_delete_names_the_local_work_and_waits_for_it(staff):  # noqa: F811
    case = _pulled(lambda: _case("CK1"))
    party = _pulled(lambda: Party.objects.create(name="Synthetic witness", kind="person"))
    offline = ProceedingParty.objects.create(proceeding=case, party=party, role="witness", side="neutral")
    applier.apply_batch([_hub_delete(party)], default_user=staff.user)
    deferred = SyncConflict.objects.get(device=None, op="D")

    shown = _listed(staff)[deferred.pk]
    assert shown["kind"] == "deferred_delete"
    assert shown["changed_fields"] == []  # the internal "depends:" marker is never shown
    assert shown["blocking"] == [{"record": "proceeding party", "case_code": "CK1", "evidence_label": None}]
    assert shown["can_keep_server"] is False and shown["can_apply_desktop"] is False

    refused = staff.post(f"{URL}/{deferred.pk}/resolve", {"choice": "apply_desktop"}, format="json")
    assert refused.status_code == 400 and "server deleted" in refused.json()["detail"]
    waiting = staff.post(f"{URL}/{deferred.pk}/resolve", {"choice": "keep_server"}, format="json")
    assert waiting.status_code == 400 and Party.objects.filter(pk=party.pk).exists()

    offline.delete()  # the user removes the offline work
    shown = _listed(staff)[deferred.pk]
    assert shown["blocking"] == [] and shown["can_keep_server"] is True
    done = staff.post(f"{URL}/{deferred.pk}/resolve", {"choice": "keep_server"}, format="json")
    assert done.status_code == 200 and done.json()["status"] == "keep_server"
    assert not Party.objects.filter(pk=party.pk).exists()
    assert deferred.pk not in _listed(staff)
    event = AuditEvent.objects.get(action=actions.SYNC_CONFLICT_RESOLVED)
    assert event.detail["kind"] == "deferred_delete" and event.detail["choice"] == "keep_server"


def test_pushed_row_pointing_at_a_deleted_record_can_only_be_discarded(staff):  # noqa: F811
    desk = Desk(staff, DESK_A, "Laptop")
    gone = _case("CK2")
    offline, = _new_tasks(gone, staff.user, "Offline", 1)
    gone.delete()  # the hub deletes the case while the desktop works offline
    assert len(desk.push([offline])["conflicts"]) == 1
    conflict = SyncConflict.objects.get(status="pending")

    shown = _listed(staff)[conflict.pk]
    assert shown["kind"] == "missing_target" and shown["device"] == "Laptop"
    assert shown["targets"] == [{"field": "proceeding", "record": "proceeding", "state": "deleted",
                                 "conflict_id": None}]
    assert shown["can_keep_server"] is True and shown["can_apply_desktop"] is False

    refused = staff.post(f"{URL}/{conflict.pk}/resolve", {"choice": "apply_desktop"}, format="json")
    assert refused.status_code == 400 and not Task.objects.filter(title="Offline 0000").exists()
    kept = staff.post(f"{URL}/{conflict.pk}/resolve", {"choice": "keep_server"}, format="json")
    assert kept.status_code == 200 and kept.json()["kind"] == "missing_target"
    assert conflict.pk not in _listed(staff)


def test_ordinary_kinds_keep_both_choices(staff):  # noqa: F811
    desk = Desk(staff, DESK_A, "Laptop")
    case = _case("CK3")
    task = Task.objects.create(proceeding=case, title="Synthetic task", created_by=staff.user)
    cursor = serializer.latest_cursor()  # the desktop has pulled the task
    Task.objects.filter(pk=task.pk).update(title="Server title")
    desk.push([_change(task, title="Desktop title")], cursor=cursor)
    conflict = SyncConflict.objects.get(status="pending")
    shown = _listed(staff)[conflict.pk]
    assert shown["kind"] == "edited_both" and shown["case_code"] == "CK3"
    assert shown["can_keep_server"] and shown["can_apply_desktop"]
    assert shown["changed_fields"] == ["title"]


def test_refresh_hooks_run_before_listing_and_failures_do_not_hide_conflicts(staff, monkeypatch):  # noqa: F811
    calls = []

    def broken():
        calls.append(1)
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(conflicts, "_REFRESH", [broken])
    SyncConflict.objects.create(table_name="tasks_task", model_label="tasks.Task", row_uuid=uuid.uuid4(), op="U",
                                server_fields={"title": "a"}, desktop_fields={"title": "b"}, changed_fields=["title"])
    assert len(_listed(staff)) == 1 and calls == [1]
