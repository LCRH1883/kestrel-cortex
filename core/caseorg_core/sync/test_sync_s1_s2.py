"""Sync S1 (change capture, pairing, device auth, hello, label blocks) and S2 (blob transfer)."""

import hashlib
import io
import uuid
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.db import connection
from django.utils import timezone
from rest_framework.test import APIClient

from caseorg_core.audit.models import AuditEvent
from caseorg_core.audit import actions
from caseorg_core.cases.models import Party, Proceeding
from caseorg_core.documents import fixtures, vault
from caseorg_core.documents.intake import import_file
from caseorg_core.documents.models import Blob
from caseorg_core.platform import version
from caseorg_core.review.models import PrivilegeAssessment, Restriction
from caseorg_core.sync import compat
from caseorg_core.sync.identity import check_identity, suppress_change_capture, uuid_for
from caseorg_core.sync.models import (
    LabelBlock, LabelCounter, Replica, SyncBlobUpload, SyncChange, SyncDevice, SyncPairingCode,
)

pytestmark = pytest.mark.django_db

SPOKE = uuid.UUID("01890a5d-ac96-774b-bcce-b302099a8100")
V1 = "/api/sync/v1"


@pytest.fixture
def staff():
    user = get_user_model().objects.create_superuser("sync-owner", password="a-long-test-password")
    client = APIClient()
    client.force_authenticate(user)
    client.user = user
    return client


def _pair(staff, replica=SPOKE, name="Laptop"):
    code = staff.post("/api/settings/sync/pairing-codes", {"device_name": name}, format="json").json()["code"]
    resp = APIClient().post(f"{V1}/pair", {"pairing_code": code, "replica_uuid": str(replica), "device_name": name},
                            format="json")
    assert resp.status_code == 201, resp.content
    return resp.json()


@pytest.fixture
def device(staff):
    """An APIClient holding a fresh device token."""
    body = _pair(staff)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {body['device_token']}")
    client.pairing = body
    return client


def _changes(obj):
    return list(SyncChange.objects.filter(table_name=obj._meta.db_table, row_pk=str(obj.pk)).values_list("op", "row_uuid"))


# --------------------------------------------------------------------------- change capture


def test_insert_update_delete_are_captured_with_the_row_uuid():
    party = Party.objects.create(name="Captured", kind="person")
    row_uuid = uuid_for(party)
    party.name = "Renamed"
    party.save()
    Party.objects.filter(pk=party.pk).update(short_name="R")  # a queryset update is captured too
    pk = party.pk
    party.delete()
    ops = list(SyncChange.objects.filter(table_name="cases_party", row_pk=str(pk)).order_by("seq")
               .values_list("op", "row_uuid", "origin_replica"))
    replica = Replica.objects.get(pk=1).uuid
    assert ops == [("I", row_uuid, replica), ("U", row_uuid, replica), ("U", row_uuid, replica),
                   ("D", row_uuid, replica)]


def test_bulk_and_raw_statements_capture_one_row_each():
    parties = Party.objects.bulk_create([Party(name=f"Bulk {i}", kind="person") for i in range(3)])
    with connection.cursor() as cur:
        cur.execute("UPDATE cases_party SET short_name = 'x' WHERE name LIKE 'Bulk %%'")
    for p in parties:
        assert [op for op, _ in _changes(p)] == ["I", "U"]


def test_local_tables_are_not_captured():
    LabelCounter.objects.create(series="capture-test", next_value=1)
    SyncPairingCode.issue(get_user_model().objects.create_user("x"))
    assert not SyncChange.objects.filter(table_name__in=["sync_labelcounter", "sync_syncpairingcode"]).exists()
    assert not SyncChange.objects.filter(table_name="auth_user").exists()


