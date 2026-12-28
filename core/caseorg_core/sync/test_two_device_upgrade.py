"""Two-device mixed-version upgrade qualification and sync schema-skew hardening.

Synthetic data only. Exercises:
1. Forward compatibility (Newer v(N+1) -> Older v(N)): unknown extra fields, unknown natural-key
   fields, unknown new tables, newer choice/enum values, optional FKs to absent records.
2. Backward compatibility (Older v(N) -> Newer v(N+1)): omitted optional/defaulted fields and
   omitted non-nullable auto timestamps on insert; preserving newer fields, safety rules, and
   tombstones on update (both pull and push).
3. Mixed-version handshake (hub=N+1 / spoke=N and hub=N / spoke=N+1 on the same sync_protocol).
4. Sequential two-device upgrade convergence: Device A upgrades first, Device B syncs while still
   on v(N), then Device B upgrades and syncs again with zero data loss and no stuck cursors.
"""

from __future__ import annotations

import io
import uuid
from urllib.parse import parse_qs, urlsplit

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from caseorg_core.cases.models import CaseStage, ClaimIssue, Party, Proceeding, ProceedingParty
from caseorg_core.documents import fixtures, vault
from caseorg_core.documents.intake import import_file
from caseorg_core.documents.models import Blob, EvidenceLink, SavedEvidenceView, UseGrant
from caseorg_core.platform import version
from caseorg_core.review.models import Restriction
from caseorg_core.sync import applier, client, compat, rows, serializer
from caseorg_core.sync.identity import pk_for_uuid, uuid_for
from caseorg_core.sync.models import SyncChange, SyncConflict, SyncDevice, SyncIdentity, SyncPeer
from caseorg_core.sync.s3_testing import HubTransport, ReplayTransport
from caseorg_core.sync.test_sync_s3 import BLOCK, HELLO_OK, HUB_URL, V1, _pair_spoke
from caseorg_core.tasks.models import Task

pytestmark = pytest.mark.django_db

DEV_A = uuid.UUID("01890a5d-ac96-774b-bcce-b302099aa001")
DEV_B = uuid.UUID("01890a5d-ac96-774b-bcce-b302099ab002")


@pytest.fixture
def staff():
    user = get_user_model().objects.create_superuser("upgrade-owner", password="a-long-test-password")
    api = APIClient()
    api.force_authenticate(user)
    api.user = user
    return api


def _case(code: str, **extra) -> Proceeding:
    return Proceeding.objects.create(
        code=code, court_file_number=f"F-{code}", court="Synthetic Court", title=f"Case {code}", **extra,
    )


def _import_doc(user, proceeding: Proceeding, text: str):
    return import_file(
        user=user,
        stream=io.BytesIO(fixtures.text_pdf([[text]])),
        filename=f"{text}.pdf",
        proceeding=proceeding,
        request_id=uuid.uuid4().hex,
        synthetic=True,
    )


def _wire_change(obj, *, seq: int = 1, op: str = "U", drop: tuple[str, ...] = (), **extra_fields) -> dict:
    model = type(obj)
    out = {
        "seq": seq,
        "op": op,
        "table": model._meta.db_table,
        "model": model._meta.label,
        "uuid": str(uuid_for(obj)),
    }
    if op != "D":
        uuids = rows.UuidCache()
        fields = rows.encode_row(obj, uuids)
        for name in drop:
            fields.pop(name, None)
        fields.update(extra_fields)
        out["fields"] = fields
        key = rows.natural_key(obj, uuids)
        if key is not None:
            # The key names the row as sent: a changed field changes it too, as on a real copy.
            changed = {name + end: value for name, value in extra_fields.items() for end in ("", "_uuid")}
            out["natural_key"] = {name: changed.get(name, value) for name, value in key.items()}
    return out


