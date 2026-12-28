import pytest

from caseorg_core.ai.models import Proposal
from caseorg_core.ai.services.proposals import ProposalError, accept_proposal, list_proposals, reject_proposal, serialize_proposal
from caseorg_core.citations.models import Anchor
from caseorg_core.citations.testing import grant
from caseorg_core.documents.models import UseGrant
from caseorg_core.review import policy
from caseorg_core.review.grants import revoke
from caseorg_core.sync import hooks, identity, rows
from caseorg_core.sync.models import SyncChange
from caseorg_legal.analysis.models import FactualProposition, LinkBasis

from .evidence_link_proposals import review_use_uuid
from .models import EvidenceUse
from .proposal_handlers import propose_evidence_use
from .tests import anchor, client, procs, source, user  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def linkage(client, source, procs, user):  # noqa: F811
    proceeding = procs["C1"]
    fact = FactualProposition.objects.create(
        proceeding=proceeding, local_id="P-1709", text="The request is pending.", created_by=user,
    )
    anchor_id = anchor(client)
    return proceeding, fact, anchor_id, source[2]


def propose(user, linkage, **changes):
    proceeding, fact, anchor_id, acquisition = linkage
    values = {
        "proposition_id": fact.pk, "anchor_id": anchor_id, "acquisition_id": acquisition.pk,
        "role": "context", "title": "Review the pending request",
    }
    return propose_evidence_use(user, proceeding, **(values | changes))


def test_replay_equivalent_selection_and_accept(user, client, linkage):  # noqa: F811
    proceeding, fact, anchor_id, acquisition = linkage
    proposal = propose(user, linkage)
    second_anchor = anchor(client)
    assert second_anchor != anchor_id
    assert propose(user, linkage, anchor_id=second_anchor).pk == proposal.pk
    assert LinkBasis.objects.count() == 1
    assert EvidenceUse.objects.count() == 0
    with pytest.raises(ProposalError, match="different recommendation"):
        propose(user, linkage, role="supports")
    for destination in (policy.HOSTED_AI, policy.LOCAL_AI, policy.EXPORT_SHARED):
        assert serialize_proposal(user, proposal, destination=destination, omit_unavailable_review=True) is None
    rendered = serialize_proposal(user, proposal)
    assert rendered["payload"]["proposition_local_id"] == fact.local_id
    assert rendered["citations"][0]["anchor_id"] == anchor_id

    accepted, result = accept_proposal(proposal, user, edited_payload={"role": "supports"})
    use = EvidenceUse.objects.get(pk=result["id"])
    assert accepted.status == Proposal.Status.ACCEPTED
    assert (use.proceeding, use.proposition, use.acquisition, use.anchor_id) == (
        proceeding, fact, acquisition, anchor_id,
    )
    assert use.direction == "supports"
    assert proposal.evidence_link_basis.direction == "context"
    assert propose(user, linkage).pk == proposal.pk
    with pytest.raises(ProposalError, match="already accepted"):
        accept_proposal(proposal, user)


def test_rejects_substitution_even_with_another_eligible_copy(user, linkage):  # noqa: F811
    proceeding, _, _, acquisition = linkage
    other = grant(user, proceeding, acquisition.evidence_item, acquisition.blob)
    proposal = propose(user, linkage)
    with pytest.raises(ProposalError, match="original passage, target, and selected copy"):
        accept_proposal(proposal, user, edited_payload={"acquisition_id": other.pk})
    proposal.refresh_from_db()
    assert proposal.status == Proposal.Status.PENDING
    assert not EvidenceUse.objects.exists()


def test_independent_reviews_keep_one_sync_identity_for_the_same_proposal(user, linkage):  # noqa: F811
    from django.db import transaction

    proposal = propose(user, linkage)
    expected = review_use_uuid(proposal)
    with transaction.atomic():
        reviewed, result = accept_proposal(proposal, user, edited_payload={"role": "supports"})
        assert reviewed.created_object_id == str(expected)
        assert identity.uuid_for(EvidenceUse.objects.get(pk=result["id"])) == expected
        transaction.set_rollback(True)

    proposal.refresh_from_db()
    reviewed, result = accept_proposal(proposal, user, edited_payload={"role": "contradicts"})
    assert reviewed.created_object_id == str(expected)
    assert identity.uuid_for(EvidenceUse.objects.get(pk=result["id"])) == expected
    assert EvidenceUse.objects.get(pk=result["id"]).direction == "contradicts"
    assert SyncChange.objects.filter(
        row_uuid=expected, table_name=EvidenceUse._meta.db_table, op=SyncChange.Op.INSERT,
    ).count() == 1


