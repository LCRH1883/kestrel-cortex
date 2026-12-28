"""Sync S3 rules: what the hub exports, and how a desktop merges what it pulls. Synthetic data only."""

import io
import uuid
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from caseorg_core.ai.models import AgentRun, AiProfile, AiQuestion, Proposal
from caseorg_core.cases.models import ClaimIssue, Party, Proceeding
from caseorg_core.documents import fixtures, vault
from caseorg_core.documents.intake import import_file
from caseorg_core.documents.models import EvidenceLink, UseGrant
from caseorg_core.review.models import PrivilegeAssessment, Restriction
from caseorg_core.sync import applier, hooks, rows, safety_merge, serializer
from caseorg_core.sync.identity import uuid_for
from caseorg_core.sync.models import SyncCasePolicy, SyncChange, SyncDevice
from caseorg_core.sync.s3_testing import SPOKE

pytestmark = pytest.mark.django_db


@pytest.fixture
def user():
    return get_user_model().objects.create_superuser("sync-owner", password="a-long-test-password")


@pytest.fixture
def device(user):
    return SyncDevice.mint("Laptop", SPOKE, user)[0]


def _case(code):
    return Proceeding.objects.create(code=code, court_file_number=f"F-{code}", court="Test court", title=code)


def _import(user, proceeding, text="Synthetic letter"):
    return import_file(user=user, stream=io.BytesIO(fixtures.text_pdf([[text]])), filename=f"{text}.pdf",
                       proceeding=proceeding, request_id=uuid.uuid4().hex, synthetic=True)


def _export(device, **kw):
    return serializer.export_changes(device, since=0, limit=500, **kw)


def _uuids(batch) -> set[str]:
    return {c["uuid"] for c in batch["changes"]}


def _change(obj, **fields) -> dict:
    """An upsert of ``obj`` as the hub would send it, with some fields changed."""
    model = type(obj)
    return {"seq": 1, "op": "U", "table": model._meta.db_table, "model": model._meta.label,
            "uuid": str(uuid_for(obj)), "fields": {**rows.encode_row(obj, rows.UuidCache()), **fields}}


# --------------------------------------------------------------------------- export shape


def test_events_collapse_to_one_change_per_row(device):
    party = Party.objects.create(name="One", kind="person")
    party.name = "Two"
    party.save()
    batch = _export(device)
    mine = [c for c in batch["changes"] if c["uuid"] == str(uuid_for(party))]
    assert len(mine) == 1 and mine[0]["op"] == "U" and mine[0]["fields"]["name"] == "Two"
    assert mine[0]["class"] == "mutable" and "id" not in mine[0]["fields"]

    gone = str(uuid_for(party))
    party.delete()
    mine = [c for c in _export(device)["changes"] if c["uuid"] == gone]
    assert [c["op"] for c in mine] == ["D"] and "fields" not in mine[0]

    first = serializer.export_changes(device, since=0, limit=1)
    assert first["has_more"] is True and first["next_cursor"] == SyncChange.objects.order_by("seq").first().seq


def test_local_fields_are_never_exported_or_overwritten(user, device):
    case = _case("LF1")
    profile = AiProfile.objects.create(name="Local model", kind=AiProfile.Kind.LOCAL_OLLAMA, destination="local_ai",
                                       model_id="m")
    question = AiQuestion.objects.create(proceeding=case, profile=profile, user=user, question="What?")
    run = AgentRun.objects.create(run_id="run_s3_local", proceeding=case, user=user, agent_id="claude",
                                  prompt="Find claims")
    proposal = Proposal.objects.create(proceeding=case, run=run, kind=Proposal.Kind.CLAIM, title="A claim",
                                       created_by=user)
    blob = _import(user, case).version.blob
    batch = _export(device)
    by_uuid = {c["uuid"]: c for c in batch["changes"]}
    assert "profile" not in by_uuid[str(uuid_for(question))]["fields"]
    assert "run" not in by_uuid[str(uuid_for(proposal))]["fields"]
    assert "volume" not in by_uuid[str(uuid_for(blob))]["fields"]
    assert by_uuid[str(uuid_for(question))]["fields"]["user"] == {"username": "sync-owner"}

    forged = str(uuid.uuid4())
    summary = applier.apply_batch([_change(question, profile=forged),
                                   _change(proposal, title="Edited on the server", run=None)], default_user=user)
    assert summary["applied"] == 2 and summary["integrity_alarms"] == []
    question.refresh_from_db()
    proposal.refresh_from_db()
    assert question.profile == profile and proposal.run == run and proposal.title == "Edited on the server"


