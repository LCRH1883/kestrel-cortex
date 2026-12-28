"""Cross-page legacy replay with unchanged local identities and real PostgreSQL triggers."""

from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from django.db import connection, transaction

from caseorg_core.ai.models import Proposal
from caseorg_core.ai.services.proposals import accept_proposal
from caseorg_core.sync import aliases, applier, identity, push, rows, serializer
from caseorg_core.sync.export_scope import ExportScope
from caseorg_core.sync.models import SyncChange, SyncDevice, SyncIdentityAlias
from caseorg_legal.analysis.models import LinkBasis
from caseorg_legal.analysis.services import link_basis_sync

from . import evidence_link_proposals
from .models import EvidenceUse
from .test_evidence_link_proposals import linkage, propose  # noqa: F401
from .tests import client, procs, source, user  # noqa: F401


def wire(obj, user):
    change = {"uuid": str(identity.uuid_for(obj)), "op": "U", "table": obj._meta.db_table,
              "model": obj._meta.label, "fields": rows.encode_row(obj, rows.UuidCache())}
    assert link_basis_sync.prepare(obj, None, ExportScope(user), rows.UuidCache(), change)
    assert "evidence_link_identity" in change
    return change


@pytest.mark.django_db
@pytest.mark.parametrize("incoming", ["push", "pull"])
def test_historical_ids_survive_duplicate_review_in_separate_pages(user, linkage, incoming):  # noqa: F811
    device, _ = SyncDevice.mint("Legacy desktop", uuid4(), user)
    cursor = serializer.latest_cursor()
    with transaction.atomic():
        with connection.cursor() as cur:
            cur.execute("SELECT caseorg_uuid_v7(), caseorg_uuid_v7()")
            historical = cur.fetchone()
        with patch.object(evidence_link_proposals, "evidence_link_uuids", return_value=historical):
            peer = propose(user, linkage)
        pages = [wire(peer, user), wire(peer.evidence_link_basis, user)]
        peer, result = accept_proposal(peer, user)
        pages.extend([wire(EvidenceUse.objects.get(pk=result["id"]), user), wire(peer, user)])
        transaction.set_rollback(True)

    local = propose(user, linkage)
    basis = local.evidence_link_basis
    before = identity.uuid_for(local), identity.uuid_for(basis)
    assert before != historical
    for page in pages:
        for _ in range(2):
            if incoming == "push":
                result = push.receive(device, [page], cursor)
                assert not result["conflicts"], result
            else:
                result = applier.apply_batch([page], default_user=user, replica=device.replica_uuid)
            assert result["applied"] == 1 and not result["errors"] and not result["integrity_alarms"], result
    local.refresh_from_db()
    assert local.status == "accepted"
    assert (identity.uuid_for(local), identity.uuid_for(basis)) == before
    assert Proposal.objects.filter(proceeding=local.proceeding, payload__link_basis=1).count() == 1
    assert LinkBasis.objects.get(proposal=local) == basis
    use = EvidenceUse.objects.get(proposition=basis.proposition)
    assert str(identity.uuid_for(use)) == local.created_object_id
    assert SyncIdentityAlias.objects.filter(replica_uuid=device.replica_uuid).count() == 3
    for obj, page in zip((local, basis, use), pages[:3], strict=True):
        assert aliases.referenced_pk(type(obj), UUID(page["uuid"]), device.replica_uuid) == obj.pk
        assert aliases.referenced_pk(type(obj), UUID(page["uuid"]), uuid4()) is None


