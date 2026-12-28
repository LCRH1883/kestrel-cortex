"""Sync with more than two copies: one hub and several desktops that work offline and reconnect repeatedly.

Synthetic data only. One test database plays the hub. Each desktop is a separately paired device with its own
replica id (``HubTransport(replica=...)``) that pushes through the real hub endpoints. What a desktop would
pull is read with ``serializer.export_changes`` for that device, page by page, the way ``client._pull``
advances its cursor. The two-way HTTP version with real desktop databases is
tests/integration/offline_multi_device_sync.py.
"""

import uuid

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.sync import rows, serializer
from caseorg_core.sync.identity import uuid_for
from caseorg_core.sync.models import SyncChange, SyncConflict, SyncDevice
from caseorg_core.sync.s3_testing import HubTransport
from caseorg_core.tasks.models import Task

pytestmark = pytest.mark.django_db

HUB_URL = "https://hub.example"
V1 = "/api/sync/v1"
DESK_A = uuid.UUID("01890a5d-ac96-774b-bcce-b302099a8a01")
DESK_B = uuid.UUID("01890a5d-ac96-774b-bcce-b302099a8b02")
DESK_C = uuid.UUID("01890a5d-ac96-774b-bcce-b302099a8c03")
PAGE = 200  # client.PUSH_BATCH and the default pull page


@pytest.fixture
def staff():
    user = get_user_model().objects.create_superuser("multi-owner", password="a-long-test-password")
    api = APIClient()
    api.force_authenticate(user)
    api.user = user
    return api


class Desk:
    """One paired desktop, seen from the hub: its token, replica id and two cursors."""

    def __init__(self, staff, replica, name):
        code = staff.post("/api/settings/sync/pairing-codes", {"device_name": name}, format="json").json()["code"]
        self.transport = HubTransport(replica=replica)
        status, body = self.transport.request_json("POST", f"{HUB_URL}{V1}/pair", body={
            "pairing_code": code, "replica_uuid": str(replica), "device_name": name})
        assert status == 201, body
        self.token, self.replica, self.name = body["device_token"], replica, name
        self.device = SyncDevice.objects.get(replica_uuid=replica)
        self.pulled = serializer.latest_cursor()  # paired after a full first pull

    def push(self, changes, cursor=None):
        seen = self.pulled if cursor is None else cursor
        status, body = self.transport.request_json("POST", f"{HUB_URL}{V1}/push", token=self.token,
                                                   body={"last_pulled_cursor": seen, "changes": changes})
        assert status == 200, body
        return body

    def pull(self, *, limit=PAGE, lose_every=0):
        """Every change after ``self.pulled``, page by page. ``lose_every``: drop each nth reply before use."""
        received, pages = [], 0
        while True:
            batch = serializer.export_changes(self.device, since=self.pulled, limit=limit)
            pages += 1
            if lose_every and pages % lose_every == 0:
                continue  # the reply never arrived: the cursor stays and the same page is asked for again
            received += batch["changes"]
            assert batch["next_cursor"] >= self.pulled
            self.pulled = batch["next_cursor"]
            if not batch["has_more"]:
                return received


def _case(code):
    return Proceeding.objects.create(code=code, court_file_number=f"F-{code}", court="Test court", title=code)


def _change(obj, op="U", **fields):
    model = type(obj)
    out = {"seq": 1, "op": op, "table": model._meta.db_table, "model": model._meta.label, "uuid": str(uuid_for(obj))}
    if op != "D":
        out["fields"] = {**rows.encode_row(obj, rows.UuidCache()), **fields}
    return out


def _new_tasks(proceeding, user, prefix, count):
    """``count`` task inserts made offline on a desktop, each with its own new sync id."""
    template = Task.objects.create(proceeding=proceeding, title="template", created_by=user)
    base = _change(template)
    template.delete()
    return [{**base, "seq": n + 1, "uuid": str(uuid.uuid4()),
             "fields": {**base["fields"], "title": f"{prefix} {n:04d}"}} for n in range(count)]


