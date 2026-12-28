"""Create and review acquisition-pinned evidence-use proposals for existing facts."""

from hashlib import sha256
import json
from uuid import UUID, uuid5

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q

from caseorg_core.ai.models import Proposal
from caseorg_core.ai.services.scope import out_of_case_scope
from caseorg_core.ai.services.proposals import (
    ProposalError, check_anchor_permitted, create_proposal, prime_review_memo, review_memo,
)
from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.citations.models import Anchor
from caseorg_core.citations.services import verify_anchor
from caseorg_core.documents import scope
from caseorg_core.documents.models import Acquisition, DocumentVersion, UseGrant
from caseorg_core.extraction.models import SourceBlock
from caseorg_core.review import policy
from caseorg_core.sync.identity import insert_with_uuid, pk_for_uuid, uuid_for
from caseorg_core.sync.models import SyncIdentity
from caseorg_legal.analysis.models import FactualProposition, LinkBasis, ReviewStatus
from caseorg_legal.analysis.services.link_targets import read_claim_targets

from . import services
from .models import EvidenceUse

MARKER = "link_basis"


class BasisPayload(dict):
    """Internal authorization to create a proposal and its basis in one transaction."""


def _direction(value):
    if value not in EvidenceUse.Direction.values:
        raise ProposalError("Choose supports, contradicts, or context.", 400)
    return value


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _identity(obj):
    value = uuid_for(obj)
    if value is None:
        raise ProposalError("The source or target lacks a sync identity.", 409)
    return str(value)


def review_use_uuid(proposal: Proposal) -> UUID:
    """Two copies accepting the same pinned proposal create the same sync identity."""
    return uuid5(UUID(_identity(proposal)), "evidence-use-v1")


def evidence_link_uuids(proceeding_uuid: UUID | str, match_key: str, input_digest: str) -> tuple[UUID, UUID]:
    """Identify a pinned selection independently of its author or recommendation."""
    proposal_uuid = uuid5(UUID(str(proceeding_uuid)), f"evidence-link-proposal-v1:{match_key}:{input_digest}")
    return proposal_uuid, uuid5(proposal_uuid, "evidence-link-basis-v1")


def _target_digest(proposition, claim):
    if proposition.review_status == ReviewStatus.REJECTED:
        raise ProposalError("The proposition is unavailable in this case.", 404)
    if claim is not None:
        target = read_claim_targets(
            proposition.proceeding, claim_local_id=claim.local_id, proposition_local_id=proposition.local_id,
        )
        if target is None:
            raise ProposalError("The proposition is unavailable for this allegation.", 404)
        return target["digest"]
    if proposition.paragraph_id:
        raise ProposalError("Select the allegation to verify the proposition's source.", 400)
    return _digest([proposition.text, proposition.original_text, proposition.dispute_state])


_source_identity = services.source_identity
passage_key = services.passage_key
_twins = services.twins
_labels = services.twin_labels


def twin_uses(proceeding, proposition, anchor):
    """Active uses of this proposition that already cite the same passage of the same file elsewhere."""
    rows = services.scoped_uses(proceeding, proposition=proposition).select_related("anchor__version__evidence_item")
    return _twins(rows, anchor)


def twin_pending(proceeding, proposition, anchor):
    """Waiting link reviews of this proposition for the same passage of the same file in another item."""
    rows = LinkBasis.objects.filter(
        proceeding=proceeding, proposition=proposition, proposal__status=Proposal.Status.PENDING,
    ).select_related("anchor__version__evidence_item", "proposal")
    return sorted(_twins(rows, anchor), key=lambda basis: (basis.anchor.version.evidence_item.label, basis.pk))


def _input_digest(anchor, target_digest):
    return _digest([
        _source_identity(anchor), _identity(anchor.run) if anchor.run_id else None,
        _identity(anchor.rendition) if anchor.rendition_id else None, target_digest,
    ])


