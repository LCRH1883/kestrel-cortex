"""Sync S4: a desktop pushes its own changes and files to the server; conflicts; the hub's rules. Synthetic data only.

One test database plays both parts. A desktop's push is captured (``CaptureTransport``), the database is wiped to
play a fresh server, and the captured files and changes are then sent to the real hub endpoints.
"""

import hashlib
import io
import uuid

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.documents import fixtures, vault
from caseorg_core.documents.intake import import_file
from caseorg_core.documents.models import Blob, DocumentVersion, EvidenceItem, EvidenceLink, UseGrant
from caseorg_core.review.models import PrivilegeAssessment, Restriction
from caseorg_core.sync import client, rows, serializer
from caseorg_core.sync.identity import current_replica, uuid_for
from caseorg_core.sync.models import Replica, SyncCasePolicy, SyncChange, SyncConflict, SyncDevice, SyncPeer
from caseorg_core.sync.s3_testing import SPOKE, HubTransport, ReplayTransport, wipe_synced_rows
from caseorg_core.sync.transport import SyncError, upload_blob
from caseorg_core.tasks.models import Task

pytestmark = pytest.mark.django_db

HUB_URL = "https://hub.example"
V1 = "/api/sync/v1"
HUB_UUID = "01890a5d-ac96-774b-bcce-b302099a8300"
OTHER_DESKTOP = uuid.UUID("01890a5d-ac96-774b-bcce-b302099a8400")
HELLO_OK = (200, {"ok": True, "status": "compatible", "replica_name": "Office server", "replica_uuid": HUB_UUID})
BLOCK = (200, {"series": "evidence", "start": 900, "end": 949, "next_value": 900})
EMPTY_PULL = (200, {"changes": [], "next_cursor": 0, "has_more": False, "blob_hashes": [], "latest_cursor": 0})


@pytest.fixture
def staff():
    user = get_user_model().objects.create_superuser("sync-owner", password="a-long-test-password")
    api = APIClient()
    api.force_authenticate(user)
    api.user = user
    return api


@pytest.fixture
def token(staff):
    """A desktop (replica SPOKE) paired with this hub through the real endpoints."""
    code = staff.post("/api/settings/sync/pairing-codes", {"device_name": "Laptop"}, format="json").json()["code"]
    status, body = HubTransport().request_json("POST", f"{HUB_URL}{V1}/pair", body={
        "pairing_code": code, "replica_uuid": str(current_replica().uuid), "device_name": "Laptop"})
    assert status == 201, body
    return body["device_token"]


def _peer(**kw):
    return SyncPeer.objects.create(pk=1, server_url=HUB_URL, hub_replica_uuid=HUB_UUID, device_token="cxs_desktop-token",
                                   **kw)


def _case(code):
    return Proceeding.objects.create(code=code, court_file_number=f"F-{code}", court="Test court", title=code)


def _import(user, proceeding, text="Synthetic letter"):
    return import_file(user=user, stream=io.BytesIO(fixtures.text_pdf([[text]])), filename=f"{text}.pdf",
                       proceeding=proceeding, request_id=uuid.uuid4().hex, synthetic=True)


def _change(obj, op="U", **fields) -> dict:
    """A desktop's upsert of ``obj`` (as ``export_local_changes`` sends it), with some fields changed."""
    model = type(obj)
    out = {"seq": 1, "op": op, "table": model._meta.db_table, "model": model._meta.label, "uuid": str(uuid_for(obj))}
    if op != "D":
        out["fields"] = {**rows.encode_row(obj, rows.UuidCache()), **fields}
    return out


def _push(token, changes, cursor=None):
    cursor = serializer.latest_cursor() if cursor is None else cursor
    return HubTransport().request_json("POST", f"{HUB_URL}{V1}/push", token=token,
                                       body={"last_pulled_cursor": cursor, "changes": changes})


def _pulled_uuids(replica_uuid, user, since=0) -> set[str]:
    device = SyncDevice.objects.filter(replica_uuid=replica_uuid).first() or SyncDevice.mint(
        "Second desktop", replica_uuid, user)[0]
    batch = serializer.export_changes(device, since=since, limit=500)
    return {c["uuid"] for c in batch["changes"]}


