"""The suggestions list and its pending count share lookups within one call, with unchanged decisions."""

from itertools import batched

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from caseorg_core.ai.models import Proposal
from caseorg_core.ai.services import proposals as proposal_service
from caseorg_core.ai.services import scope as ai_scope
from caseorg_core.cases.links import create_link
from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.testing import grant, make_source
from caseorg_core.documents.models import UseGrant
from caseorg_core.extraction.tests import user  # noqa: F401
from caseorg_core.review.grants import revoke
from caseorg_core.review.models import PrivilegeAssessment
from caseorg_legal.analysis.link_models import LinkWorkItem
from caseorg_legal.analysis.services import link_jobs
from caseorg_legal.analysis.test_evidence_matching import receipt_case  # noqa: F401
from caseorg_legal.arguments.models import EvidenceUse

pytestmark = pytest.mark.django_db
PENDING = Proposal.Status.PENDING


def _publish(actor, case, label, pages):
    """Background matching publishes two suggestions per page (one per proposition)."""
    _, version, copy = make_source(actor, case, label, [
        (f"R-1709 credit entry on page {page}.", "embedded") for page in range(1, pages + 1)
    ])
    item = LinkWorkItem.objects.get(reading=version.extraction_runs.get())
    for _ in range(20):
        link_jobs.execute(item.pk)
        if LinkWorkItem.objects.get(pk=item.pk).state != LinkWorkItem.State.QUEUED:
            break
    assert LinkWorkItem.objects.get(pk=item.pk).state == LinkWorkItem.State.COMPLETE
    return copy


def _unbatched_list(actor, proceeding, **filters):
    """list_proposals before the review batch: every row reviewed on its own."""
    rows = list(Proposal.objects.filter(proceeding=proceeding, **filters).select_related(
        "proceeding", "run", "created_by", "reviewed_by",
    ))
    out = []
    for batch in batched(rows, 200):
        citations = ai_scope.ui_citations(actor, proceeding, batch)
        for row in batch:
            result = proposal_service.serialize_proposal(
                actor, row, filtered_citations=citations[row.pk], omit_unavailable_review=True,
            )
            if result is not None:
                out.append(result)
    return out


@pytest.fixture
def mixed(user, receipt_case, monkeypatch):  # noqa: F811
    monkeypatch.setattr(link_jobs, "_enqueue", lambda pk: None)
    link_jobs.set_enabled(receipt_case, user, True)
    visible = _publish(user, receipt_case, "EV-VISIBLE", 3)
    private = _publish(user, receipt_case, "EV-NOT-FOR-COURT", 2)
    revoked = _publish(user, receipt_case, "EV-REVOKED", 2)
    linked = _publish(user, receipt_case, "EV-LINKED", 2)
    # Not for court is the user's own tag: their own screens still show it.
    PrivilegeAssessment.objects.create(
        item=private.evidence_item, proceeding=receipt_case, state=PrivilegeAssessment.State.ASSERTED,
        reviewer=user, reviewed_at=timezone.now(),
    )
    revoke(UseGrant.objects.get(acquisition=revoked, proceeding=receipt_case), reason="Synthetic", user=user)
    # Still granted in a linked case, withdrawn here: the link must not keep it visible in this case.
    other = Proceeding.objects.exclude(pk=receipt_case.pk).filter(is_synthetic=True).order_by("pk").first()
    create_link(receipt_case, other)
    grant(user, other, linked.evidence_item, linked.blob)
    revoke(UseGrant.objects.get(acquisition=linked, proceeding=receipt_case), reason="Synthetic", user=user)
    # A kind without a review hook is counted in SQL.
    Proposal.objects.create(
        proceeding=receipt_case, kind=Proposal.Kind.CLAIM, title="Synthetic claim", payload={"title": "x"},
        created_by=user,
    )
    return receipt_case, visible


def test_batched_count_and_pages_match_the_unbatched_reviews(user, mixed):  # noqa: F811
    case, _ = mixed
    before = _unbatched_list(user, case, status=PENDING)
    labels = {row["citations"][0]["label"] for row in before if row["citations"]}
    assert labels == {"EV-VISIBLE", "EV-NOT-FOR-COURT"}
    assert len(before) == (3 + 2) * 2 + 1
    assert Proposal.objects.filter(proceeding=case, status=PENDING).count() == (3 + 2 + 2 + 2) * 2 + 1
    assert proposal_service.pending_proposal_count(case, user) == len(before)
    assert proposal_service.list_proposals(user, case, status=PENDING, limit=None) == before
    assert proposal_service.list_proposals(user, case, status=PENDING, limit=4) == before[:4]
    everything = _unbatched_list(user, case)
    assert proposal_service.list_proposals(user, case) == everything
    assert proposal_service._REVIEW_BATCH.get() is None
    assert not EvidenceUse.objects.exists()


def test_revocation_between_calls_is_not_remembered(user, mixed):  # noqa: F811
    case, visible = mixed
    assert proposal_service.pending_proposal_count(case, user) == 11
    revoke(UseGrant.objects.get(acquisition=visible, proceeding=case), reason="Synthetic", user=user)
    assert proposal_service.pending_proposal_count(case, user) == 5
    assert len(proposal_service.list_proposals(user, case, status=PENDING)) == 5
    assert proposal_service.list_proposals(user, case, status=PENDING) == _unbatched_list(user, case, status=PENDING)


def test_batch_is_cleared_after_an_error():
    with pytest.raises(RuntimeError):
        with proposal_service.review_batch():
            proposal_service.prime_review_memo({("k",): 1})
            raise RuntimeError
    assert proposal_service._REVIEW_BATCH.get() is None
    assert proposal_service.review_memo(("k",), lambda: 2) == 2


def test_count_queries_do_not_grow_per_suggestion(user, mixed):  # noqa: F811
    case, _ = mixed
    with CaptureQueriesContext(connection) as small:
        proposal_service.pending_proposal_count(case, user)
    _publish(user, case, "EV-MORE", 30)
    with CaptureQueriesContext(connection) as large:
        assert proposal_service.pending_proposal_count(case, user) == 11 + 60
    # 60 more suggestions from one more copy cost that copy's own scope, grant and policy lookups (16 when
    # written), not one or more per suggestion.
    assert len(large) - len(small) <= 25, len(large) - len(small)
    with CaptureQueriesContext(connection) as page:
        assert len(proposal_service.list_proposals(user, case, status=PENDING)) == 71
    # The page adds citation lookups for the whole page, again nothing per suggestion (104 vs 105 when written).
    assert len(page) <= len(large) + 20, (len(page), len(large))
