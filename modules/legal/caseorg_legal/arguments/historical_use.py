"""Resolve an accepted review's historical reference without assigning ownership."""

from uuid import UUID

from caseorg_core.ai.models import Proposal
from caseorg_core.ai.services.proposals import ProposalError
from caseorg_core.review import policy
from caseorg_core.sync.identity import pk_for_uuid
from caseorg_legal.analysis.services.link_reconciliation import same_passage

from . import evidence_link_proposals as reviews, services
from .models import EvidenceUse


def historical_review_use(proposal, user):
    """Return a currently permitted UUIDv7 result referenced by this accepted review."""
    payload = proposal.payload
    if (
        proposal.kind != Proposal.Kind.EVIDENCE_USE
        or proposal.status != Proposal.Status.ACCEPTED
        or proposal.created_object_type != EvidenceUse._meta.label
        or not isinstance(payload, dict)
        or payload.get(reviews.MARKER) != 1
        or payload.get("role") not in EvidenceUse.Direction.values
    ):
        return None
    try:
        uid = UUID(proposal.created_object_id)
    except (ValueError, TypeError, AttributeError):
        return None
    if uid.version != 7 or str(uid) != proposal.created_object_id:
        return None
    use_pk = pk_for_uuid(EvidenceUse, uid)
    if use_pk is None:
        return None
    review = reviews.render_review(user, proposal, policy.UI)
    if not review or review[2] or review[3]:
        return None
    basis = reviews._basis(proposal)
    try:
        if not basis or reviews._input_digest(basis.anchor, basis.target_digest) != basis.input_digest:
            return None
    except ProposalError:
        return None
    use = services.scoped_uses(
        proposal.proceeding, pk=use_pk, claim__isnull=True, proposition_id=basis.proposition_id,
        acquisition_id=basis.acquisition_id, direction=payload["role"],
    ).first()
    if use is not None and same_passage(basis.anchor_id, use.anchor_id):
        return use
    return None