class CaptureTransport(ReplayTransport):
    """Plays a server that lacks every file: records uploaded bytes and the pushed changes."""

    def __init__(self, routes=None):
        super().__init__({f"POST {V1}/hello": HELLO_OK, f"POST {V1}/labels/reserve": BLOCK,
                          f"GET {V1}/changes": EMPTY_PULL, **(routes or {})})
        self.pushed: list[dict] = []
        self.uploads: dict[str, bytes] = {}
        self._open: dict[str, bytearray] = {}

    def request_json(self, method, url, *, token=None, body=None):
        path = url.split("://", 1)[-1].split("/", 1)[-1].split("?")[0]
        if path.endswith("blobs/missing"):
            self.calls.append(f"{method} /{path}")
            return 200, {"missing": body["hashes"], "present": []}
        if path.endswith("blobs/uploads"):
            self.calls.append(f"{method} /{path}")
            self._open[body["sha256"]] = bytearray()
            return 201, {"upload_id": body["sha256"], "offset": 0}
        if path.endswith("/push") and f"POST {V1}/push" not in self.routes:
            self.calls.append(f"{method} /{path}")
            self.pushed.append(body)
            return 200, {"applied": len(body["changes"]), "skipped": 0, "conflicts": [], "integrity_alarms": [],
                         "errors": [], "latest_cursor": 0}
        if path.endswith("/push"):
            self.pushed.append(body)
        return super().request_json(method, url, token=token, body=body)

    def request_raw(self, method, url, *, token=None, data=b"", headers=None):
        sha = url.rsplit("/", 1)[-1]
        self.calls.append(f"{method} upload")
        self._open[sha] += data
        self.uploads[sha] = bytes(self._open[sha])
        return 200, {"status": "complete", "sha256": sha}


# --------------------------------------------------------------------------- end to end


def test_desktop_push_end_to_end(staff, token, tmp_path):
    # The desktop: a new case with a claim, a task and an imported letter, made offline.
    case = _case("S4A")
    claim = ClaimIssue.objects.create(proceeding=case, local_id="A1", title="Breach")
    task = Task.objects.create(proceeding=case, title="Call the witness", created_by=staff.user)
    imported = _import(staff.user, case)
    blob, item = imported.version.blob, imported.acquisition.evidence_item
    expected = {k: str(uuid_for(v)) for k, v in
                {"case": case, "claim": claim, "task": task, "blob": blob, "item": item,
                 "version": imported.version}.items()}
    _peer()
    capture = CaptureTransport()
    result = client.push_once(user=staff.user, transport=capture)
    assert result["status"] == "synced" and result["pushed"] > 0 and result["blobs_uploaded"] == 1, result
    assert capture.uploads == {blob.sha256: blob.path.read_bytes()}
    first_upload = capture.calls.index("POST /api/sync/v1/blobs/uploads")
    assert first_upload < capture.calls.index("POST /api/sync/v1/push")  # files before rows
    pushed = [c for body in capture.pushed for c in body["changes"]]
    assert set(expected.values()) <= {c["uuid"] for c in pushed}
    assert SyncPeer.objects.get().last_pushed_cursor >= SyncChange.objects.get(
        op="I", table_name="documents_blob").seq
    again_capture = CaptureTransport()
    client.push_once(user=staff.user, transport=again_capture)
    resent = {c["model"] for body in again_capture.pushed for c in body["changes"]}
    assert resent <= {"audit.AuditEvent"}  # only the log line of the first push; no row is sent twice

    # The server: an empty copy that receives the file through the real upload, then the changes.
    wipe_synced_rows()
    assert not Proceeding.objects.exists()
    f = tmp_path / "letter.pdf"
    f.write_bytes(capture.uploads[blob.sha256])
    assert upload_blob(HubTransport(), f"{HUB_URL}{V1}", blob.sha256, f, "application/pdf", token) is True
    assert upload_blob(HubTransport(), f"{HUB_URL}{V1}", blob.sha256, f, "application/pdf", token) is False
    for body in capture.pushed:
        status, answer = _push(token, body["changes"], body["last_pulled_cursor"])
        assert status == 200, answer
        assert answer["errors"] == [] and answer["integrity_alarms"] == [] and answer["conflicts"] == [], answer

    hub_case = Proceeding.objects.get(code="S4A")
    assert str(uuid_for(hub_case)) == expected["case"]
    assert str(uuid_for(Task.objects.get(proceeding=hub_case))) == expected["task"]
    assert ClaimIssue.objects.get(proceeding=hub_case).title == "Breach"
    version = DocumentVersion.objects.get()
    assert str(uuid_for(version)) == expected["version"] and vault.verify(version.blob)
    assert str(uuid_for(version.blob)) == expected["blob"]  # the uploaded file adopted the desktop's id
    assert EvidenceItem.objects.get(label=item.label)
    assert AuditEvent.objects.filter(action=actions.SYNC_PUSH_RECEIVED).exists()

    # Recorded for other desktops, as coming from the pushing one; never sent back to it.
    origins = set(SyncChange.objects.filter(row_uuid=uuid_for(hub_case)).values_list(
        "origin_replica", flat=True))
    assert origins == {SPOKE}
    assert not set(expected.values()) & _pulled_uuids(SPOKE, staff.user)
    second = SyncDevice.mint("Second desktop", OTHER_DESKTOP, staff.user)[0]
    batch = serializer.export_changes(second, since=0, limit=500)
    assert set(expected.values()) <= {c["uuid"] for c in batch["changes"]}
    assert blob.sha256 in batch["blob_hashes"]


