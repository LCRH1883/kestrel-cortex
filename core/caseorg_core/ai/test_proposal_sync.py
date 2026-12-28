"""Human proposal reviews must not be silently overwritten by a peer."""

import uuid
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from caseorg_core.ai.models import Proposal
from caseorg_core.cases.models import Proceeding
from caseorg_core.sync import applier, conflicts, push, rows, serializer
from caseorg_core.sync.identity import uuid_for
from caseorg_core.sync.models import SyncConflict, SyncDevice


@pytest.fixture
def reviewed_proposal(db):
    user = get_user_model().objects.create_superuser("sync-reviewer")
    proceeding = Proceeding.objects.create(
        code="REV", court_file_number="REV-1", court="Test court", title="Review test",
    )
    proposal = Proposal.objects.create(
        proceeding=proceeding,
        title="Review synthetic claim",
        kind=Proposal.Kind.CLAIM,
        status=Proposal.Status.ACCEPTED,
        created_by=user,
        reviewed_by=user,
        reviewed_at=timezone.now(),
        created_object_type="cases.ClaimIssue",
        created_object_id="17",
        review_notes="Reviewed against source.",
    )
    device, _ = SyncDevice.mint("Test desktop", uuid.uuid4(), user)
    return proposal, device


def _review_change(proposal, changes):
    return {
        "seq": 1,
        "op": "U",
        "table": proposal._meta.db_table,
        "uuid": str(uuid_for(proposal)),
        "fields": {**rows.encode_row(proposal, rows.UuidCache()), **changes},
    }


def _push_review(proposal, device, changes):
    return push.receive(device, [_review_change(proposal, changes)], serializer.latest_cursor())


@pytest.mark.parametrize(
    ("changes", "conflict_field"),
    [
        ({"status": Proposal.Status.REJECTED, "created_object_id": ""}, "status"),
        ({"review_notes": "Different review note."}, "review_notes"),
        ({"payload": {"title": "Different accepted text"}}, "payload"),
        ({"created_object_id": "29"}, "created_object_id"),
    ],
)
def test_push_conflicts_on_distinct_terminal_review(reviewed_proposal, changes, conflict_field):
    proposal, device = reviewed_proposal
    result = _push_review(proposal, device, changes)

    assert not result["errors"]
    assert not result["applied"]
    assert len(result["conflicts"]) == 1
    assert conflict_field in result["conflicts"][0]["changed_fields"]
    conflict = SyncConflict.objects.get(pk=result["conflicts"][0]["id"])
    assert conflict.desktop_fields[conflict_field] == changes[conflict_field]
    assert conflict.server_fields[conflict_field] != changes[conflict_field]
    proposal.refresh_from_db()
    assert proposal.status == Proposal.Status.ACCEPTED
    assert proposal.created_object_id == "17"


def test_matching_terminal_review_keeps_original_reviewer_and_timestamp(reviewed_proposal):
    proposal, device = reviewed_proposal
    other = get_user_model().objects.create_user("other-sync-reviewer")
    result = _push_review(proposal, device, {
        "reviewed_by": {"username": other.username},
        "reviewed_at": (proposal.reviewed_at + timedelta(minutes=5)).isoformat(),
    })

    assert not result["errors"]
    assert not result["conflicts"]
    assert result["applied"] == 1
    original_review = (proposal.reviewed_by_id, proposal.reviewed_at)
    proposal.refresh_from_db()
    assert (proposal.reviewed_by_id, proposal.reviewed_at) == original_review


def test_conflict_resolution_preserves_terminal_server_decision(reviewed_proposal):
    proposal, device = reviewed_proposal
    result = _push_review(proposal, device, {"status": Proposal.Status.REJECTED})
    conflict_id = result["conflicts"][0]["id"]

    with pytest.raises(conflicts.CannotResolve):
        conflicts.resolve(conflict_id, "apply_desktop", device.user)

    resolved = conflicts.resolve(conflict_id, "keep_server", device.user)
    assert resolved.status == SyncConflict.Status.KEEP_SERVER
    proposal.refresh_from_db()
    assert proposal.status == Proposal.Status.ACCEPTED


def test_pull_preserves_unsent_local_decision(reviewed_proposal):
    proposal, device = reviewed_proposal
    change = _review_change(proposal, {"status": Proposal.Status.REJECTED, "created_object_id": ""})

    unsent = applier.apply_batch([change], default_user=device.user, pushed_through=0)
    assert unsent["errors"]
    proposal.refresh_from_db()
    assert proposal.status == Proposal.Status.ACCEPTED

    sent = applier.apply_batch(
        [change], default_user=device.user, pushed_through=serializer.latest_cursor(),
    )
    assert not sent["errors"]
    assert sent["applied"] == 1
    proposal.refresh_from_db()
    assert proposal.status == Proposal.Status.REJECTED