def test_link_review_preserves_an_existing_use_identity_and_rejects_opposite_direction(
    user, client, linkage,  # noqa: F811
):
    from .services import create_use

    proceeding, fact, anchor_id, acquisition = linkage
    proposal = propose(user, linkage)
    equivalent_anchor_id = anchor(client)
    assert equivalent_anchor_id != anchor_id
    use = create_use(
        proceeding=proceeding, proposition=fact, anchor=Anchor.objects.get(pk=equivalent_anchor_id),
        acquisition_id=acquisition.pk, direction="context", explanation="Reviewed independently", user=user,
    )
    original_uuid = identity.uuid_for(use)
    with pytest.raises(ProposalError, match="A conflicting evidence use"):
        accept_proposal(proposal, user, edited_payload={"role": "supports"})
    proposal.refresh_from_db()
    assert proposal.status == Proposal.Status.PENDING

    reviewed, result = accept_proposal(proposal, user)
    assert reviewed.created_object_id == str(original_uuid)
    assert result["id"] == use.pk
    assert identity.uuid_for(use) == original_uuid
    assert serialize_proposal(user, reviewed)["created_object_id"] == str(use.pk)
    use.refresh_from_db()
    assert use.direction == "context"
    assert use.explanation == "Reviewed independently"


def test_review_result_uuid_must_match_the_recorded_use(user, linkage):  # noqa: F811
    from .services import create_use

    proceeding, _, anchor_id, acquisition = linkage
    proposal = propose(user, linkage)
    reviewed, result = accept_proposal(proposal, user)
    other_fact = FactualProposition.objects.create(
        proceeding=proceeding, local_id="P-1710", text="The notice was sent.", created_by=user,
    )
    unrelated = create_use(
        proceeding=proceeding, proposition=other_fact, anchor=Anchor.objects.get(pk=anchor_id),
        acquisition_id=acquisition.pk, direction="context", explanation="", user=user,
    )
    accepted_uuid = reviewed.created_object_id
    reviewed.created_object_id = str(identity.uuid_for(unrelated))
    assert serialize_proposal(user, reviewed)["created_object_id"] == ""

    reviewed.created_object_id = accepted_uuid
    EvidenceUse.objects.filter(pk=result["id"]).update(direction="contradicts")
    assert serialize_proposal(user, reviewed)["created_object_id"] == ""


def test_review_use_tombstone_cannot_be_recreated_or_leak_into_another_insert(user, linkage):  # noqa: F811
    from .services import UseError, create_use

    proceeding, fact, anchor_id, acquisition = linkage
    proposal = propose(user, linkage)
    _, result = accept_proposal(proposal, user)
    use = EvidenceUse.objects.get(pk=result["id"])
    deleted_uuid = identity.uuid_for(use)
    use.delete()

    values = {
        "proceeding": proceeding, "proposition": fact, "anchor": Anchor.objects.get(pk=anchor_id),
        "acquisition_id": acquisition.pk, "direction": "context", "explanation": "", "user": user,
    }
    with pytest.raises(UseError) as failed:
        create_use(**values, row_uuid=deleted_uuid)
    assert failed.value.status == 409
    assert not EvidenceUse.objects.exists()
    assert identity.pk_for_uuid(EvidenceUse, deleted_uuid) is None
    later_use = create_use(**values)
    assert identity.uuid_for(later_use) not in (None, deleted_uuid)


def test_revocation_keeps_source_visible_through_other_copy_but_blocks_proposal(user, linkage):  # noqa: F811
    proceeding, _, _, acquisition = linkage
    other = grant(user, proceeding, acquisition.evidence_item, acquisition.blob)
    older = propose(user, linkage, acquisition_id=other.pk)
    proposal = propose(user, linkage)
    revoke(UseGrant.objects.get(acquisition=acquisition, proceeding=proceeding), reason="Synthetic change", user=user)
    assert [row["id"] for row in list_proposals(user, proceeding, limit=1)] == [older.pk]
    assert [row["id"] for row in list_proposals(user, proceeding)] == [older.pk]
    assert serialize_proposal(user, proposal)["payload"] == {}
    with pytest.raises(ProposalError, match="unavailable in this case"):
        reject_proposal(proposal, user)
    proposal.refresh_from_db()
    assert proposal.status == Proposal.Status.PENDING
    with pytest.raises(ProposalError, match="selected copy is unavailable"):
        accept_proposal(proposal, user)
    assert not EvidenceUse.objects.exists()