class _PagedHub(ReplayTransport):
    """In-memory hub serving paginated change batches and a configurable hello status."""

    def __init__(self, pages: list[list[dict]], *, hello=HELLO_OK):
        super().__init__({f"POST {V1}/hello": hello, f"POST {V1}/labels/reserve": BLOCK})
        self.pages = pages

    def request_json(self, method, url, *, token=None, body=None):
        if urlsplit(url).path == f"{V1}/changes":
            since = int(parse_qs(urlsplit(url).query).get("since", ["0"])[0])
            changes = self.pages[since] if since < len(self.pages) else []
            nxt = min(since + 1, len(self.pages)) if since < len(self.pages) else since
            return 200, {
                "changes": changes,
                "has_more": nxt < len(self.pages),
                "next_cursor": nxt,
                "blob_hashes": [],
                "latest_cursor": len(self.pages),
            }
        return super().request_json(method, url, token=token, body=body)


# --------------------------------------------------------------------------- 1. Forward compatibility (N+1 -> N)


def test_unknown_extra_fields_on_known_model_are_ignored_on_insert_and_update(staff):
    case = _case("FWD1")
    task = Task.objects.create(proceeding=case, title="Initial", created_by=staff.user)
    blob, _ = vault.commit(vault.receive(io.BytesIO(b"synthetic vault bytes")), "text/plain")

    # Insert of a brand-new Task carrying extra v(N+1) fields (scalar, JSON, and FK to a v(N+1) table).
    new_task_uuid = str(uuid.uuid4())
    inserted_change = {
        **_wire_change(
            task,
            seq=1,
            title="Created on v(N+1)",
            v2_ai_summary="Synthetic summary added in N+1",
            v2_future_fk=str(uuid.uuid4()),
            v2_flags={"pinned": True},
        ),
        "uuid": new_task_uuid,
    }
    # Update of an existing Task carrying unknown extra fields.
    updated_change = _wire_change(
        task,
        seq=2,
        title="Edited on v(N+1)",
        v2_score=42,
        v2_extra_tag="high-signal",
    )
    # Immutable Blob carrying an unknown v(N+1) column must NOT trigger a false integrity alarm.
    blob_same_with_extra = _wire_change(blob, seq=3, v2_storage_tier="warm")

    summary = applier.apply_batch([inserted_change, updated_change, blob_same_with_extra], default_user=staff.user)
    assert summary["applied"] == 3 and summary["skipped"] == 0, summary
    assert summary["errors"] == [] and summary["integrity_alarms"] == [], summary

    created_pk = pk_for_uuid(Task, uuid.UUID(new_task_uuid))
    assert created_pk is not None and Task.objects.get(pk=created_pk).title == "Created on v(N+1)"
    task.refresh_from_db()
    assert task.title == "Edited on v(N+1)"

    # Real tampering with a known immutable field still triggers an integrity alarm even alongside extra fields.
    blob_mutated = _wire_change(blob, seq=4, size=blob.size + 100, v2_storage_tier="cold")
    alarm_summary = applier.apply_batch([blob_mutated], default_user=staff.user)
    assert alarm_summary["skipped"] == 1 and len(alarm_summary["integrity_alarms"]) == 1
    assert alarm_summary["integrity_alarms"][0]["fields"] == ["size"]
    blob.refresh_from_db()
    assert blob.size == len(b"synthetic vault bytes")


def test_unknown_natural_key_field_does_not_crash_batch(staff):
    stage = CaseStage.objects.create(name="Discovery", position=1)
    change = _wire_change(stage, seq=1, name="Trial Prep", position=2)
    change["uuid"] = str(uuid.uuid4())
    # v(N+1) expanded the natural key with a column v(N) does not have yet.
    change["natural_key"] = {"name": "Discovery", "v2_namespace": "civil"}

    summary = applier.apply_batch([change], default_user=staff.user)
    assert summary["applied"] == 1 and summary["errors"] == [], summary
    # Did not crash and did not falsely adopt "Discovery"; inserted cleanly under the new uuid.
    assert CaseStage.objects.filter(name="Discovery").exists()
    assert CaseStage.objects.filter(name="Trial Prep").exists()