def test_push_needs_a_hub_and_a_valid_body(staff, token):
    assert _push(None, [])[0] == 401
    status, body = HubTransport().request_json("POST", f"{HUB_URL}{V1}/push", token=token,
                                               body={"last_pulled_cursor": -1, "changes": []})
    assert status == 400
    status, body = HubTransport().request_json("POST", f"{HUB_URL}{V1}/push", token=token,
                                               body={"last_pulled_cursor": 0, "changes": [{}] * 501})
    assert status == 400
    status, body = _push(token, [{"table": "auth_user", "uuid": str(uuid.uuid4()), "op": "U", "fields": {}},
                                 {"table": "no_such_table", "uuid": str(uuid.uuid4()), "op": "U"}])
    assert status == 200 and body["applied"] == 0 and body["skipped"] == 2 and len(body["errors"]) == 2
    Replica.objects.filter(pk=1).update(role=Replica.Role.SPOKE)
    status, body = _push(token, [])
    assert status == 400 and "server" in body["detail"]


# --------------------------------------------------------------------------- edits and conflicts


@pytest.mark.parametrize("independent", [False, True])
def test_conflicting_link_directions_are_compared_and_resolved_from_the_same_end(staff, token, independent):
    case = _case("LINK")
    first = _import(staff.user, case, "Synthetic invoice").acquisition.evidence_item
    second = _import(staff.user, case, "Synthetic receipt").acquisition.evidence_item
    link = EvidenceLink.objects.create(proceeding=case, first=first, second=second, relationship="supports")
    hub_uuid = uuid_for(link)
    reversed_ids = {"first": str(uuid_for(second)), "second": str(uuid_for(first))}
    same = _change(link, **reversed_ids, relationship="supported_by")
    if independent:
        same["uuid"] = str(uuid.uuid4())
        same["fields"]["created_at"] = "2025-01-02T03:04:05Z"
        key = same["natural_key"] = rows.natural_key(link, rows.UuidCache())
        key["first_uuid"], key["second_uuid"] = key["second_uuid"], key["first_uuid"]
    status, body = _push(token, [same], cursor=0)
    assert status == 200 and body["applied"] == 1 and body["conflicts"] == []
    assert uuid_for(link) == hub_uuid and EvidenceLink.objects.get().created_at == link.created_at
    opposite = {**same, "fields": {**same["fields"], "relationship": "supports"}}
    status, body = _push(token, [opposite], cursor=0)
    assert status == 200 and body["conflicts"][0]["changed_fields"] == ["relationship"]
    conflict = SyncConflict.objects.get()
    assert conflict.row_uuid == uuid_for(link) == hub_uuid
    assert EvidenceLink.objects.get().relationship == "supports"
    assert conflict.server_fields["relationship"] == "supports"
    assert conflict.desktop_fields["relationship"] == "supported_by"
    url = f"/api/settings/sync/conflicts/{conflict.pk}/resolve"
    assert staff.post(url, {"choice": "apply_desktop"}, format="json").status_code == 200
    resolved = EvidenceLink.objects.get()
    assert resolved.relationship == "supported_by" and resolved.created_at == link.created_at
    assert uuid_for(resolved) == hub_uuid