def _pages(changes, size=PAGE):
    return [changes[i:i + size] for i in range(0, len(changes), size)]


def _task_uuids(changes):
    return [c["uuid"] for c in changes if c["model"] == "tasks.Task" and c["op"] == "U"]


def test_hub_relays_each_desktop_to_the_others_and_never_echoes(staff):
    case = _case("MR1")
    a, b, c = (Desk(staff, r, n) for r, n in ((DESK_A, "A"), (DESK_B, "B"), (DESK_C, "C")))
    from_a, from_b = _new_tasks(case, staff.user, "A", 3), _new_tasks(case, staff.user, "B", 2)
    assert a.push(from_a)["applied"] == 3 and b.push(from_b)["applied"] == 2
    ids_a, ids_b = {x["uuid"] for x in from_a}, {x["uuid"] for x in from_b}
    assert set(_task_uuids(a.pull())) == ids_b
    assert set(_task_uuids(b.pull())) == ids_a
    assert set(_task_uuids(c.pull())) == ids_a | ids_b
    for desk in (a, b, c):  # a second reconnection has nothing left to deliver
        assert _task_uuids(desk.pull()) == []


@pytest.mark.parametrize("first", ["A", "B"])
def test_two_offline_edits_conflict_in_either_order_and_resolution_reaches_both(staff, first):
    task = Task.objects.create(proceeding=_case("MR2"), title="Original", created_by=staff.user)
    desks = {"A": Desk(staff, DESK_A, "A"), "B": Desk(staff, DESK_B, "B")}
    offline = {name: _change(task, title=f"Edited offline on {name}") for name in desks}
    second = "B" if first == "A" else "A"

    # Both were offline from the same cursor. The first to reconnect is applied; the second is a conflict.
    assert desks[first].push([offline[first]])["applied"] == 1
    body = desks[second].push([offline[second]])
    assert body["applied"] == 0 and len(body["conflicts"]) == 1, body
    task.refresh_from_db()
    assert task.title == f"Edited offline on {first}"

    # Reconnecting again in both orders, before either pulled, never overwrites and never adds a conflict.
    for _ in range(2):
        assert desks[first].push([offline[first]])["conflicts"] == []
        assert len(desks[second].push([offline[second]])["conflicts"]) == 1
    task.refresh_from_db()
    assert task.title == f"Edited offline on {first}"
    conflict = SyncConflict.objects.get()
    assert conflict.status == "pending" and conflict.device.replica_uuid == desks[second].replica
    assert conflict.server_fields["title"] == f"Edited offline on {first}"
    assert conflict.desktop_fields["title"] == f"Edited offline on {second}"

    # The second desktop sees the first one's value until someone decides.
    assert [c["fields"]["title"] for c in desks[second].pull() if c["model"] == "tasks.Task"] == [
        f"Edited offline on {first}"]
    desks[first].pull()

    resolved = staff.post(f"/api/settings/sync/conflicts/{conflict.pk}/resolve", {"choice": "apply_desktop"},
                          format="json")
    assert resolved.status_code == 200, resolved.content
    task.refresh_from_db()
    assert task.title == f"Edited offline on {second}"
    for desk in desks.values():
        titles = [c["fields"]["title"] for c in desk.pull() if c["model"] == "tasks.Task"]
        assert titles == [f"Edited offline on {second}"], (desk.name, titles)
    # A late resend from the losing desktop, now up to date, is an ordinary edit, not a new conflict.
    assert desks[first].push([offline[first]])["applied"] == 1
    assert SyncConflict.objects.filter(status="pending").count() == 0