def test_unknown_new_model_is_skipped_without_blocking_cursor_or_known_rows(staff):
    case = _case("FWD2")
    task = Task.objects.create(proceeding=case, title="Known row after unknown table", created_by=staff.user)
    case_uuid, task_uuid = uuid_for(case), uuid_for(task)
    case_change = _wire_change(case, seq=1)
    task_change = _wire_change(task, seq=4)
    Task.objects.filter(pk=task.pk).delete()
    Proceeding.objects.filter(pk=case.pk).delete()
    SyncIdentity.objects.filter(uuid__in=[case_uuid, task_uuid]).delete()
    SyncChange.objects.filter(row_uuid__in=[case_uuid, task_uuid]).delete()

    unknown_upsert = {
        "seq": 2,
        "op": "U",
        "table": "future_v2_brief_note",
        "model": "future.BriefNote",
        "class": "mutable",
        "uuid": str(uuid.uuid4()),
        "fields": {"proceeding": case_change["uuid"], "body": "Synthetic v(N+1) table row"},
    }
    unknown_delete = {
        "seq": 3,
        "op": "D",
        "table": "future_v2_brief_note",
        "model": "future.BriefNote",
        "class": "mutable",
        "uuid": str(uuid.uuid4()),
    }

    _pair_spoke(staff.user)
    hub = _PagedHub([[case_change, unknown_upsert, unknown_delete, task_change]])
    result = client.pull_once(user=staff.user, transport=hub)

    assert result["status"] == SyncPeer.Status.SYNCED, result
    assert result["applied"] == 2 and result["skipped"] == 2, result
    assert result["errors"] == [] and result["integrity_alarms"] == []
    assert SyncPeer.objects.get().last_cursor == 1
    assert Proceeding.objects.filter(code="FWD2").exists()
    assert Task.objects.filter(title="Known row after unknown table").exists()


def test_newer_enum_value_and_optional_fk_to_unknown_target(staff):
    case = _case("FWD3")
    first = _import_doc(staff.user, case, "Doc A").acquisition.evidence_item
    second = _import_doc(staff.user, case, "Doc B").acquisition.evidence_item
    task = Task.objects.create(proceeding=case, title="Base", created_by=staff.user)
    link = EvidenceLink.objects.create(proceeding=case, first=first, second=second)

    # 1. Newer choice value on a CharField without a DB check constraint + optional FK pointing to an absent UUID.
    new_task_uuid = str(uuid.uuid4())
    forward_task = {
        **_wire_change(
            task,
            seq=1,
            title="Newer enum + absent optional FK",
            status="deferred_v2",
            priority="p0_v2",
            review_anchor=str(uuid.uuid4()),  # optional FK pointing to an unknown/absent record
            v2_unknown_fk=str(uuid.uuid4()),  # extra FK column to an unknown v(N+1) model
        ),
        "uuid": new_task_uuid,
    }
    summary = applier.apply_batch([forward_task], default_user=staff.user)
    assert summary["applied"] == 1 and summary["errors"] == [], summary
    stored = Task.objects.get(pk=pk_for_uuid(Task, uuid.UUID(new_task_uuid)))
    assert stored.status == "deferred_v2" and stored.priority == "p0_v2"
    assert stored.review_anchor_id is None

    # 2. Newer choice value violating a strict DB CheckConstraint is isolated in its savepoint:
    #    sibling known rows still apply, while the error holds the cursor for retry after upgrade.
    bad_link = _wire_change(link, seq=2, relationship="supersedes_v2")
    sibling_task = _wire_change(task, seq=3, title="Sibling still applies")
    mixed = applier.apply_batch([bad_link, sibling_task], default_user=staff.user)
    assert mixed["applied"] == 1 and mixed["skipped"] == 1 and len(mixed["errors"]) == 1, mixed
    assert mixed["errors"][0]["model"] == "documents.EvidenceLink"
    task.refresh_from_db()
    assert task.title == "Sibling still applies"


# --------------------------------------------------------------------------- 2. Backward compatibility (N -> N+1)


