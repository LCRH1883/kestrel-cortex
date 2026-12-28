"""Replay a desktop acceptance against an independently rejected server review."""

from uuid import uuid4

import pytest
from django.db import transaction

from caseorg_core.ai.services.proposals import accept_proposal, reject_proposal
from caseorg_core.documents.models import UseGrant
from caseorg_core.review.grants import revoke
from caseorg_core.sync import applier, conflicts, identity, push, rows, serializer
from caseorg_core.sync.models import SyncConflict, SyncDevice
from .models import EvidenceUse
from .services import scoped_uses
from .test_evidence_link_proposals import linkage, propose  # noqa: F401
from .tests import client, procs, source, user  # noqa: F401

pytestmark = pytest.mark.django_db


def wire(obj):
    return {
        "table": obj._meta.db_table, "model": obj._meta.label, "op": "U",
        "uuid": str(identity.uuid_for(obj)), "fields": rows.encode_row(obj, rows.UuidCache()),
    }


def test_rejected_on_hub_suppresses_offline_result_and_archives_desktop_use(user, linkage):  # noqa: F811
    case, _, _, acquisition = linkage
    proposal = propose(user, linkage)
    device, _ = SyncDevice.mint("Test desktop", uuid4(), user)
    cursor = serializer.latest_cursor()
    with transaction.atomic():
        accepted, result = accept_proposal(proposal, user)
        desktop = [wire(EvidenceUse.objects.get(pk=result["id"])), wire(accepted)]
        transaction.set_rollback(True)
    proposal.refresh_from_db()
    rejected = reject_proposal(proposal, user)
    server = wire(rejected)
    for _ in range(2):
        result = push.receive(device, desktop, cursor)
        assert not result["errors"] and not result["integrity_alarms"], result
        assert len(result["conflicts"]) == 1
        assert not EvidenceUse.objects.filter(proceeding=case).exists()
    conflict = SyncConflict.objects.get(device=device)
    visible = conflicts.describe(conflict, user)
    assert visible["protected_review"] and visible["desktop_fields"]["status"] == "accepted"

    # Reconstruct the offline copy, then apply the server's rejection twice.
    with transaction.atomic():
        assert not applier.apply_batch(desktop, default_user=user)["errors"]
        assert scoped_uses(case).count() == 1
        for _ in range(2):
            assert not applier.apply_batch([server], default_user=user)["errors"]
            assert not scoped_uses(case).exists()
            assert EvidenceUse.objects.get(proceeding=case).review_status == EvidenceUse.ReviewStatus.CONFLICT
        transaction.set_rollback(True)
    revoke(UseGrant.objects.get(acquisition=acquisition, proceeding=case), reason="Synthetic change", user=user)
    hidden = conflicts.describe(conflict, user)
    assert hidden["withheld"] and not hidden["server_fields"] and not hidden["desktop_fields"]


def test_grant_revoked_while_desktop_was_offline_blocks_both_writes(user, linkage):  # noqa: F811
    case, _, _, acquisition = linkage
    proposal = propose(user, linkage)
    device, _ = SyncDevice.mint("Test desktop", uuid4(), user)
    cursor = serializer.latest_cursor()
    with transaction.atomic():
        accepted, result = accept_proposal(proposal, user)
        desktop = [wire(EvidenceUse.objects.get(pk=result["id"])), wire(accepted)]
        transaction.set_rollback(True)
    revoke(UseGrant.objects.get(acquisition=acquisition, proceeding=case), reason="Synthetic change", user=user)
    result = push.receive(device, desktop, cursor)
    assert len(result["errors"]) == 2, result
    assert not EvidenceUse.objects.filter(proceeding=case).exists()
    proposal.refresh_from_db()
    assert proposal.status == "pending"