def test_many_offline_rows_from_two_desktops_survive_lost_replies_and_interrupted_pages(staff):
    case = _case("MR3")
    a, b, c = (Desk(staff, r, n) for r, n in ((DESK_A, "A"), (DESK_B, "B"), (DESK_C, "C")))
    from_a, from_b = _new_tasks(case, staff.user, "A", 640), _new_tasks(case, staff.user, "B", 560)
    pages_a, pages_b = _pages(from_a), _pages(from_b)
    hub_rows = []

    # Several reconnection cycles. Every page is sent, its reply is lost, and it is sent again.
    # The hub keeps working between cycles. Desktop C reconnects mid-way with lost pull replies.
    seen_by_c = []
    for cycle in range(max(len(pages_a), len(pages_b))):
        for desk, pages in ((a, pages_a), (b, pages_b)):
            if cycle < len(pages):
                first = desk.push(pages[cycle])
                again = desk.push(pages[cycle])
                assert first["applied"] == len(pages[cycle]) and not first["conflicts"], first
                assert again["applied"] == len(pages[cycle]) and not again["conflicts"] and not again["errors"]
        hub_rows.append(str(uuid_for(Task.objects.create(proceeding=case, title=f"Hub {cycle}",
                                                         created_by=staff.user))))
        if cycle == 1:
            seen_by_c += c.pull(limit=97, lose_every=3)

    ids_a, ids_b = [x["uuid"] for x in from_a], [x["uuid"] for x in from_b]
    assert Task.objects.filter(proceeding=case).count() == len(ids_a) + len(ids_b) + len(hub_rows)
    for desk, expected in ((a, set(ids_b) | set(hub_rows)), (b, set(ids_a) | set(hub_rows))):
        got = _task_uuids(desk.pull(limit=113, lose_every=2))
        assert len(got) == len(set(got)) and set(got) == expected, desk.name
    seen_by_c += c.pull(limit=89, lose_every=4)
    got = _task_uuids(seen_by_c)
    assert len(got) == len(set(got)) and set(got) == set(ids_a) | set(ids_b) | set(hub_rows)

    # One SyncChange per inserted row on the hub: replays wrote nothing twice.
    inserted = SyncChange.objects.filter(table_name=Task._meta.db_table, row_uuid__in=ids_a + ids_b)
    assert inserted.count() == len(ids_a) + len(ids_b)


def test_same_new_row_from_two_desktops_is_one_row(staff):
    case = _case("MR5")
    a, b = Desk(staff, DESK_A, "A"), Desk(staff, DESK_B, "B")
    shared, = _new_tasks(case, staff.user, "Same", 1)
    assert a.push([shared])["applied"] == 1
    body = b.push([shared])
    assert not body["conflicts"] and not body["errors"], body
    assert Task.objects.filter(title="Same 0000").count() == 1
    assert _task_uuids(b.pull()) in ([shared["uuid"]], [])
    assert _task_uuids(a.pull()) in ([shared["uuid"]], [])


@pytest.mark.parametrize("deleter", ["hub", "A"])
def test_offline_edit_of_a_row_deleted_elsewhere_is_a_conflict_not_a_resurrection(staff, deleter):
    claim = ClaimIssue.objects.create(proceeding=_case("MR4"), local_id="A1", title="Target")
    a, b = Desk(staff, DESK_A, "A"), Desk(staff, DESK_B, "B")
    claim_uuid = str(uuid_for(claim))
    edit = _change(claim, title="Edited offline on B")
    if deleter == "hub":
        claim.delete()
    else:
        assert a.push([_change(claim, op="D")])["applied"] == 1
    assert not ClaimIssue.objects.filter(local_id="A1").exists()

    for _ in range(2):  # B reconnects twice before pulling
        body = b.push([edit])
        assert body["applied"] == 0 and len(body["conflicts"]) == 1, body
    assert not ClaimIssue.objects.filter(local_id="A1").exists()
    assert SyncConflict.objects.filter(status="pending").count() == 1
    pulled = [c for c in b.pull() if c["uuid"] == claim_uuid]
    assert [c["op"] for c in pulled] == ["D"]
    if deleter == "A":
        assert [c["uuid"] for c in a.pull() if c["uuid"] == claim_uuid] == []


# --------------------------------------------------------------------------- a target deleted while offline