def test_independent_link_to_sealed_item_is_refused_before_conflict(staff, token):
    case = _case("HELD")
    first = _import(staff.user, case, "Synthetic invoice").acquisition.evidence_item
    second = _import(staff.user, case, "Synthetic receipt").acquisition.evidence_item
    link = EvidenceLink.objects.create(proceeding=case, first=first, second=second, relationship="supports")
    hub_uuid = uuid_for(link)
    independent = {**_change(link, relationship="contradicts"), "uuid": str(uuid.uuid4()),
                   "natural_key": rows.natural_key(link, rows.UuidCache())}
    Restriction.objects.create(item=second, category=Restriction.Category.SEALED, created_by=staff.user)
    status, body = _push(token, [independent], cursor=0)
    assert status == 200 and body["skipped"] == 1 and "held back" in body["errors"][0]["detail"]
    assert not SyncConflict.objects.exists()
    assert uuid_for(link) == hub_uuid and EvidenceLink.objects.get().relationship == "supports"


def test_offline_edit_without_a_server_edit_is_accepted(staff, token):
    task = Task.objects.create(proceeding=_case("OE1"), title="Old title", created_by=staff.user)
    seen = serializer.latest_cursor()  # the desktop pulled everything so far
    status, body = _push(token, [_change(task, title="Edited offline")], seen)
    assert status == 200 and body["applied"] == 1 and body["conflicts"] == [], body
    task.refresh_from_db()
    assert task.title == "Edited offline"
    edit = SyncChange.objects.filter(row_uuid=uuid_for(task), seq__gt=seen).get()
    assert edit.op == "U" and edit.origin_replica == SPOKE
    assert str(uuid_for(task)) not in _pulled_uuids(SPOKE, staff.user, since=seen)  # no echo
    assert str(uuid_for(task)) in _pulled_uuids(OTHER_DESKTOP, staff.user, since=seen)  # others get it

    status, body = _push(token, [_change(task, title="Edited again")], seen)
    assert body["applied"] == 1 and body["conflicts"] == []  # its own earlier push is not a conflict


def test_concurrent_edit_keeps_the_server_version_until_resolved(staff, token):
    task = Task.objects.create(proceeding=_case("CE1"), title="Original", created_by=staff.user)
    pulled = serializer.latest_cursor()
    desktop = _change(task, title="Desktop title")
    task.title = "Server title"
    task.save()
    status, body = _push(token, [desktop], pulled)
    assert status == 200 and body["applied"] == 0 and len(body["conflicts"]) == 1, body
    assert body["conflicts"][0]["changed_fields"] == ["title"]
    task.refresh_from_db()
    assert task.title == "Server title"
    conflict = SyncConflict.objects.get()
    assert conflict.status == "pending" and conflict.device.replica_uuid == SPOKE
    assert conflict.server_fields["title"] == "Server title" and conflict.desktop_fields["title"] == "Desktop title"
    assert conflict.proceeding_uuid == uuid_for(task.proceeding)

    again = _push(token, [desktop], pulled)[1]
    assert len(again["conflicts"]) == 1 and SyncConflict.objects.count() == 1  # the pending one is updated

    listed = staff.get("/api/settings/sync/conflicts").json()["conflicts"]
    assert [c["id"] for c in listed] == [conflict.pk] and listed[0]["device"] == "Laptop"
    assert listed[0]["changed_fields"] == ["title"] and listed[0]["model"] == "tasks.Task"
    kept = staff.post(f"/api/settings/sync/conflicts/{conflict.pk}/resolve", {"choice": "keep_server"},
                      format="json")
    assert kept.status_code == 200 and kept.json()["status"] == "keep_server"
    task.refresh_from_db()
    assert task.title == "Server title"
    assert staff.post(f"/api/settings/sync/conflicts/{conflict.pk}/resolve", {"choice": "apply_desktop"},
                      format="json").status_code == 400  # already resolved
    assert staff.get("/api/settings/sync/conflicts").json()["conflicts"] == []
    assert staff.get("/api/settings/sync/conflicts?resolved=1").json()["resolved"][0]["id"] == conflict.pk

    _push(token, [desktop], pulled)
    second = SyncConflict.objects.get(status="pending")
    before = serializer.latest_cursor()
    used = staff.post(f"/api/settings/sync/conflicts/{second.pk}/resolve", {"choice": "apply_desktop"},
                      format="json")
    assert used.status_code == 200 and used.json()["status"] == "apply_desktop"
    task.refresh_from_db()
    assert task.title == "Desktop title"
    hub_edit = SyncChange.objects.get(row_uuid=uuid_for(task), seq__gt=before)
    assert hub_edit.origin_replica == current_replica().uuid  # a hub change: every desktop converges
    assert str(uuid_for(task)) in _pulled_uuids(SPOKE, staff.user, since=before)
    assert AuditEvent.objects.filter(action=actions.SYNC_CONFLICT_RESOLVED).count() == 2

    plain = get_user_model().objects.create_user("plain", password="a-long-test-password")
    other = APIClient()
    other.force_authenticate(plain)
    assert other.get("/api/settings/sync/conflicts").status_code == 403
    assert other.post(f"/api/settings/sync/conflicts/{second.pk}/resolve", {"choice": "keep_server"},
                      format="json").status_code == 403