def test_suppressed_changes_keep_identity_but_are_not_captured():
    forced = uuid.UUID("01890a5d-ac96-774b-bcce-b302099a8101")
    with suppress_change_capture():
        with connection.cursor() as cur:
            cur.execute("SELECT set_config('caseorg.sync_uuid', %s, true)", [str(forced)])
        party = Party.objects.create(name="Incoming", kind="person")
        with connection.cursor() as cur:
            cur.execute("SELECT set_config('caseorg.sync_uuid', '', true)")
        party.name = "Incoming, edited"
        party.save()
    assert uuid_for(party) == forced
    assert _changes(party) == []
    party.name = "Edited here"
    party.save()  # capture is back on after the block
    assert _changes(party) == [("U", forced)]


def test_check_reports_a_missing_update_trigger():
    from caseorg_core.sync.identity import install_identity

    with connection.cursor() as cur:
        cur.execute("DROP TRIGGER caseorg_sync_upd ON cases_party")
    assert "cases_party" in check_identity()["missing_triggers"]
    with pytest.raises(CommandError):
        call_command("sync_identity", "--check")
    assert "cases_party" in install_identity()["triggers_added"]
    assert check_identity()["ok"]
    call_command("sync_identity", "--check")


# --------------------------------------------------------------------------- pairing and device auth


