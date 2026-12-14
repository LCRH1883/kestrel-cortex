"""Sync S3: a desktop pulls cases and files from the server (end to end), the handshake, and Settings → Sync."""

import io
import uuid

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.cases.models import ClaimIssue, Party, Proceeding, ProceedingParty
from caseorg_core.documents import fixtures, vault
from caseorg_core.documents.intake import import_file
from caseorg_core.documents.models import Blob, DocumentVersion, EvidenceItem
from caseorg_core.sync import client, labels
from caseorg_core.sync.identity import current_replica, uuid_for
from caseorg_core.sync.models import LabelBlock, Replica, SyncChange, SyncPeer
from caseorg_core.sync.s3_testing import HubTransport, ReplayTransport, wipe_synced_rows
from caseorg_core.sync.transport import Offline, SyncError, normalize_server_url
from caseorg_core.tasks.models import Task

pytestmark = pytest.mark.django_db

HUB_URL = "https://hub.example"
V1 = "/api/sync/v1"
HUB_UUID = "01890a5d-ac96-774b-bcce-b302099a8300"
PAIRED = (201, {"device_token": "cxs_test-token-never-shown", "token_prefix": "cxs_test-tok",
                "hub_replica_uuid": HUB_UUID, "hub_name": "Office server"})
HELLO_OK = (200, {"ok": True, "status": "compatible", "replica_name": "Office server", "replica_uuid": HUB_UUID})
BLOCK = (200, {"series": "evidence", "start": 900, "end": 949, "next_value": 900})


@pytest.fixture
def staff():
    user = get_user_model().objects.create_superuser("sync-owner", password="a-long-test-password")
    api = APIClient()
    api.force_authenticate(user)
    api.user = user
    return api


def _hub_token(staff) -> str:
    """Pair a (pretend) desktop with this hub through the real endpoints; returns its device token."""
    code = staff.post("/api/settings/sync/pairing-codes", {"device_name": "Laptop"}, format="json").json()["code"]
    status, body = HubTransport().request_json("POST", f"{HUB_URL}{V1}/pair", body={
        "pairing_code": code, "replica_uuid": str(current_replica().uuid), "device_name": "Laptop"})
    assert status == 201, body
    return body["device_token"]


def _pair_spoke(user, **routes):
    return client.pair_with_hub(HUB_URL, "ABCD-EFGH-JKLM", "Laptop", user,
                                transport=ReplayTransport({f"POST {V1}/pair": PAIRED, **routes}))


def _hub_world(user):
    p = Proceeding.objects.create(code="S3A", court_file_number="S-3", court="Test court", title="Pull test")
    party = Party.objects.create(name="Ada Example", kind="person")
    role = ProceedingParty.objects.create(proceeding=p, party=party, role="plaintiff", side="plaintiff")
    claim = ClaimIssue.objects.create(proceeding=p, local_id="A1", title="Breach", advanced_by=role)
    task = Task.objects.create(proceeding=p, title="Check the letter", created_by=user)
    result = import_file(user=user, stream=io.BytesIO(fixtures.text_pdf([["Synthetic letter"]])),
                         filename="letter.pdf", proceeding=p, request_id=uuid.uuid4().hex, synthetic=True)
    return {"proceeding": p, "party": party, "role": role, "claim": claim, "task": task,
            "item": result.acquisition.evidence_item, "version": result.version, "blob": result.version.blob}


# --------------------------------------------------------------------------- end to end