@pytest.mark.django_db
@pytest.mark.parametrize("incoming", ["push", "pull"])
def test_historical_result_is_a_reference_not_an_alias(user, linkage, incoming):  # noqa: F811
    from caseorg_core.sync import hooks
    from caseorg_legal.analysis.services import legacy_link_sync

    device, _ = SyncDevice.mint("Upgraded desktop", uuid4(), user)
    cursor = serializer.latest_cursor()
    with transaction.atomic():
        with connection.cursor() as cur:
            cur.execute("SELECT caseorg_uuid_v7(), caseorg_uuid_v7(), caseorg_uuid_v7()")
            old_proposal, old_basis, old_use = cur.fetchone()
        with patch.object(evidence_link_proposals, "evidence_link_uuids", return_value=(old_proposal, old_basis)):
            peer = propose(user, linkage)
        with patch.object(evidence_link_proposals, "review_use_uuid", return_value=old_use):
            accepted, result = accept_proposal(peer, user)
        review = wire(accepted, user)
        first_seq = SyncChange.objects.filter(row_uuid=old_proposal).first().seq
        early, = serializer.export_local_changes(user, since=first_seq - 1, limit=1)["changes"]
        basis = wire(peer.evidence_link_basis, user)
        use = EvidenceUse.objects.get(pk=result["id"])
        original = {"uuid": str(old_use), "op": "U", "table": EvidenceUse._meta.db_table,
                    "model": EvidenceUse._meta.label, "fields": rows.encode_row(use, rows.UuidCache())}
        transaction.set_rollback(True)

    local = propose(user, linkage)
    assert not hooks.supports_batch([review], set(hooks.capabilities()) - {"evidence-use-reference-v1"})
    assert review[legacy_link_sync.MARKER]["reference"] == str(old_use)
    assert early[legacy_link_sync.MARKER]["later_review"] is True

    def apply(changes):
        if incoming == "push":
            return push.receive(device, changes, cursor)
        return applier.apply_batch(changes, default_user=user, replica=device.replica_uuid)

    # Refuse an unrelated ID before it can be persisted on the accepted review.
    wrong = {**review, "fields": {**review["fields"], "created_object_id": str(old_basis)}}
    assert apply([wrong])["integrity_alarms"]
    if incoming == "pull":
        # Outbox inserts serialize the latest state, even if the use and approval
        # update are on later pages. This earlier page may advance safely.
        deferred = apply([early])
        assert deferred["skipped"] == 1 and not deferred["integrity_alarms"] and not deferred["errors"]
    local.refresh_from_db()
    assert local.status == Proposal.Status.PENDING
    for _ in range(2):
        response = apply([review, basis, original])
        assert not response["errors"] and not response["integrity_alarms"], response
        assert response["applied"] == 3, response
        local.refresh_from_db()
        assert local.status == Proposal.Status.ACCEPTED
        assert local.created_object_id == str(old_use)
        use = EvidenceUse.objects.get(proposition=linkage[1])
        assert identity.uuid_for(use) == old_use
        assert evidence_link_proposals.resolve_review_result(local) == str(use.pk)
        assert not SyncIdentityAlias.objects.filter(remote_uuid=old_use).exists()


@pytest.mark.django_db
def test_independent_historical_use_cannot_duplicate_or_replace_manual_link(user, client, linkage):  # noqa: F811
    from caseorg_core.citations.models import Anchor

    from .services import create_use
    from .tests import anchor

    case, fact, original_id, copy = linkage
    other_id = anchor(client)
    device, _ = SyncDevice.mint("Historical copy", uuid4(), user)
    cursor = serializer.latest_cursor()
    with transaction.atomic():
        old = create_use(
            proceeding=case, proposition=fact, anchor=Anchor.objects.get(pk=other_id),
            acquisition_id=copy.pk, direction="context", explanation="Other note", user=user,
        )
        change = {"uuid": str(identity.uuid_for(old)), "op": "U", "table": EvidenceUse._meta.db_table,
                  "model": EvidenceUse._meta.label, "fields": rows.encode_row(old, rows.UuidCache())}
        transaction.set_rollback(True)
    manual = create_use(
        proceeding=case, proposition=fact, anchor=Anchor.objects.get(pk=original_id),
        acquisition_id=copy.pk, direction="supports", explanation="Original note", user=user,
    )
    assert push.receive(device, [change], cursor)["integrity_alarms"]
    # A pull keeps the other link aside (superseded, with a waiting record) instead of blocking the page; it
    # neither duplicates nor replaces the manual link until a person keeps both on the server.
    pulled = applier.apply_batch([change], default_user=user, replica=device.replica_uuid)
    assert not pulled["integrity_alarms"] and not pulled["errors"], pulled
    retained = EvidenceUse.objects.get(proposition=fact, review_status__in=["draft", "reviewed"])
    assert retained.pk == manual.pk and retained.explanation == "Original note"
    held = EvidenceUse.objects.get(proposition=fact, review_status="conflict")
    assert str(identity.uuid_for(held)) == change["uuid"]
    assert not SyncIdentityAlias.objects.filter(remote_uuid=change["uuid"]).exists()