def _check_source(user, proceeding, anchor, acquisition, destination, *, lock=False):
    anchor = check_anchor_permitted(user, proceeding, anchor.pk, destination=destination)
    version = anchor.version
    if anchor.run_id and anchor.run.version_id != version.pk:
        raise ProposalError("The stored passage does not belong to the source version.", 409)
    if version.kind == DocumentVersion.Kind.CHAT:
        blocks = [part["block_id"] for part in anchor.segments if part.get("block_id")]
        if out_of_case_scope(proceeding, blocks, version_ids=[version.pk]):
            raise ProposalError("The chat passage is outside this case's scope.", 403)
    if version.evidence_item.area:
        raise ProposalError("Select an evidence copy of the source.", 400)

    def check_copy():
        if not scope.visible_acquisitions(proceeding).filter(
            pk=acquisition.pk, evidence_item_id=version.evidence_item_id, blob_id=version.blob_id,
        ).exists():
            raise ProposalError("The selected copy is unavailable for this passage.", 403)
        grants = scope.approved_grants(proceeding).filter(
            acquisition=acquisition, purpose=UseGrant.Purpose.LITIGATION,
        )
        if lock:
            grants = grants.select_for_update(of=("self",))
        if not list(grants.order_by("pk").values_list("pk", flat=True)):
            raise ProposalError("The selected copy is unavailable for this purpose.", 403)
        decision = policy.decide(
            user, proceeding, version=version, acquisition=acquisition, destination=destination,
        )
        if not decision.allowed:
            raise ProposalError("The selected copy is unavailable for this passage.", 403)

    if lock:
        check_copy()
    else:  # Shared by the reviews of one listing (one copy usually backs many passages).
        review_memo(("link-copy", user.pk, proceeding.pk, version.pk, acquisition.pk, destination), check_copy)
    return anchor


def _location(anchor):
    same_anchor = Q(anchor=anchor)
    if not anchor.segments or anchor.kind not in (Anchor.Kind.TEXT, Anchor.Kind.REGION):
        return same_anchor
    return same_anchor | Q(
        anchor__version=anchor.version, anchor__kind=anchor.kind,
        anchor__segments=anchor.segments, anchor__description=anchor.description,
    )


@transaction.atomic
def propose_evidence_use(
    user, proceeding, *, proposition_id, anchor_id, acquisition_id, role, title, note="", rationale="",
    rule="selected-passage-v1", claim_local_id=None, claim_target_digest=None,
):
    direction = _direction(role)
    # Serialize equivalent selections without blocking a review's foreign-key insert.
    proceeding = Proceeding.objects.select_for_update(no_key=True).get(pk=proceeding.pk)
    proposition = FactualProposition.objects.filter(pk=proposition_id, proceeding=proceeding).first()
    if proposition is None:
        raise ProposalError("The proposition is unavailable in this case.", 404)
    anchor = check_anchor_permitted(user, proceeding, anchor_id, destination=policy.UI)
    acquisition = Acquisition.objects.filter(pk=acquisition_id).first()
    if acquisition is None:
        raise ProposalError("The selected copy is unavailable for this passage.", 403)
    anchor = _check_source(user, proceeding, anchor, acquisition, policy.UI, lock=True)
    if verify_anchor(anchor)["status"] == "unresolved":
        raise ProposalError("The stored passage no longer resolves.", 409)
    claim = None
    if claim_local_id is not None:
        claim = ClaimIssue.objects.filter(proceeding=proceeding, local_id=claim_local_id).first()
        if claim is None:
            raise ProposalError("The allegation is unavailable in this case.", 404)
    target_digest = _target_digest(proposition, claim)
    if claim_target_digest is not None and target_digest != claim_target_digest:
        raise ProposalError("The allegation or proposition changed. Search again to review it.", 409)
    input_digest = _input_digest(anchor, target_digest)
    proceeding_uuid = _identity(proceeding)
    match_key = _digest([
        proceeding_uuid, _identity(acquisition), _identity(anchor.version),
        _source_identity(anchor), "proposition", _identity(proposition), "evidence_use",
    ])
    existing = LinkBasis.objects.filter(
        proceeding=proceeding, match_key=match_key, input_digest=input_digest,
    ).select_related("proposal").first()
    if existing is not None:
        if existing.direction != direction:
            raise ProposalError("This passage has a different recommendation awaiting review or already decided.", 409)
        return existing.proposal
    if services.scoped_uses(proceeding, proposition=proposition).filter(_location(anchor)).exists():
        raise ProposalError("This passage is already linked to that proposition.", 409)
    # Identical bytes received separately are one candidate: one review per proposition and passage.
    linked = twin_uses(proceeding, proposition, anchor)
    if linked:
        raise ProposalError(
            f"This passage is already linked to that proposition through {_labels(linked)}, which holds the same file.",
            409,
        )
    waiting = twin_pending(proceeding, proposition, anchor)
    if waiting:
        raise ProposalError(
            f"This passage is already waiting for review as {_labels(waiting)}, which holds the same file.", 409,
        )
    # The selection identifies the proposal. Different recommendations for that selection must conflict.
    proposal_uuid, basis_uuid = evidence_link_uuids(proceeding_uuid, match_key, input_digest)
    try:
        with transaction.atomic():
            proposal = create_proposal(
                user, proceeding, kind=Proposal.Kind.EVIDENCE_USE, title=title, rationale=rationale,
                destination=policy.UI, payload=BasisPayload({MARKER: 1, "role": direction, "note": str(note).strip()}),
                row_uuid=proposal_uuid,
            )
            with insert_with_uuid(basis_uuid):
                LinkBasis.objects.create(
                    proceeding=proceeding, proposal=proposal, proposition=proposition, anchor=anchor,
                    acquisition=acquisition, direction=direction, actor=user, match_key=match_key,
                    input_digest=input_digest, target_digest=target_digest, rule=rule, claim=claim,
                )
    except IntegrityError as exc:
        identities = SyncIdentity.objects.filter(uuid__in=(proposal_uuid, basis_uuid))
        if identities.filter(deleted_at__isnull=False).exists():
            raise ProposalError(
                "A matching suggestion was removed. Refresh the evidence selection before retrying.", 409,
            ) from exc
        if identities.exists():
            raise ProposalError("A matching suggestion is being synchronized. Finish sync and retry.", 409) from exc
        raise
    return proposal


