"""A paired desktop stays connected: background sync, server restarts, one sync at a time, plain numbers."""

import io
import json
import urllib.error
import uuid
from unittest.mock import patch

import pytest
from django.db import connections
from django_q.models import Schedule

from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.documents import fixtures, numbering
from caseorg_core.documents.intake import import_file
from caseorg_core.documents.models import LabelAlias
from caseorg_core.sync import client, labels, serializer, tasks
from caseorg_core.sync.identity import current_replica
from caseorg_core.sync.models import LabelBlock, Replica, SyncPeer
from caseorg_core.sync.transport import HttpTransport
from caseorg_core.tasks.models import Task

from .test_sync_s4 import V1, CaptureTransport, _case, _peer, staff  # noqa: F401 - staff is a fixture

pytestmark = pytest.mark.django_db
SPOKE = uuid.UUID("01890a5d-ac96-774b-bcce-b302099a8061")


def _spoke(**kw):
    Replica.objects.filter(pk=1).update(role=Replica.Role.SPOKE)
    return _peer(last_pushed_cursor=serializer.latest_cursor(), **kw)


def test_server_numbers_continue_after_numbers_received_by_sync(staff):
    item = import_file(user=staff.user, stream=io.BytesIO(fixtures.text_pdf([["Synthetic"]])), filename="a.pdf",
                       proceeding=_case("NUM"), request_id=uuid.uuid4().hex, synthetic=True).acquisition.evidence_item
    # As if a desktop's cases arrived by sync: their numbers never moved this server's counters.
    # (The evidence sequence is not rolled back between tests, so work above wherever it is now.)
    synced_ev = labels.initial_value(labels.EVIDENCE) + 40
    area = next(a for a in numbering.areas() if a.slug != numbering.EVIDENCE_AREA)
    synced_area = labels.initial_value(numbering.series_for(area.slug)) + 344
    item.label = f"{numbering.prefix_for(numbering.EVIDENCE_AREA)}{synced_ev:04d}"
    item.save(update_fields=["label"])
    LabelAlias.objects.create(label=f"{numbering.prefix_for(area.slug)}{synced_area:04d}", evidence_item=item)

    assert labels.reserve_block(labels.EVIDENCE, 5, SPOKE).start == synced_ev + 1
    assert labels.reserve_block(numbering.series_for(area.slug), 5, SPOKE).start == synced_area + 1


def test_desktop_tops_up_its_numbers_before_they_run_out(staff):
    peer = _spoke()
    me = current_replica().uuid
    for area in numbering.areas():
        LabelBlock.objects.create(series=numbering.series_for(area.slug), start=1, end=50, next_value=1, replica=me)
    capture = CaptureTransport()
    assert client._ensure_label_block(peer, capture) is False  # plenty left: nothing asked for
    LabelBlock.objects.filter(series=labels.EVIDENCE).update(next_value=45)  # 6 left
    assert client._ensure_label_block(peer, capture) is True
    assert [c for c in capture.calls if "labels/reserve" in c] == [f"POST {V1}/labels/reserve"]
    assert LabelBlock.objects.filter(series=labels.EVIDENCE, replica=me).count() == 2


@pytest.mark.parametrize("code", [502, 503, 504])
def test_a_restarting_server_means_wait_not_error(staff, code):
    _spoke()
    restarting = urllib.error.HTTPError("https://hub.example", code, "Restarting", {}, io.BytesIO(b""))
    transport = HttpTransport()
    with patch.object(transport._opener, "open", side_effect=restarting):
        result = client.sync_once(transport=transport)
    peer = SyncPeer.objects.get()  # still paired
    assert result["status"] == peer.status == SyncPeer.Status.OFFLINE
    assert "restarting or being updated" in peer.status_detail
    assert Replica.objects.get(pk=1).role == Replica.Role.SPOKE


def test_background_sync_is_scheduled_and_waits_for_pairing(staff):
    schedule = Schedule.objects.get(name=tasks.BACKGROUND_SCHEDULE)
    assert schedule.func == "caseorg_core.sync.tasks.run_background_sync" and schedule.minutes == 2
    with patch.object(client, "sync_once") as sync_once:
        assert tasks.run_background_sync() == {"status": "unpaired"}
    sync_once.assert_not_called()