def test_missing_basis_fails_closed_and_wire_references_use_sync_ids(user, linkage):  # noqa: F811
    proceeding, fact, anchor_id, acquisition = linkage
    proposal = propose(user, linkage)
    basis = proposal.evidence_link_basis
    proposal_fields = rows.encode_row(proposal, rows.UuidCache())
    basis_fields = rows.encode_row(basis, rows.UuidCache())
    assert "anchor_id" not in proposal_fields["payload"]
    assert basis_fields["anchor"] == str(identity.uuid_for(Anchor.objects.get(pk=anchor_id)))
    assert basis_fields["acquisition"] == str(identity.uuid_for(acquisition))
    assert basis_fields["proposition"] == str(identity.uuid_for(fact))
    change = {"model": "ai.Proposal", "fields": proposal_fields}
    assert not hooks.supports_batch([change], set())
    assert hooks.supports_batch([change], set(hooks.capabilities()))
    basis.delete()
    with pytest.raises(ProposalError, match="original link basis"):
        accept_proposal(proposal, user)
    assert list_proposals(user, proceeding) == []


def test_accept_recovers_equivalent_use_under_the_version_lock(user, client, linkage):  # noqa: F811
    from .services import create_use

    proceeding, fact, _, acquisition = linkage
    proposal = propose(user, linkage)
    saved = create_use(
        proceeding=proceeding, proposition=fact, acquisition_id=acquisition.pk,
        anchor=Anchor.objects.get(pk=anchor(client)), direction="context", explanation="", user=user,
    )
    accepted, result = accept_proposal(proposal, user)
    assert result["id"] == saved.pk
    assert accepted.created_object_id == str(identity.uuid_for(saved))
    assert "id" not in accepted.created_summary
    assert serialize_proposal(user, accepted)["created_object_id"] == str(saved.pk)
    assert EvidenceUse.objects.count() == 1


def test_accept_rechecks_claim_membership(user, linkage):  # noqa: F811
    from caseorg_core.cases.models import ClaimIssue
    from caseorg_legal.analysis.models import ElementProposition

    proceeding, fact, _, _ = linkage
    claim = ClaimIssue.objects.get(proceeding=proceeding, local_id="A2")
    relation = ElementProposition.objects.create(claim=claim, proposition=fact, created_by=user)
    proposal = propose(user, linkage, claim_local_id=claim.local_id)
    assert serialize_proposal(user, proposal)["payload"]["claim_local_id"] == claim.local_id
    relation.delete()
    assert list_proposals(user, proceeding) == []
    with pytest.raises(ProposalError, match="unavailable for this allegation"):
        accept_proposal(proposal, user)
    assert not EvidenceUse.objects.exists()


def test_sync_remaps_pdf_anchor_blocks_and_live_basis_after_import(user, client, procs):  # noqa: F811
    from django.db import transaction

    from caseorg_core.citations.services import verify_anchor
    from caseorg_core.citations.testing import make_source
    from caseorg_core.sync import applier, serializer

    from .tests import PAGE

    proceeding = procs["C1"]
    fact = FactualProposition.objects.create(
        proceeding=proceeding, local_id="P-REMOTE", text="The request is pending.", created_by=user,
    )
    item, version, acquisition = make_source(user, proceeding, "EV-8001", [])
    version.extraction_runs.all().delete()
    since = serializer.latest_cursor()
    with transaction.atomic():
        # The recipient has the evidence but its synced reading will receive new local IDs.
        make_source(user, proceeding, item.label, [(PAGE, "embedded")])
        anchor_id = anchor(client)
        original = Anchor.objects.get(pk=anchor_id)
        proposal = propose(user, (proceeding, fact, anchor_id, acquisition))
        batch = serializer.export_local_changes(user, since=since)["changes"]
        entities = {"extraction.ExtractionRun", "extraction.SourceBlock", "citations.Anchor",
                    "analysis.LinkBasis", "ai.Proposal"}
        changes = [change for change in batch if change["model"] in entities]
        proposal_uid = identity.uuid_for(proposal)
        original_block = original.segments[0]["block_id"]
        wire_anchor, = [change for change in changes if change.get("evidence_link_anchor")]
        assert wire_anchor["fields"]["segments"][0]["block_id"] is None
        transaction.set_rollback(True)

    result = applier.apply_batch(changes, default_user=user)
    assert result["applied"] == len(changes), result
    synced = identity.object_for(Proposal, proposal_uid)
    stored_anchor = synced.evidence_link_basis.anchor
    assert stored_anchor.segments[0]["block_id"] != original_block
    assert verify_anchor(stored_anchor)["status"] == "resolved"
    assert serialize_proposal(user, synced)["citations"][0]["anchor_id"] == stored_anchor.pk


