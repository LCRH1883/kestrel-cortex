"""A desktop was offline while the hub edited or deleted the target of its evidence-link review. Synthetic data only.

The review, its basis and its use stand or fall together: each becomes one conflict on the hub (never an error
that the desktop retries on every sync) and none of them is written, so the hub never holds a partial link.
The HTTP version with three copies is tests/integration/offline_multi_device_sync.py (scenario 4).
"""

from uuid import uuid4

import pytest
from django.db import transaction

from caseorg_core.ai.models import Proposal
from caseorg_core.ai.services.proposals import accept_proposal
from caseorg_core.sync import conflicts, push, serializer
from caseorg_core.sync.models import SyncConflict, SyncDevice
from caseorg_legal.arguments.models import EvidenceUse
from caseorg_legal.arguments.test_evidence_link_proposals import linkage, propose  # noqa: F401
from caseorg_legal.arguments.tests import client, procs, source, user  # noqa: F401

from .models import LinkBasis
from .services import legacy_link_sync

pytestmark = pytest.mark.django_db
REVIEW_MODELS = ("ai.Proposal", "analysis.LinkBasis", "arguments.EvidenceUse")


def _offline_review(user, linkage, *, accept=True):  # noqa: F811
    """The review a desktop made offline, as its push would send it (with the selection proof)."""
    cursor = serializer.latest_cursor()
    with transaction.atomic():
        proposal = propose(user, linkage)
        if accept:
            accept_proposal(proposal, user)
        changes = serializer.export_local_changes(user, since=cursor, limit=500)["changes"]
        transaction.set_rollback(True)
    review = [c for c in changes if c["model"] in REVIEW_MODELS]
    assert {c["model"] for c in review} == (set(REVIEW_MODELS) if accept else set(REVIEW_MODELS[:2]))
    assert all(legacy_link_sync.MARKER in c for c in review)
    return review, cursor


def _nothing_written(case):
    assert not Proposal.objects.filter(proceeding=case, kind=Proposal.Kind.EVIDENCE_USE).exists()
    assert not LinkBasis.objects.filter(proceeding=case).exists()
    assert not EvidenceUse.objects.filter(proceeding=case).exists()


@pytest.mark.parametrize("change", ["deleted", "edited"])
@pytest.mark.parametrize("accept", [True, False])
def test_offline_review_of_a_changed_target_is_one_conflict_per_row(user, linkage, change, accept):  # noqa: F811
    case, fact, _, _ = linkage
    review, cursor = _offline_review(user, linkage, accept=accept)
    device, _ = SyncDevice.mint("Offline desktop", uuid4(), user)
    if change == "deleted":
        fact.delete()
    else:
        fact.text = "The request was withdrawn."
        fact.save()

    for _ in range(3):  # the desktop reconnects again and again
        result = push.receive(device, review, cursor)
        assert not result["errors"] and not result["integrity_alarms"], [e["detail"] for e in result["errors"]]
        assert result["applied"] == 0 and len(result["conflicts"]) == len(review), result
        _nothing_written(case)
    pending = SyncConflict.objects.filter(device=device, status=SyncConflict.Status.PENDING)
    assert pending.count() == len(review)  # repeated pushes update the same records

    # A completed review is never restored one record at a time; keeping the server copy closes it.
    for conflict in pending:
        with pytest.raises(conflicts.CannotResolve):
            conflicts.resolve(conflict.pk, "apply_desktop", user)
        assert conflicts.resolve(conflict.pk, "keep_server", user).status == "keep_server"
    _nothing_written(case)


def test_unchanged_target_still_applies_the_whole_review(user, linkage):  # noqa: F811
    case, _, _, _ = linkage
    review, cursor = _offline_review(user, linkage)
    device, _ = SyncDevice.mint("Offline desktop", uuid4(), user)
    result = push.receive(device, review, cursor)
    assert not result["errors"] and not result["conflicts"], result
    proposal = Proposal.objects.get(proceeding=case, kind=Proposal.Kind.EVIDENCE_USE)
    assert proposal.status == "accepted" and LinkBasis.objects.get(proceeding=case).proposal == proposal
    assert EvidenceUse.objects.filter(proceeding=case).count() == 1