def test_background_sync_catches_up_in_one_run(staff):
    _spoke()
    rounds = [{"status": "synced", "has_more": True}] * 2 + [{"status": "synced", "has_more": False}]
    with patch.object(client, "sync_once", side_effect=rounds) as sync_once:
        assert tasks.run_background_sync()["has_more"] is False
    assert sync_once.call_count == 3


def test_only_syncs_that_change_something_are_audited(staff):
    _spoke()
    assert client.sync_once(transport=CaptureTransport())["status"] == SyncPeer.Status.SYNCED
    assert not AuditEvent.objects.filter(action=actions.SYNC_PULL_COMPLETED).exists()
    Task.objects.create(proceeding=_case("AUD"), title="Offline edit", created_by=staff.user)
    assert client.sync_once(transport=CaptureTransport())["pushed"] >= 1
    assert AuditEvent.objects.filter(action=actions.SYNC_PULL_COMPLETED).count() == 1


def test_one_sync_at_a_time(staff):
    _spoke()
    other = connections.create_connection("default")
    try:
        with other.cursor() as cur:
            cur.execute("SELECT pg_advisory_lock(%s)", [client.SYNC_LOCK_KEY])
        capture = CaptureTransport()
        result = client.sync_once(transport=capture)
        assert result["busy"] is True and capture.calls == []
    finally:
        with other.cursor() as cur:
            cur.execute("SELECT pg_advisory_unlock(%s)", [client.SYNC_LOCK_KEY])
        other.close()
    assert client.sync_once(transport=CaptureTransport())["status"] == SyncPeer.Status.SYNCED


def test_pairing_starts_the_first_sync_instead_of_reserving_numbers(staff):
    from caseorg_core.sync.s3_testing import ReplayTransport

    from .test_sync_s3 import PAIRED

    replay = ReplayTransport({f"POST {V1}/pair": PAIRED})
    with patch("caseorg_core.sync.client.HttpTransport", return_value=replay), \
            patch("caseorg_core.sync.api_settings.async_task") as queued, \
            patch("django.db.transaction.on_commit", side_effect=lambda fn, *a, **k: fn()):
        res = staff.post("/api/settings/sync/pair", {"server_url": "https://hub.example",
                                                     "pairing_code": "ABCD-EFGH-JKLM"}, format="json")
    assert res.status_code == 201, res.content
    queued.assert_called_once_with("caseorg_core.sync.tasks.run_background_sync")
    assert replay.calls == [f"POST {V1}/pair"] and not LabelBlock.objects.exists()


# --------------------------------------------------------------------------- first sync of a desktop with cases


def test_rows_older_than_change_capture_are_queued_once(staff):
    from caseorg_core.cases.models import Party
    from caseorg_core.sync import identity
    from caseorg_core.sync.identity import uuid_for
    from caseorg_core.sync.models import SyncChange, SyncIdentity

    old, pulled = Party.objects.create(name="Older party", kind="person"), Party.objects.create(name="Pulled", kind="person")
    SyncChange.objects.filter(table_name="cases_party").delete()  # as if made before change capture existed
    SyncIdentity.objects.filter(table_name="cases_party", row_pk=str(pulled.pk)).update(origin_replica=SPOKE)
    me = current_replica().uuid
    assert identity.seed_outbox(me) >= 1
    queued = set(SyncChange.objects.filter(table_name="cases_party").values_list("row_uuid", flat=True))
    assert uuid_for(old) in queued and uuid_for(pulled) not in queued  # another copy's rows are not ours to send
    assert identity.seed_outbox(me) == 0


def test_pairing_a_desktop_that_already_has_cases_queues_them(staff):
    from caseorg_core.sync.identity import uuid_for
    from caseorg_core.sync.models import SyncChange

    from .test_sync_s3 import _pair_spoke

    case = _case("OLD")
    SyncChange.objects.all().delete()
    _pair_spoke(staff.user)
    assert SyncChange.objects.filter(table_name="cases_proceeding", row_uuid=uuid_for(case)).exists()


def test_sync_requests_act_as_the_paired_user(staff):
    from django.db import connection
    from django.http import JsonResponse
    from django.test import RequestFactory

    from caseorg_core.sync.auth import sync_endpoint
    from caseorg_core.sync.models import SyncDevice

    _, token = SyncDevice.mint("Laptop", SPOKE, staff.user)

    @sync_endpoint("GET")
    def view(request):
        with connection.cursor() as cur:
            cur.execute("SELECT current_setting('caseorg.actor_id', true)")
            return JsonResponse({"actor": cur.fetchone()[0]})

    res = view(RequestFactory().get("/api/sync/v1/x", HTTP_AUTHORIZATION=f"Bearer {token}"))
    assert json.loads(res.content)["actor"] == str(staff.user.pk)