# --------------------------------------------------------------------------- merge rules


def test_a_different_immutable_row_raises_an_alarm_and_is_kept(user):
    blob, _ = vault.commit(vault.receive(io.BytesIO(b"immutable bytes")), "text/plain")
    same = applier.apply_batch([_change(blob)])
    assert same["applied"] == 1 and same["integrity_alarms"] == []
    changed = applier.apply_batch([_change(blob, size=999, media_type="application/pdf")])
    assert changed["skipped"] == 1 and len(changed["integrity_alarms"]) == 1
    alarm = changed["integrity_alarms"][0]
    assert alarm["model"] == "documents.Blob" and set(alarm["fields"]) == {"size", "media_type"}
    blob.refresh_from_db()
    assert blob.size == len(b"immutable bytes") and blob.media_type == "text/plain"


def test_stricter_safety_state_wins(user):
    case = _case("SF1")
    result = _import(user, case)
    grant = UseGrant.objects.get(acquisition=result.acquisition)
    UseGrant.objects.filter(pk=grant.pk).update(status=UseGrant.Status.REVOKED)
    grant.refresh_from_db()
    applier.apply_batch([_change(grant, status="approved")], default_user=user)
    grant.refresh_from_db()
    assert grant.status == UseGrant.Status.REVOKED  # never loosened
    UseGrant.objects.filter(pk=grant.pk).update(status=UseGrant.Status.APPROVED)
    applier.apply_batch([_change(grant, status="revoked")], default_user=user)
    grant.refresh_from_db()
    assert grant.status == UseGrant.Status.REVOKED  # tightened

    item = result.acquisition.evidence_item
    sealed = Restriction.objects.create(item=item, category=Restriction.Category.SEALED, created_by=user)
    lifted = _change(sealed, active=False, lifted_at=timezone.now().isoformat(), category="private",
                     lift_reason="Order varied")
    applier.apply_batch([lifted], default_user=user)
    sealed.refresh_from_db()
    assert sealed.active and sealed.lifted_at is None and sealed.category == Restriction.Category.SEALED

    other = Restriction.objects.create(item=item, category=Restriction.Category.PRIVATE, created_by=user,
                                       active=False, lifted_at=timezone.now())
    applier.apply_batch([_change(other, active=True, lifted_at=None)], default_user=user)
    other.refresh_from_db()
    assert other.active and other.lifted_at is None  # nobody is named as having lifted it: active wins


def _seal(user, code, **fields):
    item = _import(user, _case(code)).acquisition.evidence_item
    return Restriction.objects.create(item=item, category=Restriction.Category.SEALED, created_by=user, **fields)