def test_concurrent_delete_becomes_a_conflict(staff, token):
    claim = ClaimIssue.objects.create(proceeding=_case("CD1"), local_id="A1", title="Keep me")
    pulled = serializer.latest_cursor()
    claim.title = "Edited on the server"
    claim.save()
    body = _push(token, [_change(claim, op="D")], pulled)[1]
    assert len(body["conflicts"]) == 1 and body["conflicts"][0]["op"] == "D"
    assert ClaimIssue.objects.filter(pk=claim.pk).exists()
    conflict = SyncConflict.objects.get()
    staff.post(f"/api/settings/sync/conflicts/{conflict.pk}/resolve", {"choice": "apply_desktop"}, format="json")
    assert not ClaimIssue.objects.filter(pk=claim.pk).exists()

    other = ClaimIssue.objects.create(proceeding=claim.proceeding, local_id="A2", title="Delete me")
    body = _push(token, [_change(other, op="D")])[1]
    assert body["applied"] == 1 and not ClaimIssue.objects.filter(pk=other.pk).exists()


# --------------------------------------------------------------------------- classes


def test_safety_rows_merge_stricter_wins(staff, token):
    result = _import(staff.user, _case("SF1"))
    grant = UseGrant.objects.get(acquisition=result.acquisition)
    UseGrant.objects.filter(pk=grant.pk).update(status=UseGrant.Status.REVOKED)
    grant.refresh_from_db()
    sealed = Restriction.objects.create(item=result.acquisition.evidence_item, category=Restriction.Category.SEALED,
                                        created_by=staff.user)
    body = _push(token, [_change(grant, status="approved"),
                         _change(sealed, active=False, category="private", lift_reason="Desktop lifted it")])[1]
    assert body["conflicts"] == [] and body["integrity_alarms"] == [], body
    grant.refresh_from_db()
    sealed.refresh_from_db()
    assert grant.status == UseGrant.Status.REVOKED  # never loosened by a desktop
    assert sealed.active and sealed.category == Restriction.Category.SEALED

    open_item = _import(staff.user, _case("SF2"), "Open letter").acquisition.evidence_item
    new_seal = Restriction(item=open_item, category=Restriction.Category.SEALED, created_by=staff.user,
                           created_at=timezone.now())  # made on the desktop, not saved here
    change = {"seq": 1, "op": "U", "table": "review_restriction", "uuid": str(uuid.uuid4()),
              "fields": rows.encode_row(new_seal, rows.UuidCache())}
    body = _push(token, [change])[1]
    assert body["applied"] == 1 and Restriction.objects.filter(item=open_item, active=True).exists()  # tightened