_BASIS_RELATED = (
    "anchor__version__evidence_item", "anchor__run", "anchor__rendition", "proposition", "acquisition", "claim",
)


def _basis(proposal):
    return LinkBasis.objects.filter(proposal=proposal).select_related(*_BASIS_RELATED).first()


def prepare_reviews(user, proceeding, proposals, destination):
    """Load a page of reviews in a few queries. Each review still makes its own decision in render_review."""
    bases = {
        basis.proposal_id: basis
        for basis in LinkBasis.objects.filter(proposal__in=proposals).select_related(*_BASIS_RELATED)
    }
    prime_review_memo({("link-basis", proposal.pk): bases.get(proposal.pk) for proposal in proposals})
    anchors = {basis.anchor_id: basis.anchor for basis in bases.values()}
    prime_review_memo({("anchor", pk): anchor for pk, anchor in anchors.items()})
    texts = [a for a in anchors.values() if a.kind == Anchor.Kind.TEXT]
    ids = {s.get("block_id") for a in texts for s in a.segments or []} - {None}
    blocks = SourceBlock.objects.in_bulk(ids)
    prime_review_memo({("anchor-verify", a.pk): verify_anchor(a, blocks=blocks) for a in texts})


def _valid_basis(basis, proposal):
    return (basis and basis.proceeding_id == proposal.proceeding_id == basis.proposition.proceeding_id
            and (basis.claim_id is None or basis.claim.proceeding_id == proposal.proceeding_id))


def _pinned_payload(basis):
    return {
        MARKER: 1, "proposition_id": basis.proposition_id, "anchor_id": basis.anchor_id,
        "acquisition_id": basis.acquisition_id, "claim_local_id": basis.claim.local_id if basis.claim_id else None,
    }


def render_review(user, proposal, destination):
    basis = review_memo(("link-basis", proposal.pk), lambda: _basis(proposal))
    if basis is None and MARKER not in proposal.payload:
        return None
    unavailable = ({}, [], True, "The original passage, target, or selected copy is unavailable.")
    # Assertion text can have a separate pleading source. This review is UI-only.
    if destination != policy.UI or not _valid_basis(basis, proposal):
        return unavailable
    try:
        anchor = _check_source(user, proposal.proceeding, basis.anchor, basis.acquisition, destination)
        # Many passages share one target; read it once per listing.
        target_digest = review_memo(
            ("link-target", basis.proposition_id, basis.claim_id),
            lambda: _target_digest(basis.proposition, basis.claim),
        )
    except ProposalError:
        return unavailable
    if review_memo(("anchor-verify", anchor.pk), lambda: verify_anchor(anchor))["status"] == "unresolved":
        return unavailable
    claim_ids = [basis.claim.local_id] if basis.claim_id else []
    payload = {
        **proposal.payload, **_pinned_payload(basis), "proposition_local_id": basis.proposition.local_id,
        "claim_local_ids": claim_ids, "assertion": basis.proposition.text,
    }
    citation = {
        "anchor_id": anchor.pk, "label": anchor.version.evidence_item.label, "version": anchor.version.number,
        "page": anchor.page_start, "quote": anchor.quote[:500],
    }
    blocked = ""
    if target_digest != basis.target_digest:
        blocked = "The claim or proposition has changed. Search again to review it."
    return payload, [citation], False, blocked