def test_a_lift_by_staff_reaches_this_copy_and_is_final(user):
    sealed = _seal(user, "LF1")
    at = timezone.now()
    lift = _change(sealed, active=False, lifted_at=at.isoformat(), lifted_by={"username": user.username},
                   lift_reason="Order varied", category="private")
    applier.apply_batch([lift], default_user=user)
    sealed.refresh_from_db()
    assert not sealed.active and sealed.lifted_at == at and sealed.lifted_by == user
    assert sealed.lift_reason == "Order varied" and sealed.category == Restriction.Category.SEALED

    applier.apply_batch([_change(sealed, active=True, lifted_at=None, lifted_by=None, lift_reason="")],
                        default_user=user)
    sealed.refresh_from_db()
    assert not sealed.active and sealed.lift_reason == "Order varied"  # an older copy cannot bring it back

    later = _change(sealed, lifted_at=(at + timedelta(hours=1)).isoformat(), lift_reason="Second")
    earlier = _change(sealed, lifted_at=(at - timedelta(hours=1)).isoformat(), lift_reason="First")
    applier.apply_batch([later], default_user=user)
    sealed.refresh_from_db()
    assert sealed.lift_reason == "Order varied"
    applier.apply_batch([earlier], default_user=user)
    sealed.refresh_from_db()
    assert sealed.lift_reason == "First"  # of two lifts, every copy keeps the earlier


@pytest.mark.parametrize("who", ["not staff", "left", "paired by someone who is not staff", "nobody", "no time"])
def test_any_other_lift_does_not_loosen_this_copy(user, who):
    sealed = _seal(user, "LF2")
    plain = get_user_model().objects.create_user("plain", password="a-long-test-password")
    left = get_user_model().objects.create_superuser("left", password="a-long-test-password", is_active=False)
    by = {"not staff": plain, "left": left}.get(who, user)
    lift = _change(sealed, active=False, lifted_at=None if who == "no time" else timezone.now().isoformat(),
                   lifted_by=None if who == "nobody" else {"username": by.username}, lift_reason="Try")
    applier.apply_batch([lift], default_user=plain if who.startswith("paired") else user)
    sealed.refresh_from_db()
    assert sealed.active and sealed.lifted_at is None and sealed.lift_reason == ""


def test_privilege_marks_and_inbox_merge_rules():
    removed = {"removed_at": "2026-01-01T00:00:00+00:00", "removed_by_id": 3, "reason": "new"}
    kept = safety_merge.merge("chats.ChatPrivilegeMark", {"removed_at": None}, removed)
    assert kept == {"reason": "new"}
    assert safety_merge.merge("chats.ChatPrivilegeMark", {"removed_at": "x"}, removed) == removed
    assert safety_merge.merge("review.InboxEntry", {"intake_status": "classified"},
                              {"intake_status": "unreviewed", "notes": "n"}) == {"notes": "n"}


def test_deletes_remove_mutable_rows_only(user):
    case = _case("DL1")
    claim = ClaimIssue.objects.create(proceeding=case, local_id="A1", title="Gone soon")
    blob, _ = vault.commit(vault.receive(io.BytesIO(b"kept forever")), "text/plain")
    delete = [{"seq": 1, "op": "D", "table": o._meta.db_table, "uuid": str(uuid_for(o))} for o in (claim, blob)]
    summary = applier.apply_batch(delete)
    assert summary == {"applied": 1, "skipped": 1, "held": 0, "bookkeeping": 0, "integrity_alarms": [], "errors": []}
    assert not ClaimIssue.objects.filter(pk=claim.pk).exists() and blob.__class__.objects.filter(pk=blob.pk).exists()
    assert not SyncChange.objects.filter(table_name="cases_claimissue", op="D").exists()  # not echoed


def test_a_missing_required_parent_holds_the_row(user):
    from caseorg_core.sync.models import SyncConflict

    claim = ClaimIssue.objects.create(proceeding=_case("MP1"), local_id="A1", title="Orphan")
    change = {**_change(claim, proceeding=str(uuid.uuid4())), "uuid": str(uuid.uuid4())}
    summary = applier.apply_batch([change])
    assert summary["held"] == 1 and summary["applied"] == 0 and ClaimIssue.objects.count() == 1
    held = SyncConflict.objects.filter(device__isnull=True, status=SyncConflict.Status.PENDING)
    assert any(str(f).startswith(applier.WAITS) for h in held for f in h.changed_fields)