def test_older_insert_omitting_optional_defaulted_and_auto_timestamp_fields_fills_defaults(staff):
    case = _case("BWD1")
    party = Party.objects.create(name="Alex Example", kind="person")
    role = ProceedingParty.objects.create(proceeding=case, party=party, role="plaintiff", side="ours")
    task = Task.objects.create(proceeding=case, title="Template", created_by=staff.user)

    # Simulate an older v(N) device inserting a Proceeding, ProceedingParty, and Task while omitting
    # optional/defaulted fields AND newly added auto_now/auto_now_add timestamp fields.
    older_case_uuid = str(uuid.uuid4())
    older_case = {
        **_wire_change(
            case,
            seq=1,
            drop=("label", "storage_key", "title_is_custom", "notes", "status", "is_synthetic", "created_at",
                  "trashed_at", "trashed_by", "trash_reason", "stage"),
            code="BWD1_OLD",
            court_file_number="F-BWD1-OLD",
        ),
        "uuid": older_case_uuid,
    }
    older_task_uuid = str(uuid.uuid4())
    older_task = {
        **_wire_change(
            task,
            seq=2,
            drop=("description", "status", "priority", "due_date", "assignee", "rationale",
                  "gap_type", "gap_key", "review_anchor", "comparison_anchor",
                  "created_at", "updated_at", "completed_at"),
            proceeding=older_case_uuid,
            title="Inserted by older device",
        ),
        "uuid": older_task_uuid,
    }
    older_role_uuid = str(uuid.uuid4())
    older_role = {
        **_wire_change(
            role,
            seq=3,
            drop=("order", "status", "representative", "notes", "created_at"),
            proceeding=older_case_uuid,
        ),
        "uuid": older_role_uuid,
    }

    summary = applier.apply_batch([older_case, older_task, older_role], default_user=staff.user)
    assert summary["applied"] == 3 and summary["skipped"] == 0 and summary["errors"] == [], summary

    inserted_case = Proceeding.objects.get(pk=pk_for_uuid(Proceeding, uuid.UUID(older_case_uuid)))
    assert inserted_case.title_is_custom is True and inserted_case.status == Proceeding.Status.ACTIVE
    assert inserted_case.notes == "" and inserted_case.created_at is not None

    inserted_task = Task.objects.get(pk=pk_for_uuid(Task, uuid.UUID(older_task_uuid)))
    assert inserted_task.title == "Inserted by older device"
    assert inserted_task.status == Task.Status.TODO and inserted_task.priority == Task.Priority.NORMAL
    assert inserted_task.rationale == "" and inserted_task.review_anchor_id is None
    assert inserted_task.created_at is not None and inserted_task.updated_at is not None

    # Nullable auto_now_add field (ProceedingParty.created_at) remains None when omitted by an older sender.
    inserted_role = ProceedingParty.objects.get(pk=pk_for_uuid(ProceedingParty, uuid.UUID(older_role_uuid)))
    assert inserted_role.status == ProceedingParty.Status.NAMED and inserted_role.created_at is None


def test_older_update_preserves_existing_newer_fields_without_blanking(staff):
    stage = CaseStage.objects.create(name="Active Review", position=1)
    case = _case("BWD2", notes="v(N+1) case notes", stage=stage, trash_reason="none")
    task = Task.objects.create(
        proceeding=case,
        title="Original title",
        description="Original description",
        assignee="Counsel A",
        rationale="Important v(N+1) rationale",
        gap_type=Task.GapType.PROVENANCE,
        gap_key="gap:bwd2:1",
        created_by=staff.user,
    )

    # Older device edits only title/description and omits every newer field it does not know about.
    older_case_edit = _wire_change(
        case,
        seq=1,
        drop=("notes", "stage", "trash_reason", "title_is_custom", "label"),
        title="Retitled by older device",
    )
    older_task_edit = _wire_change(
        task,
        seq=2,
        drop=("assignee", "rationale", "gap_type", "gap_key", "review_anchor", "comparison_anchor", "updated_at"),
        title="Edited by older device",
        description="Updated description",
    )

    summary = applier.apply_batch([older_case_edit, older_task_edit], default_user=staff.user)
    assert summary["applied"] == 2 and summary["errors"] == [], summary

    case.refresh_from_db()
    assert case.title == "Retitled by older device"
    assert case.notes == "v(N+1) case notes" and case.stage == stage and case.trash_reason == "none"

    task.refresh_from_db()
    assert task.title == "Edited by older device" and task.description == "Updated description"
    assert task.assignee == "Counsel A" and task.rationale == "Important v(N+1) rationale"
    assert task.gap_type == Task.GapType.PROVENANCE and task.gap_key == "gap:bwd2:1"