def test_a_case_link_that_arrives_reversed_is_stored_in_order(staff):
    from caseorg_core.cases.link_models import ProceedingLink
    from caseorg_core.sync import applier, rows
    from caseorg_core.sync.identity import uuid_for

    low, high = _case("LNK1"), _case("LNK2")
    link = ProceedingLink.objects.create(first=low, second=high, kind="related")
    change = {"seq": 1, "op": "U", "table": "cases_proceedinglink", "model": "cases.ProceedingLink",
              "uuid": "01890a5d-ac96-774b-bcce-b302099a8062",  # a link new to this copy
              "fields": {**rows.encode_row(link, rows.UuidCache()),
                         "first": str(uuid_for(high)), "second": str(uuid_for(low))}}  # ids differ on the sender
    link.delete()
    result = applier.apply_batch([change], default_user=staff.user)
    assert result["errors"] == [] and result["applied"] == 1, result
    stored = ProceedingLink.objects.get()
    assert (stored.first_id, stored.second_id) == (low.pk, high.pk)


def _bookkeeping_change(action: str) -> dict:
    """Another copy's own sync entry, as it arrives in a batch."""
    from caseorg_core.sync import rows

    event = AuditEvent.objects.filter(action=actions.SYNC_PULL_COMPLETED).first()
    fields = {**rows.encode_row(event, rows.UuidCache()), "action": action}
    return {"seq": 1, "op": "U", "table": AuditEvent._meta.db_table, "model": "audit.AuditEvent",
            "class": "immutable", "uuid": str(uuid.uuid4()), "fields": fields}


def test_sync_entries_alone_never_start_a_ping_pong(staff):
    _spoke()
    Task.objects.create(proceeding=_case("PNG"), title="Offline edit", created_by=staff.user)
    assert client.sync_once(transport=CaptureTransport())["pushed"] >= 1
    assert AuditEvent.objects.filter(action=actions.SYNC_PULL_COMPLETED).count() == 1
    # Next round: this desktop's entry goes up and the server's "received" entry comes down. Nothing else moved.
    incoming = _bookkeeping_change(actions.SYNC_PUSH_RECEIVED)
    transport = CaptureTransport({
        f"POST {V1}/push": (200, {"applied": 1, "skipped": 0, "bookkeeping": 1, "conflicts": [],
                                  "integrity_alarms": [], "errors": [], "latest_cursor": 0}),
        f"GET {V1}/changes": (200, {"changes": [incoming], "next_cursor": 5, "has_more": False,
                                    "blob_hashes": [], "latest_cursor": 5}),
    })
    result = client.sync_once(transport=transport)
    assert result["status"] == SyncPeer.Status.SYNCED and result["applied"] == 1 and result["bookkeeping"] == 2
    assert AuditEvent.objects.filter(action=actions.SYNC_PULL_COMPLETED).count() == 1
    assert AuditEvent.objects.filter(action=actions.SYNC_PUSH_RECEIVED).count() == 1  # the server's entry is kept


def test_the_server_does_not_answer_a_desktop_sync_entry_with_its_own(staff):
    from .test_sync_s4 import HUB_URL
    from caseorg_core.sync.s3_testing import HubTransport

    code = staff.post("/api/settings/sync/pairing-codes", {"device_name": "Laptop"}, format="json").json()["code"]
    status, body = HubTransport().request_json("POST", f"{HUB_URL}{V1}/pair", body={
        "pairing_code": code, "replica_uuid": str(uuid.uuid4()), "device_name": "Laptop"})
    assert status == 201, body
    from caseorg_core import audit

    audit.record(staff.user, actions.SYNC_PULL_COMPLETED, target=("sync_peer", 1, "Laptop"))
    change = _bookkeeping_change(actions.SYNC_PULL_COMPLETED)
    status, result = HubTransport().request_json("POST", f"{HUB_URL}{V1}/push", token=body["device_token"],
                                                 body={"last_pulled_cursor": serializer.latest_cursor(),
                                                       "changes": [change]})
    assert status == 200 and result["applied"] == 1 and result["bookkeeping"] == 1, result
    assert not AuditEvent.objects.filter(action=actions.SYNC_PUSH_RECEIVED).exists()
