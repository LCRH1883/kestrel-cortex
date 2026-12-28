import pytest
from django.db import transaction

from caseorg_core.ai.models import Proposal
from caseorg_core.ai.services.proposals import ProposalError
from caseorg_core.citations.testing import grant
from caseorg_core.sync.identity import insert_with_uuid, uuid_for
from caseorg_legal.analysis.models import LinkBasis

from .test_evidence_link_proposals import linkage, propose  # noqa: F401
from .tests import anchor, client, procs, source, user  # noqa: F401

pytestmark = pytest.mark.django_db


def _identities(proposal):
    return uuid_for(proposal), uuid_for(LinkBasis.objects.get(proposal=proposal))


def test_independent_proposals_for_equivalent_anchors_use_shared_identities(client, user, linkage):  # noqa: F811
    with transaction.atomic():
        first = propose(user, linkage)
        expected = _identities(first)
        assert all(expected)
        transaction.set_rollback(True)

    replacement_anchor = anchor(client)
    assert replacement_anchor != linkage[2]
    second = propose(user, linkage, anchor_id=replacement_anchor)
    assert second.pk != first.pk
    assert _identities(second) == expected


def test_shared_proposal_identity_changes_with_copy_or_target_revision(user, linkage):  # noqa: F811
    proceeding, fact, _, acquisition = linkage
    original = _identities(propose(user, linkage))
    other = grant(user, proceeding, acquisition.evidence_item, acquisition.blob)
    assert all(current != previous for current, previous in zip(
        _identities(propose(user, linkage, acquisition_id=other.pk)), original, strict=True,
    ))

    fact.text = "The request was withdrawn."
    fact.save(update_fields=["text"])
    assert all(current != previous for current, previous in zip(
        _identities(propose(user, linkage)), original, strict=True,
    ))


@pytest.mark.parametrize("deleted, message", [(False, "Finish sync and retry"), (True, "suggestion was removed")])
def test_partial_or_removed_proposal_identity_is_not_reused(user, linkage, deleted, message):  # noqa: F811
    with transaction.atomic():
        proposal_uuid, _ = _identities(propose(user, linkage))
        transaction.set_rollback(True)

    with insert_with_uuid(proposal_uuid):
        partial = Proposal.objects.create(
            proceeding=linkage[0], kind=Proposal.Kind.EVIDENCE_USE, title="Review the pending request",
            payload={"link_basis": 1, "role": "context", "note": ""}, created_by=user,
        )
    if deleted:
        partial.delete()

    with pytest.raises(ProposalError, match=message) as failure:
        propose(user, linkage)
    assert failure.value.status == 409
    assert Proposal.objects.count() == (0 if deleted else 1)
    assert not LinkBasis.objects.exists()