def test_older_partial_safety_and_tombstone_updates_preserve_stricter_state(staff):
    case = _case("BWD3")
    imported = _import_doc(staff.user, case, "Protected record")
    grant = UseGrant.objects.get(acquisition=imported.acquisition)
    UseGrant.objects.filter(pk=grant.pk).update(status=UseGrant.Status.REVOKED)
    grant.refresh_from_db()

    sealed = Restriction.objects.create(
        item=imported.acquisition.evidence_item,
        category=Restriction.Category.SEALED,
        basis="Sealing order",
        created_by=staff.user,
    )
    tombstone_time = timezone.now()
    view = SavedEvidenceView.objects.create(
        proceeding=case,
        owner=staff.user,
        client_key="v-bwd3",
        name="Archived view",
        definition={"filter": "all"},
        deleted_at=tombstone_time,
    )

    # Older device sends partial payloads omitting some columns while trying to loosen safety / clear tombstone.
    loosen_grant = _wire_change(grant, seq=1, drop=("reviewed_by",), status="approved")
    loosen_restriction = _wire_change(
        sealed,
        seq=2,
        drop=("basis", "lifted_by"),
        active=False,
        lifted_at=timezone.now().isoformat(),
        category="private",
    )
    edit_tombstoned_without_col = _wire_change(view, seq=3, drop=("deleted_at",), name="Older rename")
    edit_tombstoned_clearing_col = _wire_change(view, seq=4, deleted_at=None, name="Clear attempt")

    summary = applier.apply_batch(
        [loosen_grant, loosen_restriction, edit_tombstoned_without_col, edit_tombstoned_clearing_col],
        default_user=staff.user,
    )
    assert summary["errors"] == [] and summary["integrity_alarms"] == [], summary

    grant.refresh_from_db()
    assert grant.status == UseGrant.Status.REVOKED

    sealed.refresh_from_db()
    assert sealed.active is True and sealed.category == Restriction.Category.SEALED and sealed.basis == "Sealing order"

    view.refresh_from_db()
    assert view.deleted_at == tombstone_time


# --------------------------------------------------------------------------- 3. Mixed-version handshake


def test_mixed_version_handshake_allows_same_protocol_and_blocks_protocol_mismatch(staff):
    code = staff.post("/api/settings/sync/pairing-codes", {"device_name": "Older spoke"}, format="json").json()["code"]
    hub = HubTransport(replica=DEV_B)
    status, paired = hub.request_json("POST", f"{HUB_URL}{V1}/pair", body={
        "pairing_code": code, "replica_uuid": str(DEV_B), "device_name": "Older spoke",
    })
    assert status == 201, paired
    token = paired["device_token"]

    # Hub v(N+1) talking to Spoke v(N) on the same sync_protocol -> ok=True with advisory update_desktop.
    status, older_hello = hub.request_json("POST", f"{HUB_URL}{V1}/hello", token=token, body={
        "sync_protocol": version.SYNC_PROTOCOL,
        "schema_fingerprint": "s-10-older",
        "app_version": "0.1.0",
        "replica_uuid": str(DEV_B),
    })
    assert status == 200 and older_hello["ok"] is True and older_hello["status"] == compat.UPDATE_DESKTOP

    # Hub v(N) talking to Spoke v(N+1) on the same sync_protocol -> ok=True with advisory update_server.
    status, newer_hello = hub.request_json("POST", f"{HUB_URL}{V1}/hello", token=token, body={
        "sync_protocol": version.SYNC_PROTOCOL,
        "schema_fingerprint": "s-9999-newer",
        "app_version": "99.0.0",
        "replica_uuid": str(DEV_B),
    })
    assert status == 200 and newer_hello["ok"] is True and newer_hello["status"] == compat.UPDATE_SERVER

    # Different sync_protocol -> refused (ok=False, protocol_mismatch).
    status, bad_proto = hub.request_json("POST", f"{HUB_URL}{V1}/hello", token=token, body={
        "sync_protocol": version.SYNC_PROTOCOL + 1,
        "schema_fingerprint": "s-9999-newer",
        "app_version": "99.0.0",
        "replica_uuid": str(DEV_B),
    })
    assert status == 200 and bad_proto["ok"] is False and bad_proto["status"] == compat.PROTOCOL_MISMATCH


