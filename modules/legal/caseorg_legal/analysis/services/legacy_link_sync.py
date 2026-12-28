"""Prove equivalent pinned reviews before reconciling their historical sync identities."""

import re
from uuid import UUID, uuid5

from caseorg_core.ai.models import Proposal
from caseorg_core.ai.services.proposals import ProposalError
from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import Acquisition, EvidenceItem
from caseorg_core.extraction.models import SourceBlock
from caseorg_core.review import policy
from caseorg_core.sync import applier, rows
from caseorg_core.sync.identity import pk_for_uuid
from caseorg_core.sync.models import SyncChange
from caseorg_legal.arguments import evidence_link_proposals as reviews
from caseorg_legal.arguments.historical_use import historical_review_use
from caseorg_legal.arguments.models import EvidenceUse

from ..models import FactualProposition, LinkBasis
from .link_reconciliation import same_passage

MARKER = "evidence_link_identity"
BASIS_FIELDS = ("proceeding", "acquisition", "proposition", "claim", "direction",
                "match_key", "input_digest", "target_digest", "rule")
IDENTITIES = {Proposal: "proposal", LinkBasis: "basis", EvidenceUse: "result"}


def _result_uuid(proposal_uid):
    return uuid5(proposal_uid, "evidence-use-v1")


def _source_proof(anchor, uuids):
    fields = rows.encode_row(anchor, uuids)
    for key in ("created_by", "created_at", "prefix", "suffix"):
        fields.pop(key, None)
    parts = []
    for part in anchor.segments:
        block_pk = part.get("block_id")
        uid = uuids.get(SourceBlock, block_pk) if block_pk else None
        if block_pk and not uid:
            return None
        parts.append({**part, "block_id": uid})
    return reviews._digest({**fields, "segments": parts})


def _proof(basis, uuids):
    anchor = basis.anchor
    refs = {
        "proceeding": uuids.get(Proceeding, basis.proceeding_id),
        "acquisition": uuids.get(Acquisition, basis.acquisition_id),
        "proposition": uuids.get(FactualProposition, basis.proposition_id),
        "claim": uuids.get(ClaimIssue, basis.claim_id) if basis.claim_id else None,
        "evidence_item": uuids.get(EvidenceItem, anchor.version.evidence_item_id),
    }
    if not all(refs[key] for key in ("proceeding", "acquisition", "proposition", "evidence_item")):
        return None
    if basis.claim_id and refs["claim"] is None:
        return None
    try:
        target = reviews._target_digest(basis.proposition, basis.claim)
        match_key = reviews._digest([
            refs["proceeding"], refs["acquisition"], reviews._identity(anchor.version),
            reviews._source_identity(anchor), "proposition", refs["proposition"], "evidence_use",
        ])
        input_digest = reviews._input_digest(anchor, target)
    except ProposalError:
        return None
    source = _source_proof(anchor, uuids)
    if (not source or target != basis.target_digest or match_key != basis.match_key
            or input_digest != basis.input_digest):
        return None
    return {
        **refs, "direction": basis.direction, "match_key": match_key, "input_digest": input_digest,
        "target_digest": target, "rule": basis.rule, "source": source,
    }


def _review_available(basis, scope):
    proposal = basis.proposal
    if (scope is None or proposal.kind != Proposal.Kind.EVIDENCE_USE
            or proposal.payload.get(reviews.MARKER) != 1
            or not scope.allowed(LinkBasis, {basis.pk})):
        return False
    review = reviews.render_review(scope.user, proposal, policy.UI)
    return bool(review and not review[2] and not review[3])