def test_pull_end_to_end(staff):
    world = _hub_world(staff.user)
    token = _hub_token(staff)
    hub = HubTransport()
    status, batch = hub.request_json("GET", f"{HUB_URL}{V1}/changes?since=0&limit=500", token=token)
    assert status == 200 and batch["has_more"] is False
    blob = world["blob"]
    assert batch["blob_hashes"] == [blob.sha256]
    expected = {k: uuid_for(v) for k, v in world.items()}
    data = blob.path.read_bytes()

    wipe_synced_rows()  # from here on this database is a fresh desktop
    assert not Proceeding.objects.exists() and not blob.path.exists()
    peer = _pair_spoke(staff.user)
    assert current_replica().role == Replica.Role.SPOKE and peer.last_cursor == 0

    def before_rows(sha):
        assert not Blob.objects.filter(sha256=sha).exists()  # bytes first, rows after

    replay = ReplayTransport({f"POST {V1}/hello": HELLO_OK, f"GET {V1}/changes": (200, batch),
                              f"POST {V1}/labels/reserve": BLOCK}, files={blob.sha256: data},
                             on_download=before_rows)
    result = client.pull_once(user=staff.user, transport=replay)
    assert result["status"] == "synced", result
    assert result["integrity_alarms"] == [] and result["errors"] == [], result
    assert result["blobs"] == 1 and result["applied"] == len(batch["changes"])

    p = Proceeding.objects.get(code="S3A")
    assert uuid_for(p) == expected["proceeding"]
    claim = ClaimIssue.objects.get(proceeding=p)
    assert uuid_for(claim) == expected["claim"] and claim.advanced_by.party.name == "Ada Example"
    assert uuid_for(Task.objects.get(proceeding=p)) == expected["task"]
    version = DocumentVersion.objects.get()
    assert uuid_for(version) == expected["version"] and uuid_for(version.evidence_item) == expected["item"]
    assert version.evidence_item == EvidenceItem.objects.get(label=world["item"].label)
    assert version.blob.sha256 == blob.sha256 and vault.verify(version.blob)
    assert version.created_by == staff.user  # users are matched by username

    pulled_tables = ["cases_proceeding", "cases_claimissue", "documents_evidenceitem", "documents_blob"]
    assert not SyncChange.objects.filter(table_name__in=pulled_tables).exists()  # nothing echoed
    block = LabelBlock.objects.get(series=labels.EVIDENCE, replica=current_replica().uuid)
    assert (block.start, block.end) == (900, 949)
    peer.refresh_from_db()
    assert peer.status == SyncPeer.Status.SYNCED and peer.last_cursor == batch["next_cursor"]
    assert peer.hub_name == "Office server" and peer.last_synced_at is not None
    assert AuditEvent.objects.filter(action=actions.SYNC_PULL_COMPLETED).exists()

    again = client.pull_once(user=staff.user, transport=replay)  # applying again changes nothing
    assert again["status"] == "synced" and again["integrity_alarms"] == [] and again["blobs"] == 0
    assert Proceeding.objects.count() == 1
    assert LabelBlock.objects.filter(series=labels.EVIDENCE).count() == 1


def test_a_damaged_file_stops_the_pull_before_any_row(staff):
    world = _hub_world(staff.user)
    token = _hub_token(staff)
    _, batch = HubTransport().request_json("GET", f"{HUB_URL}{V1}/changes", token=token)
    wipe_synced_rows()
    _pair_spoke(staff.user)
    replay = ReplayTransport({f"POST {V1}/hello": HELLO_OK, f"GET {V1}/changes": (200, batch)},
                             files={world["blob"].sha256: b"not the real bytes"})
    result = client.pull_once(user=staff.user, transport=replay)
    assert result["status"] == SyncPeer.Status.ERROR and "damaged" in result["detail"]
    assert not Proceeding.objects.exists() and SyncPeer.objects.get().last_cursor == 0
    assert not list((vault.tmp_dir()).glob("sync-*.part"))


def test_on_demand_files_mode_skips_downloads(staff):
    world = _hub_world(staff.user)
    token = _hub_token(staff)
    _, batch = HubTransport().request_json("GET", f"{HUB_URL}{V1}/changes", token=token)
    wipe_synced_rows()
    _pair_spoke(staff.user)
    SyncPeer.objects.update(file_mode=SyncPeer.FileMode.ON_DEMAND)
    replay = ReplayTransport({f"POST {V1}/hello": HELLO_OK, f"GET {V1}/changes": (200, batch),
                              f"POST {V1}/labels/reserve": BLOCK})
    result = client.pull_once(user=staff.user, transport=replay)
    assert result["status"] == "synced" and result["blobs"] == 0
    assert Blob.objects.get(sha256=world["blob"].sha256) and not world["blob"].path.exists()