def test_typed_links_require_a_receiver_that_preserves_the_relationship():
    generic = {"model": EvidenceLink._meta.label, "fields": {"relationship": "related"}}
    deleted = {"model": EvidenceLink._meta.label, "op": "delete"}
    typed = {**generic, "fields": {"relationship": "supports"}}
    assert hooks.supports_batch([generic, deleted], set())
    assert not hooks.supports_batch([generic, typed], set())
    assert hooks.supports_batch([generic, typed], {"evidence-relationships-v1"})
    assert "evidence-relationships-v1" in hooks.capabilities()


def test_evidence_link_created_on_both_copies_is_adopted_even_with_reversed_ids(user, device):
    case = _case("EL1")
    first = _import(user, case, "Synthetic invoice").acquisition.evidence_item
    second = _import(user, case, "Synthetic receipt").acquisition.evidence_item
    link = EvidenceLink.objects.create(proceeding=case, first=first, second=second)
    change = next(c for c in _export(device)["changes"] if c["uuid"] == str(uuid_for(link)))
    change["uuid"] = str(uuid.uuid4())
    fields, key = change["fields"], change["natural_key"]
    assert fields["relationship"] == "related"
    fields["first"], fields["second"] = fields["second"], fields["first"]
    fields["relationship"] = "supports"
    key["first_uuid"], key["second_uuid"] = key["second_uuid"], key["first_uuid"]
    result = applier.apply_batch([change], default_user=user)
    assert result["applied"] == 1 and not result["errors"]
    assert EvidenceLink.objects.get().pk == link.pk and str(uuid_for(link)) == change["uuid"]
    assert EvidenceLink.objects.get().relationship == "supported_by"
    fields["relationship"] = "has_attachment"
    assert applier.apply_batch([change], default_user=user)["applied"] == 1
    assert EvidenceLink.objects.get().relationship == "attachment"
    del fields["relationship"]  # A legacy sender cannot erase a type set on this copy.
    assert applier.apply_batch([change], default_user=user)["applied"] == 1
    assert EvidenceLink.objects.get().relationship == "attachment"
    Restriction.objects.create(item=first, category=Restriction.Category.SEALED, created_by=user)
    assert change["uuid"] not in _uuids(_export(device))


# --------------------------------------------------------------------------- policy filtering


def test_case_policy_privilege_and_sealing_filter_the_export(user, device):
    local_only, shared = _case("LO1"), _case("SH1")
    SyncCasePolicy.objects.create(proceeding_uuid=uuid_for(local_only), keep_local_only=True)
    claim_local = ClaimIssue.objects.create(proceeding=local_only, local_id="A1", title="Stays here")
    claim_shared = ClaimIssue.objects.create(proceeding=shared, local_id="A1", title="Travels")
    privileged = _import(user, shared, "Privileged note").acquisition.evidence_item
    PrivilegeAssessment.objects.create(item=privileged, state=PrivilegeAssessment.State.ASSERTED, reviewer=user,
                                       reviewed_at=timezone.now())
    sealed_result = _import(user, shared, "Sealed affidavit")
    sealed = sealed_result.acquisition.evidence_item
    Restriction.objects.create(item=sealed, category=Restriction.Category.SEALED, created_by=user)

    batch = _uuids(_export(device))
    assert str(uuid_for(local_only)) not in batch and str(uuid_for(claim_local)) not in batch
    assert {str(uuid_for(shared)), str(uuid_for(claim_shared))} <= batch
    assert str(uuid_for(privileged)) not in batch
    assert str(uuid_for(sealed)) not in batch and str(uuid_for(sealed_result.version.blob)) not in batch

    SyncCasePolicy.objects.create(proceeding_uuid=uuid_for(shared), allow_privileged_sync=True)
    exported = _export(device)
    batch = _uuids(exported)
    assert str(uuid_for(privileged)) in batch
    assert str(uuid_for(sealed)) not in batch and str(uuid_for(sealed_result.version)) not in batch
    assert sealed_result.version.blob.sha256 not in exported["blob_hashes"]

    subset = _uuids(_export(device, proceeding_uuids={uuid_for(local_only)}))
    assert str(uuid_for(claim_shared)) not in subset and str(uuid_for(claim_local)) not in subset