def _basis_for_use(obj, uid):
    if not uid or UUID(uid).version != 5:
        return None
    bases = LinkBasis.objects.filter(
        proceeding_id=obj.proceeding_id, proposition_id=obj.proposition_id,
        acquisition_id=obj.acquisition_id, proposal__status=Proposal.Status.ACCEPTED,
        proposal__created_object_type=EvidenceUse._meta.label, proposal__created_object_id=uid,
    ).select_related("proposal")
    uuids = rows.UuidCache()
    for basis in bases:
        proposal_uid = uuids.get(Proposal, basis.proposal_id)
        if (proposal_uid and uid == str(_result_uuid(UUID(proposal_uid)))
                and same_passage(basis.anchor_id, obj.anchor_id)
                and reviews.resolve_review_result(basis.proposal) == str(obj.pk)):
            return basis
    return None


def prepare(obj, export_scope, uuids, change, *, event=None):
    """Send a selection proof even when related rows travel in different batches."""
    if isinstance(obj, LinkBasis):
        basis = obj
    elif isinstance(obj, Proposal):
        if obj.kind != Proposal.Kind.EVIDENCE_USE or obj.payload.get(reviews.MARKER) != 1:
            return
        basis = reviews._basis(obj)
    elif isinstance(obj, EvidenceUse):
        basis = _basis_for_use(obj, uuids.get(EvidenceUse, obj.pk))
    else:
        return
    if basis is None or not _review_available(basis, export_scope):
        return
    proposal = uuids.get(Proposal, basis.proposal_id)
    basis_uid = uuids.get(LinkBasis, basis.pk)
    anchor = uuids.get(Anchor, obj.anchor_id if isinstance(obj, EvidenceUse) else basis.anchor_id)
    proof = _proof(basis, uuids)
    if proposal and basis_uid and anchor and proof:
        change[MARKER] = {
            **proof, "proposal": proposal, "basis": basis_uid,
            "result": str(_result_uuid(UUID(proposal))), "anchor": anchor,
        }
        if (isinstance(obj, Proposal) and obj.status == Proposal.Status.ACCEPTED
                and obj.created_object_id != change[MARKER]["result"]
                and historical_review_use(obj, export_scope.user) is not None):
            # Older approvals and approvals reusing manual links share a record shape.
            # This is a reference, never an alternative identity for a generated use.
            change[MARKER]["reference"] = obj.created_object_id
            # A page containing the original insertion already serializes the
            # latest decision. Its actual approval update can follow the use.
            if event and SyncChange.objects.filter(
                table_name=event.table_name, row_uuid=event.row_uuid,
                origin_replica=event.origin_replica, seq__gt=event.seq, op=SyncChange.Op.UPDATE,
            ).exists():
                change[MARKER]["later_review"] = True


def has_reference(change):
    marker = change.get(MARKER)
    return isinstance(marker, dict) and "reference" in marker


def check_reference(basis, fields, marker, scope):
    reference = marker["reference"]
    if (fields.get("status") != Proposal.Status.ACCEPTED
            or not isinstance(reference, str) or fields.get("created_object_id") != reference):
        raise applier.Alarm(["created_object_id"])
    candidate = Proposal(
        pk=basis.proposal_id, proceeding=basis.proceeding, kind=fields["kind"],
        status=fields["status"], payload=fields["payload"],
        created_object_type=fields["created_object_type"], created_object_id=reference,
    )
    use = historical_review_use(candidate, scope.user)
    if use is None and marker.get("later_review") is True:
        raise applier.Skip("The referenced link must arrive before the later decision.")
    if not use or not scope.allowed(EvidenceUse, {use.pk}):
        raise applier.Alarm(["created_object_id"])


def _wire_ids(change, model, marker):
    try:
        ids = {kind: UUID(marker[name]) for kind, name in IDENTITIES.items()}
        anchor_uid = UUID(marker["anchor"])
        case_uid = UUID(marker["proceeding"])
        for key in ("match_key", "input_digest", "target_digest", "source"):
            if not re.fullmatch(r"[0-9a-f]{64}", marker[key]):
                raise ValueError(key)
        selection = (ids[Proposal], ids[LinkBasis])
        canonical = reviews.evidence_link_uuids(case_uid, marker["match_key"], marker["input_digest"])
        if selection != canonical and any(uid.version != 7 for uid in selection):
            raise ValueError(MARKER)
        if (change["uuid"] != str(ids[model]) or ids[EvidenceUse] != _result_uuid(ids[Proposal])
                or len(set(ids.values())) != len(ids)):
            raise ValueError(MARKER)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise applier.Alarm([MARKER]) from exc
    return ids, case_uid, anchor_uid