def _race(*operations):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import connections

    gate = Barrier(len(operations), timeout=15)

    def execute(operation):
        try:
            gate.wait()
            return operation()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=len(operations)) as pool:
        return list(pool.map(execute, operations))


@pytest.mark.django_db(transaction=True)
def test_concurrent_workers_reuse_equivalent_anchors_and_reviewers_serialize(user, client, linkage):
    from django.contrib.auth import get_user_model
    from rest_framework.test import APIClient

    _, proposition, first_anchor, _ = linkage
    second_anchor = anchor(client)
    assert first_anchor != second_anchor
    first, second = _race(
        lambda: propose(user, linkage, anchor_id=first_anchor).pk,
        lambda: propose(user, linkage, anchor_id=second_anchor).pk,
    )
    assert first == second
    assert LinkBasis.objects.filter(proposition=proposition).count() == 1
    reviewer = get_user_model().objects.create_user(username="another-link-reviewer")

    def accept(actor):
        browser = APIClient()
        browser.force_authenticate(actor)
        return browser.post(f"/api/proceedings/C1/ai/proposals/{first}/accept", {}, format="json").status_code

    assert sorted(_race(lambda: accept(user), lambda: accept(reviewer))) == [200, 409]
    use = EvidenceUse.objects.get(proposition=proposition)
    saved = Proposal.objects.get(pk=first)
    assert saved.status == Proposal.Status.ACCEPTED
    assert saved.reviewed_by_id in {user.pk, reviewer.pk}
    assert use.anchor_id in {first_anchor, second_anchor}


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("second_direction", ["context", "contradicts"])
def test_concurrent_acceptance_across_claims_cannot_duplicate_the_same_fact(
    user, client, linkage, second_direction,
):
    from django.contrib.auth import get_user_model

    from caseorg_core.cases.models import ClaimIssue
    from caseorg_legal.analysis.models import ElementProposition

    proceeding, proposition, first_anchor, _ = linkage
    second_anchor = anchor(client)
    claim_a, claim_b = [ClaimIssue.objects.get(proceeding=proceeding, local_id=key) for key in ("A2", "A3")]
    for claim in (claim_a, claim_b):
        ElementProposition.objects.create(claim=claim, proposition=proposition, created_by=user)
    first = propose(user, linkage, anchor_id=first_anchor, claim_local_id=claim_a.local_id)
    second = propose(user, linkage, anchor_id=second_anchor, claim_local_id=claim_b.local_id, role=second_direction)
    assert first.pk != second.pk
    reviewer = get_user_model().objects.create_user(username="parallel-link-reviewer")

    def accept(proposal, actor):
        try:
            _, result = accept_proposal(proposal, actor)
        except ProposalError as exc:
            return exc.status, str(exc)
        return 200, result["id"]

    results = _race(lambda: accept(first, user), lambda: accept(second, reviewer))
    use = EvidenceUse.objects.get(proposition=proposition)
    if second_direction == "context":
        assert results == [(200, use.pk), (200, use.pk)]
        assert Proposal.objects.filter(pk__in=[first.pk, second.pk], status=Proposal.Status.ACCEPTED).count() == 2
    else:
        assert (200, use.pk) in results
        assert (409, "A conflicting evidence use is already linked to this proposition.") in results
        assert Proposal.objects.filter(pk__in=[first.pk, second.pk], status=Proposal.Status.PENDING).count() == 1


@pytest.mark.django_db(transaction=True)
def test_replayed_publication_and_acceptance_do_not_deadlock(user, client, linkage, monkeypatch):
    from threading import Event, local

    from . import evidence_link_proposals

    proposal = propose(user, linkage)
    equivalent_anchor = anchor(client)
    grant_locked = Event()
    publisher_locked = Event()
    worker = local()
    original_check = evidence_link_proposals._check_source

    def check(*args, **kwargs):
        if worker.reviewing:
            source = original_check(*args, **kwargs)
            grant_locked.set()
            assert publisher_locked.wait(timeout=15)
            return source
        publisher_locked.set()
        return original_check(*args, **kwargs)

    monkeypatch.setattr(evidence_link_proposals, "_check_source", check)

    def review():
        worker.reviewing = True
        _, result = accept_proposal(proposal, user)
        return result["id"]

    def replay():
        worker.reviewing = False
        assert grant_locked.wait(timeout=15)
        return propose(user, linkage, anchor_id=equivalent_anchor).pk

    use_id, replay_id = _race(review, replay)
    assert replay_id == proposal.pk
    assert EvidenceUse.objects.get(proposition=linkage[1]).pk == use_id


