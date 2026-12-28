"""Order records between two copies when only one of them has the new columns, or knows orders without an application."""

from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from caseorg_core.sync import applier, client as sync_client, hooks, rows, serializer
from caseorg_core.sync.identity import uuid_for
from caseorg_core.sync.models import SyncChange, SyncDevice, SyncPeer
from caseorg_core.sync.s3_testing import HubTransport, ReplayTransport
from caseorg_legal.analysis.test_proof import w  # noqa: F401  (a fixture)

from .models import CourtDetermination, OrderTerm
from .sync_rules import CAPABILITY, FIELDS
from .test_direct_orders import WORDS, add
from .test_requirements import listed, r  # noqa: F401  (r is the fixture)

pytestmark = pytest.mark.django_db



def _older() -> set[str]:
    return set(hooks.capabilities()) - {CAPABILITY}


def _change(obj, seq=1, drop=()):
    fields = {k: v for k, v in rows.encode_row(obj, rows.UuidCache()).items() if k not in drop}
    return {"seq": seq, "op": "U", "table": obj._meta.db_table, "model": obj._meta.label, "uuid": str(uuid_for(obj)),
            "fields": fields}


def test_an_older_desktop_is_not_sent_one_until_it_is_updated(r):  # noqa: F811
    r["term"]()
    assert hooks.supports_batch(serializer.export_local_changes(r["user"], since=0)["changes"], _older())
    since = SyncChange.objects.latest("seq").seq
    add(r)
    owner = get_user_model().objects.create_superuser("sync-owner", password="a-long-test-password")
    device, token = SyncDevice.mint("Older laptop", uuid4(), owner)
    page, hub = f"https://hub.example/api/sync/v1/changes?since={since}&capabilities=", HubTransport()
    status, refusal = hub.request_json("GET", page + ",".join(_older()), token=token)
    assert status == 409 and refusal["code"] == "update_desktop" and "changes" not in refusal
    device.refresh_from_db()
    assert device.last_cursor == 0
    status, batch = hub.request_json("GET", page + ",".join(hooks.capabilities()), token=token)
    assert status == 200 and "applications.CourtDetermination" in {c["model"] for c in batch["changes"]}


def test_a_desktop_does_not_push_one_to_an_older_server(r):  # noqa: F811
    since = SyncChange.objects.latest("seq").seq
    add(r)
    peer = SyncPeer.objects.create(pk=1, server_url="https://hub.example", hub_replica_uuid=uuid4(),
                                   device_token="synthetic-only", last_pushed_cursor=since)
    hello = "POST /api/sync/v1/hello"
    transport = ReplayTransport({hello: (200, {
        "ok": True, "replica_uuid": str(peer.hub_replica_uuid), "sync_capabilities": sorted(_older())})})
    assert sync_client.push_once(user=r["user"], transport=transport)["status"] == SyncPeer.Status.PAUSED_UPDATE_SERVER
    peer.refresh_from_db()
    assert peer.last_pushed_cursor == since and transport.calls == [hello]


def test_it_arrives_whole_on_another_copy(r):  # noqa: F811
    out = add(r)
    det = CourtDetermination.objects.get(application=None)
    changes = [_change(OrderTerm.objects.get(id=out["id"]), 1), _change(det, 2)]
    det.delete()
    result = applier.apply_batch(changes, default_user=r["user"])
    assert result["applied"] == 2 and not result["errors"], result
    [shown] = listed(r)["requirements"]
    assert shown["application"] is None and shown["text"] == WORDS


def test_a_result_whose_application_has_not_arrived_waits_for_it(r):  # noqa: F811
    changes = [_change(r["det"], 1), _change(r["app"], 2)]
    r["app"].delete()
    result = applier.apply_batch(changes[:1], default_user=r["user"])
    assert result["held"] == 1 and not result["errors"], result  # held, not stored without its application
    assert not CourtDetermination.objects.exists()
    assert applier.apply_batch(changes, default_user=r["user"])["applied"] == 2
    assert CourtDetermination.objects.get().application.title == "Document production"


def test_a_change_from_an_older_copy_leaves_the_case_link_alone(r):  # noqa: F811
    change = _change(r["det"], drop=("proceeding",))
    change["fields"]["summary"] = "Changed on an older copy"
    assert not applier.apply_batch([change], default_user=r["user"])["errors"]
    r["det"].refresh_from_db()
    assert r["det"].summary == "Changed on an older copy" and r["det"].proceeding_id is None


# ------------------------------------------------------------------ the columns that follow a term


@pytest.mark.parametrize(("new", "needed"), [
    ({}, False), ({"status": "extended"}, False), ({"due_date": "2027-01-08", "notes": "Asked by letter"}, False),
    ({"summary": "File the claim"}, True), ({"due_basis": "none"}, True), ({"due_basis_note": "21 days"}, True),
    ({"due_counted_from": "2026-12-01"}, True), ({"status": "complied", "done_on": "2026-12-01"}, True),
    ({"status": "replaced"}, True), ({"status": "set_aside"}, True),
])
def test_only_a_term_that_uses_something_new_needs_the_update(r, new, needed):  # noqa: F811
    change = _change(r["term"](**new))
    assert hooks.supports_batch([change], _older()) is not needed
    assert hooks.supports_batch([change], set(hooks.capabilities()))
    assert hooks.supports_batch([{**change, "op": "D", "fields": None}], _older())


def test_a_term_changed_by_a_later_one_needs_the_update(r):  # noqa: F811
    assert not hooks.supports_batch([_change(r["term"](changed_by=r["term"](), status="extended"))], _older())


def test_every_column_the_new_migration_added_is_covered():
    from importlib import import_module

    added = import_module("caseorg_legal.applications.migrations.0005_follow_order_terms").Migration.operations
    assert set(FIELDS) == {op.name for op in added if type(op).__name__ == "AddField"}


def test_a_term_from_an_older_copy_leaves_the_new_columns_alone(r):  # noqa: F811
    later, today = r["term"](), timezone.localdate()
    term = r["term"](summary="File the claim", due_basis="worked_out", due_basis_note="21 days", due_counted_from=today,
                     done_on=today, changed_by=later, status="extended")
    change = _change(term, drop=FIELDS)
    change["fields"]["notes"] = "Changed on the older copy"
    assert not applier.apply_batch([change], default_user=r["user"])["errors"]
    term.refresh_from_db()
    assert term.notes == "Changed on the older copy"
    assert (term.summary, term.due_basis, term.due_basis_note, term.due_counted_from, term.done_on, term.changed_by) == (
        "File the claim", "worked_out", "21 days", today, today, later)


def test_a_new_term_from_an_older_copy_has_the_new_columns_empty(r):  # noqa: F811
    change = {**_change(r["term"](), drop=FIELDS), "uuid": str(uuid4())}
    assert not applier.apply_batch([change], default_user=r["user"])["errors"]
    made = OrderTerm.objects.latest("id")
    assert OrderTerm.objects.count() == 2 and not any(getattr(made, name) for name in FIELDS)
