import pytest

from caseorg_core.ai.services.proposals import accept_proposal
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import UseGrant
from caseorg_core.review.grants import revoke
from caseorg_core.sync.identity import uuid_for
from caseorg_legal.analysis.models import LinkBasis

from . import evidence_link_proposals as reviews
from .historical_use import historical_review_use
from .models import EvidenceUse
from .services import create_use
from .test_evidence_link_proposals import linkage, propose  # noqa: F401
from .tests import anchor, client, procs, source, user  # noqa: F401

pytestmark = pytest.mark.django_db


def _accept_existing_use(user, linkage, *, use_anchor_id=None):
    proposal = propose(user, linkage)
    proceeding, fact, anchor_id, acquisition = linkage
    use = create_use(
        proceeding=proceeding, proposition=fact, anchor=Anchor.objects.get(pk=use_anchor_id or anchor_id),
        acquisition_id=acquisition.pk, direction="context", explanation="Manual context", user=user,
    )
    reviewed, _ = accept_proposal(proposal, user)
    assert uuid_for(use).version == 7
    assert reviewed.created_object_id == str(uuid_for(use))
    return reviewed, use


def test_resolves_only_the_recorded_historical_reference(user, linkage):  # noqa: F811
    proposal, use = _accept_existing_use(user, linkage)
    assert historical_review_use(proposal, user) == use
    proposal.created_object_id = str(use.pk)
    assert historical_review_use(proposal, user) is None


def test_acceptance_can_reference_an_equivalent_anchor(user, client, linkage):  # noqa: F811
    equivalent_anchor_id = anchor(client)
    assert equivalent_anchor_id != linkage[2]
    proposal, use = _accept_existing_use(user, linkage, use_anchor_id=equivalent_anchor_id)
    assert historical_review_use(proposal, user) == use


@pytest.mark.parametrize("change", ["deleted", "superseded", "target", "input", "access", "direction"])
def test_stale_historical_reference_is_unavailable(user, linkage, change):  # noqa: F811
    proposal, use = _accept_existing_use(user, linkage)
    if change == "deleted":
        use.delete()
    elif change == "superseded":
        use.review_status = EvidenceUse.ReviewStatus.CONFLICT
        use.save(update_fields=["review_status"])
    elif change == "target":
        use.proposition.text = "The request was withdrawn."
        use.proposition.save(update_fields=["text"])
    elif change == "input":
        LinkBasis.objects.filter(proposal=proposal).update(input_digest="0" * 64)
    elif change == "access":
        grant = UseGrant.objects.get(
            acquisition=use.acquisition, proceeding=use.proceeding, purpose=UseGrant.Purpose.LITIGATION,
        )
        revoke(grant, reason="Synthetic change", user=user)
    else:
        use.direction = "supports"
        use.save(update_fields=["direction"])
    assert historical_review_use(proposal, user) is None


def test_deterministic_use_is_outside_historical_lookup(user, linkage):  # noqa: F811
    proposal, _ = accept_proposal(propose(user, linkage), user)
    assert historical_review_use(proposal, user) is None


def test_resolves_use_inserted_by_historical_acceptance(user, linkage, monkeypatch):  # noqa: F811
    monkeypatch.setattr(reviews, "review_use_uuid", lambda proposal: None)
    proposal, result = accept_proposal(propose(user, linkage), user)
    use = historical_review_use(proposal, user)
    assert use.pk == result["id"]
    assert uuid_for(use).version == 7