def _check_row(change, model, marker, basis, anchor_uid):
    fields = change.get("fields")
    if not isinstance(fields, dict):
        raise applier.Alarm([MARKER])
    names = ("proceeding",)
    if model is Proposal:
        payload = fields.get("payload")
        if (fields.get("kind") != Proposal.Kind.EVIDENCE_USE
                or not isinstance(payload, dict) or payload.get(reviews.MARKER) != 1
                or payload.get("role") not in EvidenceUse.Direction.values
                or fields.get("status") not in Proposal.Status.values):
            raise applier.Alarm([MARKER])
        if fields["status"] == Proposal.Status.ACCEPTED and (
            fields.get("created_object_type") != EvidenceUse._meta.label or not fields.get("created_object_id")
        ):
            raise applier.Alarm(["created_object_id"])
    elif model is LinkBasis:
        names = (*BASIS_FIELDS, "proposal", "anchor")
    else:
        names = ("proceeding", "acquisition", "proposition", "evidence_item")
        if fields.get("claim") is not None or "claim" not in fields:
            raise applier.Alarm(["claim"])
        if fields.get("direction") not in EvidenceUse.Direction.values:
            raise applier.Alarm(["direction"])
    differences = [name for name in names if name not in fields or fields[name] != marker[name]]
    if model is EvidenceUse and fields.get("anchor") != str(anchor_uid):
        differences.append("anchor")
    if model is not Proposal:
        anchor_pk = pk_for_uuid(Anchor, anchor_uid)
        if anchor_pk and not same_passage(basis.anchor_id, anchor_pk):
            differences.append("anchor")
    if differences:
        raise applier.Alarm(differences)


def match(change, model, scope):
    """Return a scoped equivalent basis and per-model incoming/local UUID pairs."""
    if model not in IDENTITIES or MARKER not in change or change.get("op") == "D":
        return None
    marker = change[MARKER]
    incoming, case_uid, anchor_uid = _wire_ids(change, model, marker)
    case_pk = pk_for_uuid(Proceeding, case_uid)
    basis = LinkBasis.objects.filter(
        proceeding_id=case_pk, match_key=marker["match_key"], input_digest=marker["input_digest"],
    ).select_related(
        "anchor__version", "anchor__run", "anchor__rendition", "proposal__proceeding",
        "proposition", "claim", "acquisition",
    ).first()
    if basis is None:
        return None
    uuids = rows.UuidCache()
    local_proposal = uuids.get(Proposal, basis.proposal_id)
    local_basis = uuids.get(LinkBasis, basis.pk)
    if not has_reference(change) and local_proposal == marker["proposal"] and local_basis == marker["basis"]:
        return None
    if not local_proposal or not local_basis or not _review_available(basis, scope):
        raise applier.Skip("The original review is no longer available.")
    proof = _proof(basis, uuids)
    if proof is None or any(marker.get(key) != value for key, value in proof.items()):
        raise applier.Alarm([MARKER])
    _check_row(change, model, marker, basis, anchor_uid)
    if has_reference(change):
        if model is not Proposal:
            raise applier.Alarm([MARKER])
        check_reference(basis, change["fields"], marker, scope)
    local = {Proposal: UUID(local_proposal), LinkBasis: UUID(local_basis)}
    local[EvidenceUse] = _result_uuid(local[Proposal])
    return basis, {kind: (uid, local[kind]) for kind, uid in incoming.items()}