def test_changes_endpoint_validates_and_moves_the_device_cursor(staff):
    token = _hub_token(staff)
    hub = HubTransport()
    Party.objects.create(name="Cursor", kind="person")
    assert hub.request_json("GET", f"{HUB_URL}{V1}/changes?limit=501", token=token)[0] == 400
    assert hub.request_json("GET", f"{HUB_URL}{V1}/changes?since=x", token=token)[0] == 400
    assert hub.request_json("GET", f"{HUB_URL}{V1}/changes?proceedings=nope", token=token)[0] == 400
    assert hub.request_json("GET", f"{HUB_URL}{V1}/changes", token=None)[0] == 401
    status, body = hub.request_json("GET", f"{HUB_URL}{V1}/changes?since=1&limit=1", token=token)
    assert status == 200 and len(body["changes"]) <= 1 and body["latest_cursor"] >= body["next_cursor"]
    from caseorg_core.sync.models import SyncDevice

    assert SyncDevice.objects.get().last_cursor == 1


# --------------------------------------------------------------------------- hello


@pytest.mark.parametrize("hub_status,expected", [
    ("update_desktop", SyncPeer.Status.PAUSED_UPDATE_DESKTOP),
    ("update_server", SyncPeer.Status.PAUSED_UPDATE_SERVER),
    ("protocol_mismatch", SyncPeer.Status.PAUSED_PROTOCOL),
])
def test_version_mismatch_pauses_without_touching_data(staff, hub_status, expected):
    _pair_spoke(staff.user)
    Proceeding.objects.create(code="KEEP", court_file_number="K-1", court="Test court", title="Local")
    replay = ReplayTransport({f"POST {V1}/hello": (200, {"ok": False, "status": hub_status, "detail": "Update."})})
    result = client.pull_once(user=staff.user, transport=replay)
    peer = SyncPeer.objects.get()
    assert result["status"] == expected == peer.status and peer.status_detail == "Update."
    assert replay.calls == [f"POST {V1}/hello"] and peer.last_cursor == 0
    assert list(Proceeding.objects.values_list("code", flat=True)) == ["KEEP"]


def test_offline_and_revoked(staff):
    _pair_spoke(staff.user)
    offline = client.pull_once(transport=ReplayTransport({f"POST {V1}/hello": Offline("No route")}))
    assert offline["status"] == SyncPeer.Status.OFFLINE == SyncPeer.objects.get().status
    revoked = client.pull_once(transport=ReplayTransport({f"POST {V1}/hello": (401, {})}))
    assert revoked["status"] == SyncPeer.Status.REVOKED == SyncPeer.objects.get().status
    SyncPeer.objects.all().delete()
    assert client.pull_once() == {"status": "unpaired"}


def test_server_addresses_need_https_except_local_network():
    assert normalize_server_url("https://hub.example/") == "https://hub.example"
    assert normalize_server_url("http://127.0.0.1:8000") == "http://127.0.0.1:8000"
    assert normalize_server_url("http://localhost:8000/") == "http://localhost:8000"
    assert normalize_server_url("http://192.168.1.50:8000/") == "http://192.168.1.50:8000"
    assert normalize_server_url("http://10.0.0.12:8000") == "http://10.0.0.12:8000"
    assert normalize_server_url("http://172.16.4.2:8000") == "http://172.16.4.2:8000"
    assert normalize_server_url("http://100.64.1.5:8000") == "http://100.64.1.5:8000"
    assert normalize_server_url("http://[fd00::1]:8000") == "http://[fd00::1]:8000"
    assert normalize_server_url("http://mac-mini.local:8000") == "http://mac-mini.local:8000"
    assert normalize_server_url("http://office-server:8000") == "http://office-server:8000"
    for bad in ("http://hub.example", "http://8.8.8.8:8000", "http://172.32.0.1:8000",
                "http://0.0.0.0:8000", "ftp://hub.example", "https://u:p@hub.example", "hub.example", ""):
        with pytest.raises(SyncError):
            normalize_server_url(bad)


# --------------------------------------------------------------------------- Settings → Sync on the desktop