@pytest.mark.parametrize("hub_direction", [None, "supports", "contradicts"])
def test_desktop_review_reconciles_with_hub(user, linkage, hub_direction):  # noqa: F811
    case, _, _, _ = linkage
    proposal = propose(user, linkage)
    device, _ = SyncDevice.mint("Test desktop", uuid4(), user)
    cursor = serializer.latest_cursor()
    with transaction.atomic():
        accepted, result = accept_proposal(proposal, user, edited_payload={"role": "supports"})
        desktop = [wire(EvidenceUse.objects.get(pk=result["id"])), wire(accepted)]
        transaction.set_rollback(True)
    proposal.refresh_from_db()
    if hub_direction:
        accept_proposal(proposal, user, edited_payload={"role": hub_direction})
    for _ in range(2):
        result = push.receive(device, desktop, cursor)
        assert not result["errors"] and not result["integrity_alarms"], result
        assert len(result["conflicts"]) == (2 if hub_direction == "contradicts" else 0), result
        proposal.refresh_from_db()
        assert proposal.status == "accepted"
        use = scoped_uses(case).get()
        assert str(identity.uuid_for(use)) == proposal.created_object_id
        assert use.direction == proposal.payload["role"] == (hub_direction or "supports")


@pytest.mark.parametrize("decision", ["pending", "desktop", "server", "both", "opposite"])
def test_independent_review_delivery_across_page_boundaries(user, client, linkage, decision):  # noqa: F811
    from caseorg_legal.analysis.models import LinkBasis
    from .tests import anchor

    case, fact, original, _ = linkage
    second = anchor(client)
    assert original != second
    device, _ = SyncDevice.mint("Test desktop", uuid4(), user)
    cursor = serializer.latest_cursor()
    with transaction.atomic():
        desktop = propose(user, linkage, anchor_id=second)
        basis = wire(desktop.evidence_link_basis)
        outcome = []
        if decision in ("desktop", "both", "opposite"):
            desktop, result = accept_proposal(desktop, user, edited_payload={"role": "supports"})
            outcome.append(wire(EvidenceUse.objects.get(pk=result["id"])))
        pages = [wire(desktop), basis, *outcome]
        transaction.set_rollback(True)
    hub = propose(user, linkage)
    if decision in ("server", "both", "opposite"):
        hub, _ = accept_proposal(hub, user, edited_payload={
            "role": "contradicts" if decision == "opposite" else "supports",
        })
    for change in pages:
        for _ in range(2):  # response lost after commit, same cursor
            result = push.receive(device, [change], cursor)
            assert not result["errors"] and not result["integrity_alarms"], result
            assert bool(result["conflicts"]) == (decision == "opposite" and change != basis), result
    hub.refresh_from_db()
    assert LinkBasis.objects.get(proposition=fact).anchor_id == original
    uses = scoped_uses(case, proposition=fact)
    if decision == "pending":
        assert hub.status == "pending" and not uses.exists()
    else:
        assert hub.status == "accepted"
        assert uses.get().anchor_id == original
        assert uses.get().direction == ("contradicts" if decision == "opposite" else "supports")
    assert SyncConflict.objects.filter(device=device).count() == (2 if decision == "opposite" else 0)
    if decision == "opposite":
        from caseorg_legal.analysis.services import link_conflicts

        conflict = SyncConflict.objects.get(device=device, table_name=EvidenceUse._meta.db_table)
        assert conflict.server_fields["anchor"] != conflict.desktop_fields["anchor"]
        assert link_conflicts.describe(conflict, user)["desktop"] == "Supports"


def test_basis_replay_rejects_a_different_passage_or_copy(user, client, linkage):  # noqa: F811
    from caseorg_core.citations.models import Anchor

    case, _, _, acquisition = linkage
    proposal = propose(user, linkage)
    device, _ = SyncDevice.mint("Test desktop", uuid4(), user)
    basis = wire(proposal.evidence_link_basis)
    response = client.post("/api/proceedings/C1/anchors", {
        "label": "EV-8001", "version": 1, "page": 1, "start": 0, "end": 8,
    }, format="json")
    assert response.status_code == 201
    other = Anchor.objects.get(pk=response.json()["id"])
    other_copy = acquisition.evidence_item.acquisitions.exclude(pk=acquisition.pk).first()
    for field, alternate in (("anchor", other), ("acquisition", other_copy)):
        tampered = {**basis, "fields": {**basis["fields"], field: str(identity.uuid_for(alternate))}}
        result = push.receive(device, [tampered], serializer.latest_cursor())
        assert result["integrity_alarms"] and not result["applied"], result
    assert not scoped_uses(case, proposition=linkage[1]).exists()