def _legacy_change(obj, user):
    from uuid import UUID, uuid4, uuid5

    from caseorg_core.sync.export_scope import ExportScope
    from caseorg_legal.analysis.services import legacy_link_sync

    scope = ExportScope(user)
    uuids = rows.UuidCache()
    change = {"op": "U", "uuid": str(identity.uuid_for(obj)), "fields": rows.encode_row(obj, uuids)}
    legacy_link_sync.prepare(obj, scope, uuids, change)
    marker = change[legacy_link_sync.MARKER]
    # The identity trigger issued UUIDv7 before pinned proposals derived their identities.
    def historical_uuid():
        return UUID(int=(uuid4().int & ~(0xF << 76)) | (7 << 76))

    proposal_uid, basis_uid = historical_uuid(), historical_uuid()
    marker.update(
        proposal=str(proposal_uid), basis=str(basis_uid), result=str(uuid5(proposal_uid, "evidence-use-v1")),
    )
    model = type(obj)
    change["uuid"] = marker[legacy_link_sync.IDENTITIES[model]]
    if model is LinkBasis:
        change["fields"]["proposal"] = str(proposal_uid)
    return change, scope


def test_legacy_match_preserves_local_ids_and_maps_derived_result(user, linkage):  # noqa: F811
    from uuid import UUID

    from caseorg_legal.analysis.services import legacy_link_sync

    proposal = propose(user, linkage)
    basis = proposal.evidence_link_basis
    for obj in (proposal, basis):
        change, scope = _legacy_change(obj, user)
        marker = change[legacy_link_sync.MARKER]
        equivalent, pairs = legacy_link_sync.match(change, type(obj), scope)
        assert equivalent.pk == basis.pk
        assert pairs == {
            Proposal: (UUID(marker["proposal"]), identity.uuid_for(proposal)),
            LinkBasis: (UUID(marker["basis"]), identity.uuid_for(basis)),
            EvidenceUse: (UUID(marker["result"]), review_use_uuid(proposal)),
        }
        assert identity.pk_for_uuid(type(obj), UUID(change["uuid"])) is None

    proposal, result = accept_proposal(proposal, user)
    use = EvidenceUse.objects.get(pk=result["id"])
    change, scope = _legacy_change(use, user)
    assert legacy_link_sync.match(change, EvidenceUse, scope)[1][EvidenceUse][1] == identity.uuid_for(use)


@pytest.mark.parametrize("field", ["source", "target_digest", "claim", "direction", "result"])
def test_legacy_match_requires_selection_proof(user, linkage, field):  # noqa: F811
    from caseorg_core.sync import applier
    from caseorg_legal.analysis.services import legacy_link_sync

    proposal = propose(user, linkage)
    change, scope = _legacy_change(proposal, user)
    change[legacy_link_sync.MARKER][field] = "1" * 64
    with pytest.raises(applier.Alarm):
        legacy_link_sync.match(change, Proposal, scope)


def test_legacy_match_requires_recipient_scope(user, linkage):  # noqa: F811
    from uuid import uuid4

    from caseorg_core.sync import applier
    from caseorg_core.sync.export_scope import ExportScope
    from caseorg_legal.analysis.services import legacy_link_sync

    proposal = propose(user, linkage)
    change, _ = _legacy_change(proposal, user)
    with pytest.raises(applier.Skip):
        legacy_link_sync.match(change, Proposal, ExportScope(user, {uuid4()}))


def test_legacy_match_leaves_manual_use_identity_out_of_result_alias(user, linkage):  # noqa: F811
    from caseorg_legal.analysis.services import legacy_link_sync

    from .services import create_use

    proposal = propose(user, linkage)
    proceeding, proposition, anchor_id, acquisition = linkage
    manual = create_use(
        proceeding=proceeding, proposition=proposition, anchor=Anchor.objects.get(pk=anchor_id),
        acquisition_id=acquisition.pk, direction=EvidenceUse.Direction.CONTEXT, explanation="", user=user,
    )
    reviewed, _ = accept_proposal(proposal, user)
    manual_uid = identity.uuid_for(manual)
    assert reviewed.created_object_id == str(manual_uid)
    change, scope = _legacy_change(reviewed, user)
    assert change["fields"]["created_object_id"] == str(manual_uid)
    assert manual_uid not in legacy_link_sync.match(change, Proposal, scope)[1][EvidenceUse]

    wire_use = {"fields": rows.encode_row(manual, rows.UuidCache())}
    legacy_link_sync.prepare(manual, scope, rows.UuidCache(), wire_use)
    assert legacy_link_sync.MARKER not in wire_use