# --------------------------------------------------------------------------- 4. Sequential upgrade convergence


def test_two_device_sequential_upgrade_convergence(staff):
    """Device A upgrades to v(N+1) first, Device B syncs while still on v(N), then Device B upgrades and converges."""
    # Shared baseline before upgrade: one case, one immutable blob, one UseGrant, one shared task.
    case = _case("CONV1")
    imported = _import_doc(staff.user, case, "Immutable baseline")
    blob = imported.version.blob
    grant = UseGrant.objects.get(acquisition=imported.acquisition)
    shared_task = Task.objects.create(
        proceeding=case,
        title="Shared baseline task",
        description="Baseline notes",
        rationale="",
        created_by=staff.user,
    )

    # Pair Device A (will upgrade first) and Device B (stays on v(N) during Phase 1-2).
    def pair_device(replica_uuid: uuid.UUID, name: str):
        code = staff.post("/api/settings/sync/pairing-codes", {"device_name": name}, format="json").json()["code"]
        tr = HubTransport(replica=replica_uuid)
        st, body = tr.request_json("POST", f"{HUB_URL}{V1}/pair", body={
            "pairing_code": code, "replica_uuid": str(replica_uuid), "device_name": name,
        })
        assert st == 201, body
        return tr, body["device_token"], SyncDevice.objects.get(replica_uuid=replica_uuid)

    tr_a, tok_a, dev_a = pair_device(DEV_A, "Device A (N+1)")
    tr_b, tok_b, dev_b = pair_device(DEV_B, "Device B (N)")
    cursor_a = cursor_b = serializer.latest_cursor()

    # --- Phase 1: Device A upgrades to v(N+1) and pushes new + edited rows (including extra v(N+1) fields)
    #     and tightens UseGrant to REVOKED.
    a_new_task_uuid = str(uuid.uuid4())
    a_changes = [
        {
            **_wire_change(
                shared_task,
                seq=1,
                title="Shared baseline task",
                rationale="Added by Device A on v(N+1)",
                v2_priority_reason="Urgent filing",
            ),
        },
        {
            **_wire_change(
                shared_task,
                seq=2,
                title="Created by Device A on v(N+1)",
                rationale="A-only v(N+1) rationale",
                v2_ai_confidence=0.95,
            ),
            "uuid": a_new_task_uuid,
        },
        _wire_change(grant, seq=3, status=UseGrant.Status.REVOKED, v2_policy_note="Revoked on A"),
    ]
    st, pushed_a = tr_a.request_json("POST", f"{HUB_URL}{V1}/push", token=tok_a, body={
        "last_pulled_cursor": cursor_a, "changes": a_changes,
    })
    assert st == 200 and pushed_a["applied"] == 3 and not pushed_a["errors"] and not pushed_a["conflicts"], pushed_a

    # --- Phase 2: Device B (still on v(N)) makes offline edits omitting newer fields (rationale, updated_at,
    #     created_at), tries to loosen UseGrant to APPROVED, and pushes to the v(N+1) hub.
    b_offline_task_uuid = str(uuid.uuid4())
    b_task_from_old_schema = {
        **_wire_change(
            shared_task,
            seq=1,
            drop=("rationale", "gap_type", "gap_key", "review_anchor", "comparison_anchor", "created_at", "updated_at"),
            title="Created offline by Device B on v(N)",
        ),
        "uuid": b_offline_task_uuid,
    }
    b_loosen_grant = _wire_change(grant, seq=2, drop=("reviewed_by",), status=UseGrant.Status.APPROVED)
    # Device B also touches a separate task created before the split without knowing about newer fields.
    b_only_task = Task.objects.create(
        proceeding=case,
        title="B-edited task",
        rationale="Keep this newer rationale",
        created_by=staff.user,
    )
    b_cursor_after_seed = serializer.latest_cursor()
    b_edit_preserving_newer = _wire_change(
        b_only_task,
        seq=3,
        drop=("rationale", "gap_type", "gap_key", "updated_at"),
        description="Offline note from v(N)",
    )

    st, pushed_b = tr_b.request_json("POST", f"{HUB_URL}{V1}/push", token=tok_b, body={
        "last_pulled_cursor": b_cursor_after_seed,
        "changes": [b_task_from_old_schema, b_loosen_grant, b_edit_preserving_newer],
    })
    assert st == 200 and pushed_b["applied"] == 3 and not pushed_b["errors"] and not pushed_b["conflicts"], pushed_b

    # Hub state after mixed-version exchange:
    # - Device B's offline insert (omitting auto timestamps & newer fields) succeeded with defaults.
    b_inserted = Task.objects.get(pk=pk_for_uuid(Task, uuid.UUID(b_offline_task_uuid)))
    assert b_inserted.title == "Created offline by Device B on v(N)" and b_inserted.updated_at is not None
    # - Device B's older-schema edit did NOT blank out b_only_task's newer rationale field.
    b_only_task.refresh_from_db()
    assert b_only_task.description == "Offline note from v(N)" and b_only_task.rationale == "Keep this newer rationale"
    # - Safety merge: Device A's REVOKED grant beat Device B's APPROVED push.
    grant.refresh_from_db()
    assert grant.status == UseGrant.Status.REVOKED
    # - Immutable blob untouched.
    blob.refresh_from_db()
    assert vault.verify(blob)

    # Export the full hub snapshot as seen by a third reader (neither A nor B excluded by origin_replica).
    dev_reader, _ = SyncDevice.mint("Snapshot reader", uuid.uuid4(), staff.user)
    full_snapshot = serializer.export_changes(dev_reader, since=0, limit=500)["changes"]
    shared_task_uuid = str(uuid_for(shared_task))
    expected_task_uuids = {
        shared_task_uuid,
        a_new_task_uuid,
        b_offline_task_uuid,
        str(uuid_for(b_only_task)),
    }
    blob_sha = blob.sha256

    # Simulate Device B's local state before pulling (without global TRUNCATE so concurrent DB tests cannot deadlock).
    task_changes = [c for c in full_snapshot if c["uuid"] in expected_task_uuids]
    grant_change = next(c for c in full_snapshot if c["uuid"] == str(uuid_for(grant)))
    Task.objects.filter(proceeding=case).delete()
    SyncIdentity.objects.filter(uuid__in=list(expected_task_uuids)).delete()
    SyncChange.objects.filter(row_uuid__in=list(expected_task_uuids)).delete()
    UseGrant.objects.filter(pk=grant.pk).update(status=UseGrant.Status.APPROVED)
    _pair_spoke(staff.user)

    # Phase 2 pull on Device B (v(N)): unknown table row + extra fields + converged task/grant rows.
    page_1 = [
        {
            "seq": 1,
            "op": "U",
            "table": "future_v2_timeline_pin",
            "model": "future.TimelinePin",
            "class": "mutable",
            "uuid": str(uuid.uuid4()),
            "fields": {"label": "Skipped cleanly on v(N)"},
        },
        *[
            {**c, "seq": i + 2, "fields": {**c["fields"], "v2_extra_col": "ok"}}
            for i, c in enumerate([*task_changes, grant_change])
        ],
    ]
    # Phase 3 pull after Device B upgrades to v(N+1): a follow-up update to shared_task arrives on page 2.
    shared_change = next(c for c in task_changes if c["uuid"] == shared_task_uuid)
    page_2 = [
        {
            **shared_change,
            "seq": 999,
            "fields": {
                **shared_change["fields"],
                "title": "Converged after B upgraded",
            },
        },
    ]

    # Pull page 1 while B is on v(N).
    res_p1 = client.pull_once(user=staff.user, transport=_PagedHub([page_1]))
    assert res_p1["status"] == SyncPeer.Status.SYNCED, res_p1
    assert res_p1["errors"] == [] and res_p1["integrity_alarms"] == []
    assert res_p1["skipped"] >= 1  # the unknown future_v2_timeline_pin row
    assert SyncPeer.objects.get().last_cursor == 1

    # Pull page 2 after B upgrades to v(N+1): cursor advances to 2 and all records converge.
    res_p2 = client.pull_once(user=staff.user, transport=_PagedHub([page_1, page_2]))
    assert res_p2["status"] == SyncPeer.Status.SYNCED, res_p2
    assert res_p2["errors"] == [] and res_p2["integrity_alarms"] == []
    assert SyncPeer.objects.get().last_cursor == 2

    converged_uuids = {str(uuid_for(t)) for t in Task.objects.filter(proceeding=case)}
    assert expected_task_uuids <= converged_uuids
    converged_shared = Task.objects.get(pk=pk_for_uuid(Task, uuid.UUID(shared_task_uuid)))
    assert converged_shared.title == "Converged after B upgraded"
    assert converged_shared.rationale == "Added by Device A on v(N+1)"
    grant.refresh_from_db()
    assert grant.status == UseGrant.Status.REVOKED
    assert Blob.objects.filter(sha256=blob_sha).exists()
    assert vault.verify(Blob.objects.get(sha256=blob_sha))
    assert not SyncConflict.objects.exists()