def test_pairing_code_is_one_time_and_expires(staff):
    resp = staff.post("/api/settings/sync/pairing-codes", {"device_name": "Laptop"}, format="json")
    assert resp.status_code == 201
    code = resp.json()["code"]
    assert len(code) == 14 and code.count("-") == 2
    assert code not in str(SyncPairingCode.objects.values_list())  # only the hash is stored
    listed = staff.get("/api/settings/sync/devices").json()
    assert [c["code_prefix"] for c in listed["pairing_codes"]] == [code[:4]]

    body = {"pairing_code": code.lower(), "replica_uuid": str(SPOKE), "device_name": "Laptop"}
    first = APIClient().post(f"{V1}/pair", body, format="json")
    assert first.status_code == 201
    data = first.json()
    assert data["device_token"].startswith("cxs_") and data["token_prefix"] == data["device_token"][:12]
    assert data["sync_protocol"] == version.SYNC_PROTOCOL == 2
    assert data["hub_replica_uuid"] == str(Replica.objects.get(pk=1).uuid)
    device = SyncDevice.objects.get(replica_uuid=SPOKE)
    assert device.token_hash == hashlib.sha256(data["device_token"].encode()).hexdigest()
    assert device.user == staff.user
    assert AuditEvent.objects.filter(action=actions.SYNC_DEVICE_PAIRED).count() == 1
    assert "token_hash" not in str(staff.get("/api/settings/sync/devices").json())

    assert APIClient().post(f"{V1}/pair", body, format="json").status_code == 403  # used

    expired, raw = SyncPairingCode.issue(staff.user)
    SyncPairingCode.objects.filter(pk=expired.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
    assert APIClient().post(f"{V1}/pair", {**body, "pairing_code": raw}, format="json").status_code == 403


def test_device_token_works_until_revoked(staff, device):
    assert device.post(f"{V1}/hello", {}, format="json").status_code == 200
    assert SyncDevice.objects.get().last_seen_at is not None
    assert APIClient().post(f"{V1}/hello", {}, format="json").status_code == 401
    assert staff.post(f"{V1}/hello", {}, format="json").status_code == 401  # a session is never enough
    bad = APIClient()
    bad.credentials(HTTP_AUTHORIZATION="Bearer cxs_not-a-real-token")
    assert bad.post(f"{V1}/hello", {}, format="json").status_code == 401

    device_id = device.pairing["device_id"]
    assert staff.post(f"/api/settings/sync/devices/{device_id}/revoke").json()["active"] is False
    assert AuditEvent.objects.filter(action=actions.SYNC_DEVICE_REVOKED).count() == 1
    resp = device.post(f"{V1}/hello", {}, format="json")
    assert resp.status_code == 401 and resp["WWW-Authenticate"].startswith("Bearer")


def test_pairing_again_replaces_the_old_token(staff, device):
    again = _pair(staff)
    assert SyncDevice.objects.count() == 1
    assert device.post(f"{V1}/hello", {}, format="json").status_code == 401
    fresh = APIClient()
    fresh.credentials(HTTP_AUTHORIZATION=f"Bearer {again['device_token']}")
    assert fresh.post(f"{V1}/hello", {}, format="json").status_code == 200


def test_settings_endpoints_are_staff_only(device):
    user = get_user_model().objects.create_user("plain", password="a-long-test-password")
    client = APIClient()
    client.force_authenticate(user)
    assert client.get("/api/settings/sync/devices").status_code == 403
    assert client.post("/api/settings/sync/pairing-codes", {}, format="json").status_code == 403


# --------------------------------------------------------------------------- hello


@pytest.mark.parametrize("client_version,client_fp,protocol,expected", [
    ("1.4.0", "s-90-abcdef", version.SYNC_PROTOCOL, compat.COMPATIBLE),
    ("1.3.0", "s-80-000000", version.SYNC_PROTOCOL, compat.UPDATE_DESKTOP),
    ("1.5.0", "s-95-000000", version.SYNC_PROTOCOL, compat.UPDATE_SERVER),
    ("1.4.0", "s-88-000000", version.SYNC_PROTOCOL, compat.UPDATE_DESKTOP),  # same version: fewer migrations is older
    ("1.4.0", "s-90-000000", version.SYNC_PROTOCOL, compat.SCHEMA_MISMATCH),
    ("1.4.0", "s-90-abcdef", 1, compat.PROTOCOL_MISMATCH),
    ("1.4.0", "s-90-abcdef", 0, compat.PROTOCOL_MISMATCH),
])
def test_hello_compatibility(device, monkeypatch, client_version, client_fp, protocol, expected):
    monkeypatch.setattr(version, "APP_VERSION", "1.4.0")
    monkeypatch.setattr(version, "schema_state", lambda: {"fingerprint": "s-90-abcdef"})
    Party.objects.create(name="Cursor", kind="person")
    resp = device.post(f"{V1}/hello", {"sync_protocol": protocol, "schema_fingerprint": client_fp,
                                       "app_version": client_version, "replica_uuid": str(SPOKE)}, format="json")
    body = resp.json()
    assert resp.status_code == 200
    assert body["status"] == expected and body["ok"] is (expected != compat.PROTOCOL_MISMATCH)
    assert body["detail"] and body["server_version"] == "1.4.0" and body["schema_fingerprint"] == "s-90-abcdef"
    assert body["latest_cursor"] == SyncChange.objects.latest("seq").seq
    assert body["replica_uuid"] == str(Replica.objects.get(pk=1).uuid)


def test_hello_refuses_a_token_used_by_another_replica(device):
    resp = device.post(f"{V1}/hello", {"replica_uuid": str(uuid.uuid4())}, format="json")
    assert resp.status_code == 403


# --------------------------------------------------------------------------- label blocks


def test_hub_reserves_label_blocks_for_a_device(device):
    first = device.post(f"{V1}/labels/reserve", {"series": "reserve-test", "size": 10}, format="json")
    assert first.status_code == 200
    assert first.json() == {"series": "reserve-test", "start": 1, "end": 10, "next_value": 1, "replica": str(SPOKE)}
    second = device.post(f"{V1}/labels/reserve", {"series": "reserve-test"}, format="json").json()
    assert (second["start"], second["end"]) == (11, 60)  # default size 50
    assert LabelCounter.objects.get(series="reserve-test").next_value == 61
    assert device.post(f"{V1}/labels/reserve", {"series": "reserve-test", "size": 501},
                       format="json").status_code == 400

    Replica.objects.filter(pk=1).update(role=Replica.Role.SPOKE)
    assert device.post(f"{V1}/labels/reserve", {"series": "reserve-test", "size": 5},
                       format="json").status_code == 400
    assert LabelBlock.objects.count() == 2


# --------------------------------------------------------------------------- blobs: diff and upload


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _patch(client, upload_id, data, offset, **headers):
    return client.generic("PATCH", f"{V1}/blobs/uploads/{upload_id}", data, content_type="application/octet-stream",
                          HTTP_UPLOAD_OFFSET=str(offset), **headers)


def _import(user, proceeding, text="Synthetic letter"):
    return import_file(user=user, stream=io.BytesIO(fixtures.text_pdf([[text]])), filename="letter.pdf",
                       proceeding=proceeding, request_id=uuid.uuid4().hex, synthetic=True)


def test_missing_reports_what_the_hub_lacks(staff, device):
    held = _import(staff.user, None).version.blob
    absent = _sha(b"never stored")
    resp = device.post(f"{V1}/blobs/missing", {"hashes": [held.sha256, absent, absent]}, format="json")
    assert resp.json() == {"missing": [absent], "present": [held.sha256]}
    assert device.post(f"{V1}/blobs/missing", {"hashes": ["XYZ"]}, format="json").status_code == 400
    assert device.post(f"{V1}/blobs/missing", {"hashes": [absent] * 501}, format="json").status_code == 400


def test_resumable_upload_verifies_and_commits_write_once(device):
    data = b"synthetic file bytes " * 1000
    sha = _sha(data)
    start = device.post(f"{V1}/blobs/uploads", {"sha256": sha, "size": len(data), "media_type": "text/plain"},
                        format="json")
    assert start.status_code == 201 and start.json()["offset"] == 0
    upload_id = start.json()["upload_id"]
    half = len(data) // 2

    partial = _patch(device, upload_id, data[:half], 0, HTTP_UPLOAD_CHUNK_SHA256=_sha(data[:half]))
    assert partial.json() == {"status": "partial", "upload_id": upload_id, "offset": half, "expected_size": len(data)}
    assert device.get(f"{V1}/blobs/uploads/{upload_id}").json()["offset"] == half

    conflict = _patch(device, upload_id, data[half:], 0)
    assert conflict.status_code == 409 and conflict.json()["offset"] == half
    bad_chunk = _patch(device, upload_id, data[half:], half, HTTP_UPLOAD_CHUNK_SHA256=_sha(b"other"))
    assert bad_chunk.status_code == 400
    assert device.get(f"{V1}/blobs/uploads/{upload_id}").json()["offset"] == half  # the chunk was dropped

    done = _patch(device, upload_id, data[half:], half)
    assert done.json() == {"status": "complete", "sha256": sha, "size": len(data)}
    blob = Blob.objects.get(sha256=sha)
    assert vault.verify(blob) and blob.media_type == "text/plain"
    assert device.get(f"{V1}/blobs/uploads/{upload_id}").json()["completed"] is True
    assert not list((vault.tmp_dir() / "sync_uploads").iterdir())

    again = device.post(f"{V1}/blobs/uploads", {"sha256": sha, "size": len(data)}, format="json")
    assert again.json() == {"status": "exists", "sha256": sha, "size": len(data)}


def test_upload_with_wrong_bytes_is_refused_and_cleaned_up(device):
    claimed = _sha(b"what the desktop announced")
    upload_id = device.post(f"{V1}/blobs/uploads", {"sha256": claimed, "size": 10}, format="json").json()["upload_id"]
    resp = _patch(device, upload_id, b"0123456789", 0)
    assert resp.status_code == 400 and "SHA-256" in resp.json()["detail"]
    assert not Blob.objects.filter(sha256=claimed).exists()
    assert not SyncBlobUpload.objects.exists()
    assert not list((vault.tmp_dir() / "sync_uploads").iterdir())

    upload_id = device.post(f"{V1}/blobs/uploads", {"sha256": claimed, "size": 4}, format="json").json()["upload_id"]
    assert _patch(device, upload_id, b"too many bytes", 0).status_code == 400  # more than announced
    assert not SyncBlobUpload.objects.exists()


def test_upload_validation_and_ownership(staff, device):
    assert device.post(f"{V1}/blobs/uploads", {"sha256": "ab", "size": 1}, format="json").status_code == 400
    too_big = vault.MAX_UPLOAD_BYTES + 1
    assert device.post(f"{V1}/blobs/uploads", {"sha256": _sha(b"x"), "size": too_big},
                       format="json").status_code == 400
    upload_id = device.post(f"{V1}/blobs/uploads", {"sha256": _sha(b"x"), "size": 1}, format="json").json()["upload_id"]
    other = _pair(staff, replica=uuid.uuid4(), name="Other")
    stranger = APIClient()
    stranger.credentials(HTTP_AUTHORIZATION=f"Bearer {other['device_token']}")
    assert stranger.get(f"{V1}/blobs/uploads/{upload_id}").status_code == 404
    assert _patch(device, upload_id, b"x", None).status_code == 400  # Upload-Offset is required


# --------------------------------------------------------------------------- blobs: download and policy


@pytest.fixture
def evidence(staff):
    proceeding = Proceeding.objects.create(code="SY1", court_file_number="S-1", court="Test court", title="Sync")
    result = _import(staff.user, proceeding)
    return proceeding, result.acquisition.evidence_item, result.version.blob


def test_download_full_and_ranges(device, evidence):
    _, _, blob = evidence
    data = blob.path.read_bytes()
    full = device.get(f"{V1}/blobs/{blob.sha256}")
    assert full.status_code == 200 and b"".join(full.streaming_content) == data
    assert full["X-Content-SHA256"] == blob.sha256 and full["Accept-Ranges"] == "bytes"
    assert full["Content-Length"] == str(len(data))

    part = device.get(f"{V1}/blobs/{blob.sha256}", HTTP_RANGE="bytes=10-19")
    assert part.status_code == 206 and b"".join(part.streaming_content) == data[10:20]
    assert part["Content-Range"] == f"bytes 10-19/{len(data)}" and part["Content-Length"] == "10"
    tail = device.get(f"{V1}/blobs/{blob.sha256}", HTTP_RANGE="bytes=-5")
    assert b"".join(tail.streaming_content) == data[-5:]
    rest = device.get(f"{V1}/blobs/{blob.sha256}", HTTP_RANGE=f"bytes={len(data) - 3}-")
    assert b"".join(rest.streaming_content) == data[-3:]
    assert device.get(f"{V1}/blobs/{blob.sha256}", HTTP_RANGE=f"bytes={len(data)}-").status_code == 416
    assert device.get(f"{V1}/blobs/{_sha(b'none')}").status_code == 404
    assert device.get(f"{V1}/blobs/not-a-hash").status_code == 400


def _put_policy(staff, proceeding, **fields):
    resp = staff.put(f"/api/settings/sync/policies/{uuid_for(proceeding)}", fields, format="json")
    assert resp.status_code == 200, resp.content
    return resp.json()


def test_privileged_files_need_the_case_to_allow_them(staff, device, evidence):
    proceeding, item, blob = evidence
    PrivilegeAssessment.objects.create(item=item, state=PrivilegeAssessment.State.ASSERTED, reviewer=staff.user,
                                       reviewed_at=timezone.now())
    assert device.get(f"{V1}/blobs/{blob.sha256}").status_code == 403
    body = _put_policy(staff, proceeding, allow_privileged_sync=True)
    assert body["allow_privileged_sync"] is True and body["keep_local_only"] is False
    assert device.get(f"{V1}/blobs/{blob.sha256}").status_code == 200
    event = AuditEvent.objects.get(action=actions.SYNC_POLICY_CHANGED)
    assert event.detail["after"]["allow_privileged_sync"] is True and event.proceeding == proceeding
    listed = staff.get("/api/settings/sync/policies").json()["policies"]
    assert [p["proceeding_uuid"] for p in listed] == [str(uuid_for(proceeding))]


def test_sealed_files_never_sync(staff, device, evidence):
    proceeding, item, blob = evidence
    _put_policy(staff, proceeding, allow_privileged_sync=True)
    Restriction.objects.create(item=item, category=Restriction.Category.SEALED, created_by=staff.user)
    assert device.get(f"{V1}/blobs/{blob.sha256}").status_code == 403


def test_keep_local_only_cases_keep_their_files(staff, device, evidence):
    proceeding, _, blob = evidence
    _put_policy(staff, proceeding, keep_local_only=True)
    assert device.get(f"{V1}/blobs/{blob.sha256}").status_code == 403
    other = Proceeding.objects.create(code="SY2", court_file_number="S-2", court="Test court", title="Other")
    from caseorg_core.documents.models import CaseEvidence

    CaseEvidence.objects.create(proceeding=other, evidence_item=evidence[1])
    assert device.get(f"{V1}/blobs/{blob.sha256}").status_code == 200  # another case may sync it
    assert staff.put(f"/api/settings/sync/policies/{uuid.uuid4()}", {}, format="json").status_code == 404
    assert staff.put(f"/api/settings/sync/policies/{uuid_for(proceeding)}", {"keep_local_only": "yes"},
                     format="json").status_code == 400


def test_an_unreferenced_file_is_never_served(device):
    temp = vault.receive(io.BytesIO(b"orphan bytes"))
    blob, _ = vault.commit(temp, "text/plain")
    assert device.get(f"{V1}/blobs/{blob.sha256}").status_code == 403


def test_local_shared_identity_is_captured_and_scoped_to_insert():
    from caseorg_core.sync.identity import insert_with_uuid

    shared = uuid.uuid4()
    with insert_with_uuid(shared):
        party = Party.objects.create(name="Shared", kind="person")
    assert uuid_for(party) == shared
    assert _changes(party) == [("I", shared)]
    with pytest.raises(ValueError), insert_with_uuid(uuid.uuid4()):
        raise ValueError("aborted")
    other = Party.objects.create(name="Ordinary", kind="person")
    assert uuid_for(other).version == 7


def test_peer_alias_is_reference_only_scoped_and_cannot_replace_an_identity(monkeypatch):
    from caseorg_core.sync import aliases, applier, hooks
    from caseorg_core.sync.models import SyncIdentityAlias

    party = Party.objects.create(name="Origin", kind="person")
    other = Party.objects.create(name="Independent", kind="person")
    local, remote, peer = uuid_for(party), uuid.uuid4(), uuid.uuid4()

    class Adapter:
        @staticmethod
        def match_identity(change, model, scope, replica):
            if not change.get("proof"):
                return None
            aliases.check_pair(replica, remote, local)
            return {**change, "uuid": str(local)}

    monkeypatch.setitem(hooks._SNAPSHOTS, Party, Adapter)
    original = {"uuid": str(remote), "op": "U", "proof": True}
    translated = aliases.translate(Party, original, None, peer)
    for _ in range(2):
        aliases.remember(Party, original, translated, peer)
    assert SyncIdentityAlias.objects.filter(replica_uuid=peer).count() == 1
    assert aliases.referenced_pk(Party, remote, peer) == party.pk
    assert aliases.referenced_pk(Party, remote, uuid.uuid4()) is None
    assert aliases.referenced_pk(Proceeding, remote, peer) is None
    unverified = {"uuid": str(remote), "op": "U"}
    with pytest.raises(applier.Alarm):
        aliases.translate(Party, unverified, None, peer)
    assert aliases.translate(Party, unverified, None, uuid.uuid4()) == unverified
    assert aliases.translate(Party, {**original, "op": "D"}, None, peer)["uuid"] == str(remote)
    with pytest.raises(applier.Alarm):
        aliases.check_pair(peer, remote, uuid_for(other))
    with pytest.raises(applier.Alarm):
        aliases.check_pair(peer, uuid_for(other), local)
    party.delete()
    assert aliases.referenced_pk(Party, remote, peer) is None
    with pytest.raises(applier.Alarm):
        aliases.check_pair(peer, local, uuid_for(other))