def open_review(user, proposal, destination):
    """(basis, passage) of a review that still waits and whose passage and copy this destination may read, else None."""
    basis = _basis(proposal)
    if proposal.status != Proposal.Status.PENDING or not _valid_basis(basis, proposal):
        return None
    try:
        return basis, _check_source(user, proposal.proceeding, basis.anchor, basis.acquisition, destination)
    except ProposalError:
        return None


def accept_review(user, proposal, edited):
    basis = _basis(proposal)
    if basis is None and MARKER not in proposal.payload:
        return None
    if not _valid_basis(basis, proposal):
        raise ProposalError("This proposal's original link basis is unavailable.", 409)
    if any(
        key in edited and edited[key] != value for key, value in _pinned_payload(basis).items()
    ):
        raise ProposalError("The proposal must keep its original passage, target, and selected copy.", 409)
    proceeding = proposal.proceeding
    proposition = FactualProposition.objects.select_for_update().get(pk=basis.proposition_id)
    anchor = _check_source(user, proceeding, basis.anchor, basis.acquisition, policy.UI, lock=True)
    claim = None
    if basis.claim_id:
        claim = ClaimIssue.objects.select_for_update().filter(pk=basis.claim_id, proceeding=proceeding).first()
        if claim is None:
            raise ProposalError("The allegation is unavailable in this case.", 409)
    target_digest = _target_digest(proposition, claim)
    if (proposition.proceeding_id != proceeding.pk or target_digest != basis.target_digest
            or _input_digest(anchor, target_digest) != basis.input_digest
            or verify_anchor(anchor)["status"] == "unresolved"):
        raise ProposalError("The passage or proposition has changed. Create a new proposal to review it.", 409)
    direction = _direction(edited.get("role", proposal.payload.get("role")))
    note = str(edited.get("note", proposal.payload.get("note", ""))).strip()
    # Refuse rather than ask: the existing use already cites these exact bytes and passage, so a second use
    # would only count the same evidence twice. Rejecting this review or opening the twin stays available.
    linked = twin_uses(proceeding, proposition, anchor)
    if linked:
        raise ProposalError(
            f"This passage is already linked to that proposition through {_labels(linked)}, which holds the same "
            "file. Reject this suggestion, or open the existing link instead.", 409,
        )
    try:
        use = services.create_use(
            proceeding=proceeding, proposition=proposition, anchor=anchor, acquisition_id=basis.acquisition_id,
            direction=direction, explanation=note, user=user, row_uuid=review_use_uuid(proposal),
        )
    except services.UseError as exc:
        if exc.status != 409:
            raise ProposalError(str(exc), exc.status) from exc
        use = services.scoped_uses(
            proceeding, proposition=proposition, claim__isnull=True, acquisition_id=basis.acquisition_id,
            direction=direction,
        ).filter(_location(anchor)).first()
        if use is None:
            raise ProposalError("A conflicting evidence use is already linked to this proposition.", 409) from exc
    if anchor.version.kind in (DocumentVersion.Kind.CSV, DocumentVersion.Kind.XLSX):
        from caseorg_legal.analysis.services.link_timeline import after_review
        after_review(user, proceeding, use, claim)
    # Wire-visible numeric references are derived live from typed rows, never stored in synced proposal JSON.
    stored = {MARKER: 1, "role": direction, "note": note}
    summary = {
        "proposition_local_id": proposition.local_id, "claim_local_id": claim.local_id if claim else None,
        "direction": use.direction,
    }
    local_result = {**summary, "id": use.pk, "anchor_id": use.anchor_id, "proposition_id": proposition.pk}
    return stored, ("arguments.EvidenceUse", _identity(use), local_result), summary



def resolve_review_result(proposal):
    """Resolve the UUID only when the visible use still describes the accepted review."""
    basis = _basis(proposal)
    direction = proposal.payload.get("role")
    if (
        proposal.status != Proposal.Status.ACCEPTED
        or proposal.created_object_type != EvidenceUse._meta.label
        or direction not in EvidenceUse.Direction.values
        or not _valid_basis(basis, proposal)
    ):
        return ""
    try:
        use_pk = pk_for_uuid(EvidenceUse, proposal.created_object_id)
    except (ValueError, ValidationError):
        return ""
    if use_pk and services.scoped_uses(
        proposal.proceeding, pk=use_pk, claim__isnull=True, proposition_id=basis.proposition_id,
        acquisition_id=basis.acquisition_id, direction=direction,
    ).filter(_location(basis.anchor)).exists():
        return str(use_pk)
    return ""