def test_chained_waiting_parents_release_in_single_pull_after_upgrade(staff):
    """If a grandchild is held before its parent (C waits on B, B waits on A), A arriving releases both."""
    case = _case("CHAIN1")
    party = Party.objects.create(name="Chain Party", kind="person")
    role = ProceedingParty.objects.create(proceeding=case, party=party, role="plaintiff", side="ours")
    claim = ClaimIssue.objects.create(proceeding=case, local_id="C1", title="Chained claim", advanced_by=role)

    c_case = _wire_change(case, seq=1)
    c_party = _wire_change(party, seq=2)
    c_role = _wire_change(role, seq=3)
    c_claim = _wire_change(claim, seq=4)
    uuids = [uuid_for(obj) for obj in (case, party, role, claim)]
    ClaimIssue.objects.filter(pk=claim.pk).delete()
    ProceedingParty.objects.filter(pk=role.pk).delete()
    Party.objects.filter(pk=party.pk).delete()
    Proceeding.objects.filter(pk=case.pk).delete()
    SyncIdentity.objects.filter(uuid__in=uuids).delete()
    SyncChange.objects.filter(row_uuid__in=uuids).delete()

    # Arrive out of order: claim (needs case+role) first, then role (needs case+party), then case+party.
    first = applier.apply_batch([c_claim], default_user=staff.user)
    assert first["held"] == 1 and not first["errors"]
    second = applier.apply_batch([c_role], default_user=staff.user)
    assert second["held"] == 1 and not second["errors"]
    assert not ClaimIssue.objects.exists() and not ProceedingParty.objects.exists()

    # Now parents arrive in one batch: release_held loops and releases BOTH role and claim immediately.
    third = applier.apply_batch([c_case, c_party], default_user=staff.user)
    assert third["errors"] == [] and third["held"] == 0, third
    assert Proceeding.objects.filter(code="CHAIN1").exists()
    assert ProceedingParty.objects.exists()
    assert ClaimIssue.objects.filter(title="Chained claim").exists()
    assert not SyncConflict.objects.filter(device__isnull=True, status=SyncConflict.Status.PENDING).exists()