def test_new_row_pointing_at_a_row_the_hub_deleted_is_one_conflict_not_a_retried_error(staff):
    a = Desk(staff, DESK_A, "A")
    gone, never = _case("MR6"), _case("MR7")
    offline, = _new_tasks(gone, staff.user, "Offline", 1)
    unknown = {**offline, "uuid": str(uuid.uuid4()), "fields": {**offline["fields"], "proceeding": str(uuid.uuid4())}}
    gone.delete()  # the hub deletes the case while the desktop is offline
    for _ in range(3):
        body = a.push([offline])
        assert body["errors"] == [] and body["applied"] == 0 and len(body["conflicts"]) == 1, body
    conflict = SyncConflict.objects.get(status="pending")
    assert conflict.changed_fields == ["proceeding"] and conflict.server_fields == {}
    assert not Task.objects.filter(title="Offline 0000").exists()
    # A parent the hub never had is still reported for retry, as before.
    assert a.push([unknown])["errors"]
    refused = staff.post(f"/api/settings/sync/conflicts/{conflict.pk}/resolve", {"choice": "apply_desktop"},
                         format="json")
    assert refused.status_code == 400 and not Task.objects.filter(title="Offline 0000").exists()
    kept = staff.post(f"/api/settings/sync/conflicts/{conflict.pk}/resolve", {"choice": "keep_server"}, format="json")
    assert kept.status_code == 200
    assert never.pk  # untouched


def _pulled(make):
    """A row as if it arrived from the hub: no local insert in this copy's outbox."""
    from caseorg_core.sync.identity import suppress_change_capture

    with suppress_change_capture():
        return make()


def _hub_delete(obj):
    model = type(obj)
    return {"seq": 1, "op": "D", "table": model._meta.db_table, "model": model._meta.label, "uuid": str(uuid_for(obj))}


def test_hub_delete_waits_for_offline_work_that_depends_on_it(staff):
    from caseorg_core.cases.models import Party, ProceedingParty
    from caseorg_core.sync import applier, conflicts

    case = _pulled(lambda: _case("MR8"))
    party = _pulled(lambda: Party.objects.create(name="Synthetic witness", kind="person"))
    offline = ProceedingParty.objects.create(proceeding=case, party=party, role="witness", side="neutral")
    for _ in range(2):  # the same page arrives again after a lost reply
        summary = applier.apply_batch([_hub_delete(party)], default_user=staff.user)
        assert summary["errors"] == [] and summary["skipped"] == 1, summary
    deferred = SyncConflict.objects.get(device=None, op="D")
    assert deferred.status == "pending" and deferred.changed_fields == ["depends:cases.ProceedingParty"]
    assert deferred.server_fields == {} and deferred.desktop_fields["name"] == "Synthetic witness"
    assert Party.objects.filter(pk=party.pk).exists()

    assert applier.retry_deferred_deletes() == 0
    with pytest.raises(conflicts.CannotResolve):
        conflicts.resolve(deferred.pk, "keep_server", staff.user)
    offline.delete()  # the user removes the offline work
    assert applier.retry_deferred_deletes() == 1
    deferred.refresh_from_db()
    assert deferred.status == "keep_server" and not Party.objects.filter(pk=party.pk).exists()
    # The deferred delete is applied as a pulled change: it is never sent back to the hub.
    assert not SyncChange.objects.filter(row_uuid=deferred.row_uuid, op="D").exists()


def test_hub_delete_blocked_by_rows_from_the_hub_still_fails_for_retry(staff):
    from caseorg_core.cases.models import Party, ProceedingParty
    from caseorg_core.sync import applier

    case = _pulled(lambda: _case("MR9"))
    party = _pulled(lambda: Party.objects.create(name="Synthetic expert", kind="person"))
    _pulled(lambda: ProceedingParty.objects.create(proceeding=case, party=party, role="witness", side="neutral"))
    summary = applier.apply_batch([_hub_delete(party)], default_user=staff.user)
    assert len(summary["errors"]) == 1 and "protected" in summary["errors"][0]["detail"]
    assert not SyncConflict.objects.exists()