def test_tampered_immutable_row_is_an_alarm_and_never_written(staff, token):
    blob, _ = vault.commit(vault.receive(io.BytesIO(b"immutable bytes")), "text/plain")
    body = _push(token, [_change(blob, size=999, media_type="application/pdf"), _change(blob, op="D")])[1]
    assert body["applied"] == 0 and len(body["integrity_alarms"]) == 1, body
    assert set(body["integrity_alarms"][0]["fields"]) == {"size", "media_type"}
    blob.refresh_from_db()
    assert blob.size == len(b"immutable bytes") and blob.media_type == "text/plain"


def test_a_blob_row_needs_its_file_first(staff, token):
    blob, _ = vault.commit(vault.receive(io.BytesIO(b"never uploaded")), "text/plain")
    change = _change(blob)
    sha = blob.sha256
    wipe_synced_rows()
    body = _push(token, [change])[1]
    assert body["applied"] == 0 and "upload" in body["errors"][0]["detail"]
    assert not Blob.objects.filter(sha256=sha).exists()


# --------------------------------------------------------------------------- the hub's rules


def test_hub_rules_refuse_local_only_sealed_and_privileged(staff, token):
    local_only, shared = _case("LO1"), _case("SH1")
    SyncCasePolicy.objects.create(proceeding_uuid=uuid_for(local_only), keep_local_only=True)
    claim_local = ClaimIssue.objects.create(proceeding=local_only, local_id="A1", title="Stays here")
    new_claim = ClaimIssue(proceeding=local_only, local_id="A2", title="New from desktop")
    new_claim.save()
    new_change = {**_change(new_claim), "uuid": str(uuid.uuid4())}
    ClaimIssue.objects.filter(pk=new_claim.pk).delete()

    sealed = _import(staff.user, shared, "Sealed affidavit").acquisition.evidence_item
    Restriction.objects.create(item=sealed, category=Restriction.Category.SEALED, created_by=staff.user)
    privileged = _import(staff.user, shared, "Privileged note").acquisition.evidence_item
    PrivilegeAssessment.objects.create(item=privileged, state=PrivilegeAssessment.State.ASSERTED,
                                       reviewer=staff.user, reviewed_at=timezone.now())

    body = _push(token, [_change(claim_local, title="Changed"), new_change, _change(sealed, title="Renamed"),
                         _change(privileged, title="Renamed"), _change(claim_local, op="D")])[1]
    assert body["applied"] == 0 and body["skipped"] == 5, body
    assert all("held back" in e["detail"] for e in body["errors"]), body["errors"]
    claim_local.refresh_from_db()
    sealed.refresh_from_db()
    privileged.refresh_from_db()
    assert claim_local.title == "Stays here" and sealed.title != "Renamed" and privileged.title != "Renamed"
    assert not ClaimIssue.objects.filter(title="New from desktop").exists()

    SyncCasePolicy.objects.create(proceeding_uuid=uuid_for(shared), allow_privileged_sync=True)
    body = _push(token, [_change(privileged, title="Renamed"), _change(sealed, title="Renamed")])[1]
    assert body["applied"] == 1 and body["skipped"] == 1
    privileged.refresh_from_db()
    assert privileged.title == "Renamed"


# --------------------------------------------------------------------------- the desktop client


def test_sync_once_pushes_before_pulling(staff):
    task = Task.objects.create(proceeding=_case("PP1"), title="Server copy", created_by=staff.user)
    _peer(last_pushed_cursor=serializer.latest_cursor(), last_cursor=0)
    task.title = "Edited offline"
    task.save()
    server_version = _change(task, title="Server title")
    server_version["seq"] = 5
    pull = (200, {"changes": [server_version], "next_cursor": 5, "has_more": False, "blob_hashes": [],
                  "latest_cursor": 5})
    capture = CaptureTransport({f"GET {V1}/changes": pull})
    result = client.sync_once(user=staff.user, transport=capture)
    assert result["status"] == "synced" and result["pushed"] == 1 and result["applied"] == 1, result
    order = [c for c in capture.calls if "/push" in c or "/changes" in c]
    assert "push" in order[0] and "changes" in order[-1]
    sent = {c["uuid"]: c for c in capture.pushed[0]["changes"]}
    assert sent[str(uuid_for(task))]["fields"]["title"] == "Edited offline"  # sent before the pull overwrote it
    assert capture.pushed[0]["last_pulled_cursor"] == 0
    peer = SyncPeer.objects.get()
    assert peer.last_cursor == 5 and peer.last_pushed_cursor >= 1 and peer.status == SyncPeer.Status.SYNCED