def test_settings_api_pair_choose_pull_disconnect(staff, monkeypatch):
    replay = ReplayTransport({f"POST {V1}/pair": PAIRED, f"POST {V1}/hello": HELLO_OK,
                              f"GET {V1}/changes": (200, {"changes": [], "next_cursor": 7, "has_more": False,
                                                          "blob_hashes": [], "latest_cursor": 7}),
                              f"POST {V1}/labels/reserve": BLOCK,
                              # Sync now also sends this computer's changes first (S4)
                              f"POST {V1}/push": (200, {"applied": 0, "skipped": 0, "conflicts": [],
                                                        "integrity_alarms": [], "errors": []})})
    monkeypatch.setattr(client, "HttpTransport", lambda: replay)
    secret = PAIRED[1]["device_token"]

    first = staff.get("/api/settings/sync/status").json()
    assert first["peer"] is None and first["replica"]["role"] == "hub" and first["edition"]

    bad = staff.post("/api/settings/sync/pair", {"server_url": "http://hub.example", "pairing_code": "X"},
                     format="json")
    assert bad.status_code == 400 and "https" in bad.json()["detail"]
    paired = staff.post("/api/settings/sync/pair", {"server_url": HUB_URL, "pairing_code": "ABCD-EFGH-JKLM"},
                        format="json")
    assert paired.status_code == 201 and paired.json()["hub_name"] == "Office server"
    assert AuditEvent.objects.filter(action=actions.SYNC_DEVICE_PAIRED).exists()

    local = Proceeding.objects.create(code="LC1", court_file_number="L-1", court="Test court", title="Local case")
    listed = staff.get("/api/settings/sync/cases").json()["cases"]
    assert listed == [{"uuid": str(uuid_for(local)), "code": "LC1", "name": local.label or "Local case",
                       "keep_local_only": False, "allow_privileged_sync": False}]
    case_uuid = str(uuid.uuid4())
    chosen = staff.put("/api/settings/sync/peer", {"file_mode": "on_demand", "sync_all_cases": False,
                                                   "selected_proceeding_uuids": [case_uuid]}, format="json")
    assert chosen.status_code == 200
    assert chosen.json()["selected_proceeding_uuids"] == [case_uuid] and chosen.json()["file_mode"] == "on_demand"
    assert staff.put("/api/settings/sync/peer", {"file_mode": "some"}, format="json").status_code == 400

    pulled = staff.post("/api/settings/sync/pull").json()
    assert pulled["result"]["status"] == "synced" and pulled["peer"]["last_cursor"] == 7
    assert f"proceedings={case_uuid}" in [c for c in replay.calls if "changes" in c][0]

    widened = staff.put("/api/settings/sync/peer", {"sync_all_cases": True}, format="json").json()
    assert widened["last_cursor"] == 0  # newly chosen cases arrive on the next pull

    plain = get_user_model().objects.create_user("plain", password="a-long-test-password")
    other = APIClient()
    other.force_authenticate(plain)
    status = other.get("/api/settings/sync/status")
    assert status.status_code == 200 and status.json()["peer"]["status"] == "synced"
    assert other.post("/api/settings/sync/pull").status_code == 403
    assert other.get("/api/settings/sync/cases").status_code == 403
    assert other.post("/api/settings/sync/pair", {}, format="json").status_code == 403

    for resp in (paired, chosen, status):
        assert secret not in resp.content.decode() and "device_token" not in resp.content.decode()
    assert secret not in str(pulled)

    gone = staff.post("/api/settings/sync/disconnect").json()
    assert gone == {"replica": {**gone["replica"], "role": "hub"}, "peer": None}
    assert not SyncPeer.objects.exists() and current_replica().role == Replica.Role.HUB
    assert AuditEvent.objects.filter(action=actions.SYNC_DISCONNECTED).exists()


@pytest.mark.parametrize("failure", ["errors", "integrity_alarms"])
def test_incomplete_pull_retries_the_same_page_without_marking_synced(staff, monkeypatch, failure):
    peer = _pair_spoke(staff.user)
    batch = {"changes": [], "has_more": False, "next_cursor": 42}
    replay = ReplayTransport({f"POST {V1}/hello": HELLO_OK, f"GET {V1}/changes": (200, batch),
                              f"POST {V1}/labels/reserve": BLOCK})
    result = {"applied": 1, "skipped": 1, "errors": [], "integrity_alarms": [], failure: [{"seq": 42}]}
    with monkeypatch.context() as patch:
        patch.setattr(client.applier, "apply_batch", lambda *a, **kw: result)
        partial = client.pull_once(user=staff.user, transport=replay)
    peer.refresh_from_db()
    assert partial["status"] == peer.status == "error" and "Sync incomplete" in peer.status_detail
    assert peer.last_synced_at is None and peer.last_cursor == 0
    retried = client.pull_once(user=staff.user, transport=replay)
    assert retried["status"] == "synced" and retried["cursor"] == 42
    assert sum("changes?since=0" in call for call in replay.calls) == 2