@pytest.fixture
def paired_review(user, linkage, request):  # noqa: F811
    case, _, _, _ = linkage
    proposal = propose(user, linkage)
    device, _ = SyncDevice.mint("Paired review desktop", uuid4(), user)
    cursor = serializer.latest_cursor()
    with transaction.atomic():
        accepted, result = accept_proposal(proposal, user, edited_payload={"role": "supports", "note": "Desktop note"})
        desktop = [wire(EvidenceUse.objects.get(pk=result["id"])), wire(accepted)]
        transaction.set_rollback(True)
    proposal.refresh_from_db()
    hub_role = getattr(request, "param", "contradicts")
    proposal, result = accept_proposal(proposal, user, edited_payload={"role": hub_role, "note": "Hub note"})
    use = EvidenceUse.objects.get(pk=result["id"], proceeding=case)
    pushed = push.receive(device, desktop, cursor)
    assert not pushed["errors"] and not pushed["integrity_alarms"], pushed
    assert len(pushed["conflicts"]) == 2, pushed
    return proposal, use, list(SyncConflict.objects.filter(device=device).order_by("pk"))


@pytest.mark.parametrize("choice", ["keep_server", "apply_desktop"])
@pytest.mark.parametrize("paired_review", ["contradicts", "supports"], indirect=True, ids=["different-direction", "note-only"])
def test_resolve_paired_review_preserves_source_and_attribution(user, paired_review, choice):
    from caseorg_legal.analysis.services import link_conflicts

    proposal, use, pair = paired_review
    review = link_conflicts.describe(pair[0], user)
    assert review == link_conflicts.describe(pair[1], user)
    assert review["server"] == f"{use.get_direction_display()} · Hub note"
    assert review["desktop"] == "Supports · Desktop note"
    assert set(link_conflicts.resolve(pair[1], user, choice, review["token"])) == {c.pk for c in pair}

    new_proposal, new_use = type(proposal).objects.get(pk=proposal.pk), EvidenceUse.objects.get(pk=use.pk)
    expected = ("supports", "Desktop note") if choice == "apply_desktop" else (use.direction, "Hub note")
    assert (new_use.direction, new_use.explanation) == expected
    assert (new_proposal.payload["role"], new_proposal.payload["note"]) == expected
    assert new_proposal.created_summary["direction"] == expected[0]
    assert new_proposal.created_object_id == proposal.created_object_id
    assert new_proposal.reviewed_at == proposal.reviewed_at
    assert new_proposal.reviewed_by_id == proposal.reviewed_by_id
    assert (new_use.anchor_id, new_use.acquisition_id, new_use.author_id) == (
        use.anchor_id, use.acquisition_id, use.author_id,
    )
    for conflict in pair:
        conflict.refresh_from_db()
        assert conflict.status == choice and conflict.resolved_by == user and conflict.resolved_at


@pytest.mark.parametrize("change", ["snapshot", "live", "grant"])
def test_paired_review_refuses_stale_or_withheld_selection(user, linkage, paired_review, change):  # noqa: F811
    from caseorg_legal.analysis.services import link_conflicts

    proposal, use, pair = paired_review
    review = link_conflicts.describe(pair[0], user)
    if change == "snapshot":
        pair[1].desktop_fields["created_at"] = "different snapshot"
        pair[1].save(update_fields=["desktop_fields"])
    elif change == "live":
        EvidenceUse.objects.filter(pk=use.pk).update(explanation="Later edit")
    else:
        case, _, _, acquisition = linkage
        revoke(UseGrant.objects.get(acquisition=acquisition, proceeding=case), reason="Synthetic change", user=user)
    with pytest.raises(conflicts.CannotResolve):
        link_conflicts.resolve(pair[0], user, "apply_desktop", review["token"])
    assert SyncConflict.objects.filter(pk__in=review["ids"], status=SyncConflict.Status.PENDING).count() == 2
    proposal.refresh_from_db()
    use.refresh_from_db()
    assert proposal.payload == {"link_basis": 1, "role": "contradicts", "note": "Hub note"}
    assert use.direction == "contradicts"