def test_push_respects_the_chosen_cases_and_reports_conflicts(staff):
    chosen, other = _case("CH1"), _case("CH2")
    _peer(sync_all_cases=False, selected_proceeding_uuids=[str(uuid_for(chosen))])
    Task.objects.create(proceeding=chosen, title="Goes", created_by=staff.user)
    Task.objects.create(proceeding=other, title="Stays", created_by=staff.user)
    conflict = {"id": 1, "model": "tasks.Task", "uuid": str(uuid.uuid4()), "op": "U", "changed_fields": ["title"]}
    capture = CaptureTransport({f"POST {V1}/push": (200, {"applied": 1, "skipped": 0, "conflicts": [conflict],
                                                         "integrity_alarms": [], "errors": []})})
    result = client.push_once(user=staff.user, transport=capture)
    assert result["conflicts"] == [conflict] and result["status"] == "synced"
    sent = {c["uuid"] for body in capture.pushed for c in body["changes"]}
    assert str(uuid_for(chosen)) in sent and str(uuid_for(other)) not in sent
    assert "GET /api/sync/v1/changes" not in " ".join(capture.calls)  # push only


def test_push_stops_cleanly_when_the_server_refuses(staff):
    _case("RF1")
    _peer()
    refused = client.push_once(transport=CaptureTransport({f"POST {V1}/push": (400, {"detail": "No."})}))
    assert refused["status"] == SyncPeer.Status.ERROR and refused["detail"] == "No."
    assert SyncPeer.objects.get().last_pushed_cursor == 0  # sent again next time
    revoked = client.sync_once(transport=CaptureTransport({f"POST {V1}/push": (401, {})}))
    assert revoked["status"] == SyncPeer.Status.REVOKED


def test_upload_blob_resumes_from_the_server_offset(staff, token, tmp_path):
    data = b"resumable synthetic bytes" * 1000
    sha = hashlib.sha256(data).hexdigest()
    f = tmp_path / "file.bin"
    f.write_bytes(data)
    hub = HubTransport()
    status, started = hub.request_json("POST", f"{HUB_URL}{V1}/blobs/uploads", token=token,
                                       body={"sha256": sha, "size": len(data), "media_type": "text/plain"})
    assert status == 201
    hub.request_raw("PATCH", f"{HUB_URL}{V1}/blobs/uploads/{started['upload_id']}", token=token, data=data[:100],
                    headers={"Upload-Offset": "0"})

    class Resuming(HubTransport):
        def request_json(self, method, url, *, token=None, body=None):
            if url.endswith("/blobs/uploads"):
                return 201, {"upload_id": started["upload_id"], "offset": 0}  # pretend it starts over
            return super().request_json(method, url, token=token, body=body)

    assert upload_blob(Resuming(), f"{HUB_URL}{V1}", sha, f, "text/plain", token) is True
    assert vault.verify(Blob.objects.get(sha256=sha))

    with pytest.raises(SyncError):
        upload_blob(HubTransport(), f"{HUB_URL}{V1}", "0" * 64, f, "text/plain", token)


def test_refused_rows_are_requeued_for_retry_without_blocking_later_rows(staff):
    p = _case("RQ1")
    t = Task.objects.create(proceeding=p, title="Retry me", created_by=staff.user)
    _peer()
    t_uuid = str(uuid_for(t))
    t_seq = SyncChange.objects.filter(row_uuid=uuid_for(t)).order_by("-seq").values_list("seq", flat=True).first()
    first = CaptureTransport({f"POST {V1}/push": (200, {
        "applied": 1, "skipped": 1, "conflicts": [], "integrity_alarms": [],
        "errors": [{"model": "tasks.Task", "table": Task._meta.db_table, "uuid": t_uuid, "seq": t_seq,
                    "detail": "Held back by policy"}],
    })})
    r1 = client.push_once(user=staff.user, transport=first)
    assert r1["status"] == "error" and len(r1["push_errors"]) == 1
    assert SyncPeer.objects.get().last_synced_at is None
    assert SyncChange.objects.filter(row_uuid=uuid_for(t), seq__gt=SyncPeer.objects.get().last_pushed_cursor).exists()

    second = CaptureTransport({f"POST {V1}/push": (200, {
        "applied": 1, "skipped": 0, "conflicts": [], "integrity_alarms": [], "errors": [],
    })})
    r2 = client.push_once(user=staff.user, transport=second)
    assert r2["pushed"] == 1 and r2["push_errors"] == []
    resent = {c["uuid"] for body in second.pushed for c in body["changes"]}
    assert t_uuid in resent