@pytest.mark.parametrize("target", ["item", "acquisition"])
def test_restriction_held_back_target_is_skipped_but_present_target_is_protected(user, target):
    result = _import(user, _case("RE1"))
    obj = result.acquisition if target == "acquisition" else result.acquisition.evidence_item
    restriction = Restriction.objects.create(**{target: obj}, category=Restriction.Category.SEALED, created_by=user)
    missing = _change(restriction, **{target: str(uuid.uuid4())})
    summary = applier.apply_batch([missing], default_user=user)
    assert summary["skipped"] == 1 and not summary["errors"]
    restriction.refresh_from_db()
    assert getattr(restriction, target) == obj and restriction.active
    assert applier.apply_batch([_change(restriction)], default_user=user)["applied"] == 1


def test_late_thread_and_attachment_links_only_fill_blank_references(user):
    from caseorg_core.correspondence.models import Conversation, Correspondence, EmailMessage, MimePart

    case = _case("MA1")
    original = _import(user, case)
    attachment = _import(user, case, "Attachment").acquisition.evidence_item
    thread = Conversation.objects.create()
    message = EmailMessage.objects.create(
        correspondence=Correspondence.objects.create(evidence_item=original.acquisition.evidence_item),
        native_version=original.version, parser_version="test",
    )
    part = MimePart.objects.create(message=message, path="1", role="attachment")
    for row, field, parent, other, immutable in [
        (message, "conversation", thread, Conversation.objects.create(), "parser_version"),
        (part, "child_item", attachment, original.acquisition.evidence_item, "filename"),
    ]:
        link = {field: str(uuid_for(parent))}
        bad = _change(row, **link, **{immutable: "changed"})
        assert applier.apply_batch([bad])["integrity_alarms"]
        row.refresh_from_db()
        assert getattr(row, field) is None
        for _ in range(2):
            assert applier.apply_batch([_change(row, **link)])["applied"] == 1
        for value in (None, str(uuid_for(other))):
            assert applier.apply_batch([_change(row, **{field: value})])["integrity_alarms"]
        row.refresh_from_db()
        assert getattr(row, field) == parent


def test_document_and_current_revision_arrive_together_and_replay(user, device):
    from django.core.management import call_command

    from caseorg_core.drafts.models import WorkingDocument, WorkingRevision
    from caseorg_core.drafts.services import create_document
    from caseorg_core.sync.s3_testing import wipe_synced_rows

    create_document(proceeding=_case("DR1"), user=user, title="Note", content="Example", origin="blank")
    changes = _export(device)["changes"]
    cursor = serializer.latest_cursor()
    call_command("sync_replay_links", stdout=io.StringIO())
    assert cursor == serializer.latest_cursor()
    call_command("sync_replay_links", queue=True, stdout=io.StringIO())
    replay = serializer.export_changes(device, since=cursor)["changes"]
    assert len(replay) == 1 and replay[0]["is_head"] is True
    wipe_synced_rows()
    result = applier.apply_batch(changes, default_user=user)
    assert not result["errors"] and not result["skipped"]
    assert WorkingDocument.objects.get().head == WorkingRevision.objects.get()
    wipe_synced_rows()
    prior = [change for change in changes if change["model"] != "drafts.WorkingRevision"]
    applier.apply_batch(prior, default_user=user)
    assert WorkingDocument.objects.get().head is None
    applier.apply_batch(replay, default_user=user)
    assert WorkingDocument.objects.get().head == WorkingRevision.objects.get()