def test_widening_case_selection_resets_push_cursor(staff):
    c1, c2 = _case("WD1"), _case("WD2")
    _peer(sync_all_cases=False, selected_proceeding_uuids=[str(uuid_for(c1))], last_cursor=42, last_pushed_cursor=19)
    res = staff.put("/api/settings/sync/peer",
                    {"selected_proceeding_uuids": [str(uuid_for(c1)), str(uuid_for(c2))]}, format="json")
    assert res.status_code == 200
    peer = SyncPeer.objects.get()
    assert peer.last_cursor == 0 and peer.last_pushed_cursor == 0


def test_desktop_edit_of_server_deleted_row_becomes_resolvable_conflict(staff, token):
    p = _case("DEL1")
    t = Task.objects.create(proceeding=p, title="Original", created_by=staff.user)
    t_uuid = uuid_for(t)
    payload = _change(t, title="Edited offline")
    cursor_before = serializer.latest_cursor()
    t.delete()

    status, body = _push(token, [payload], cursor_before)
    assert status == 200 and len(body["conflicts"]) == 1 and body["errors"] == []
    conflict = SyncConflict.objects.get(pk=body["conflicts"][0]["id"])
    assert conflict.server_fields == {} and conflict.desktop_fields["title"] == "Edited offline"
    assert not Task.objects.filter(title="Edited offline").exists()

    # Applying the desktop version restores the deleted row with its original sync uuid.
    res = staff.post(f"/api/settings/sync/conflicts/{conflict.pk}/resolve", {"choice": "apply_desktop"}, format="json")
    assert res.status_code == 200
    restored = Task.objects.get(title="Edited offline")
    assert uuid_for(restored) == t_uuid


def test_desktop_delete_refuses_protected_cascade_and_conflicts_on_concurrent_child(staff, token):
    p = _case("CAS1")
    task = Task.objects.create(proceeding=p, title="Parent task", created_by=staff.user)
    cursor_before = serializer.latest_cursor()
    # A concurrent edit to a child task on the hub turns a parent proceeding delete into a conflict.
    task.title = "Edited on server"
    task.save()
    status, body = _push(token, [_change(p, op="D")], cursor_before)
    assert status == 200 and len(body["conflicts"]) == 1 and Proceeding.objects.filter(pk=p.pk).exists()

    # A proceeding with an immutable evidence item refuses cascade delete outright.
    p2 = _case("CAS2")
    import_file(user=staff.user, stream=io.BytesIO(fixtures.text_pdf([["Protected"]])),
                filename="protected.pdf", proceeding=p2, request_id=uuid.uuid4().hex, synthetic=True)
    cursor_after = serializer.latest_cursor()
    status2, body2 = _push(token, [_change(p2, op="D")], cursor_after)
    assert status2 == 200 and body2["applied"] == 0 and body2["errors"]
    assert "protected" in body2["errors"][0]["detail"].lower()
    assert Proceeding.objects.filter(pk=p2.pk).exists()


def test_controls_for_excluded_items_do_not_retry_forever(staff, token):
    case = _case("HB1")
    item = _import(staff.user, case, "Local source").acquisition.evidence_item
    Restriction.objects.create(item=item, category=Restriction.Category.SEALED, created_by=staff.user)
    changes = serializer.export_local_changes(staff.user, limit=500)["changes"]
    assert not any(c["model"] == "documents.EvidenceItem" for c in changes)
    grant = next(c for c in changes if c["model"] == "documents.UseGrant")
    assert grant["target_withheld"]
    wipe_synced_rows()
    status, result = _push(token, changes)
    assert status == 200 and result["skipped"] and not result["errors"]
    assert not UseGrant.objects.exists()
    # An unexpectedly missing parent must still be surfaced for retry.
    assert _push(token, [{**grant, "target_withheld": False}])[1]["errors"]
