"""Explicit copy selection for a single, scoped literal-search candidate."""

from collections import defaultdict

from django.core import signing
from django.db import transaction
from django.db.models import Exists, OuterRef

from caseorg_core.ai.services.proposals import ProposalError
from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.models import Anchor
from caseorg_core.citations.services import current_run_ids
from caseorg_core.documents import scope
from caseorg_core.documents.models import UseGrant
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.review import policy
from caseorg_legal.arguments.models import EvidenceUse
from caseorg_legal.arguments.proposal_handlers import propose_evidence_use

from ..models import LinkBasis
from .common import AnalysisError
from .link_targets import read_claim_targets

SALT = "caseorg.evidence-copy-selection.v1"


def _acquisitions(proceeding, available_by):
    copies = scope.visible_acquisitions(proceeding)
    if available_by is not None:
        # Receipt by another case, the author's date and ingestion time are not evidence of availability.
        copies = copies.filter(origin_proceeding=proceeding, received_on__lte=available_by)
    return copies


def eligible_versions(proceeding, available_by=None):
    """Latest permitted version for each item with an eligible litigation copy."""
    versions = scope.all_visible_versions(proceeding).select_related("evidence_item")
    grants = scope.approved_grants(proceeding).filter(purpose=UseGrant.Purpose.LITIGATION)
    return versions.filter(Exists(_acquisitions(proceeding, available_by).filter(
        evidence_item_id=OuterRef("evidence_item_id"), blob_id=OuterRef("blob_id"),
        pk__in=grants.values("acquisition_id"),
    ))).order_by("evidence_item_id", "-number").distinct("evidence_item_id")


def readings(user, proceeding, reading_run_id, available_by=None):
    """Bulk permission check, retaining the exact ordered copy IDs for the cursor."""
    versions = eligible_versions(proceeding, available_by)
    if reading_run_id is not None:
        item_id = ExtractionRun.objects.filter(pk=reading_run_id).values("version__evidence_item_id")[:1]
        versions = versions.filter(evidence_item_id__in=item_id)
    permitted = policy.readable_versions(user, proceeding, versions, policy.UI)
    by_item = {item: (pk, blob) for pk, item, blob in permitted.values_list("pk", "evidence_item_id", "blob_id")}
    grants = scope.approved_grants(proceeding).filter(purpose=UseGrant.Purpose.LITIGATION)
    allowed = _acquisitions(proceeding, available_by).filter(
        evidence_item_id__in=by_item, pk__in=grants.values("acquisition_id"),
    ).order_by("created_at", "pk")
    grouped = defaultdict(list)
    for pk, item, blob in allowed.values_list("pk", "evidence_item_id", "blob_id"):
        version_id, expected = by_item[item]
        if blob == expected:
            grouped[version_id].append(pk)
    copies = {key: tuple(value) for key, value in grouped.items()}
    runs = current_run_ids(copies)
    if reading_run_id is not None and reading_run_id not in runs.values():
        raise AnalysisError("Reading unavailable.", 404, "reading_unavailable")
    return runs, copies


def eligible_copies(user, proceeding, version, available_by=None):
    grants = scope.approved_grants(proceeding).filter(purpose=UseGrant.Purpose.LITIGATION)
    copies = _acquisitions(proceeding, available_by).filter(
        evidence_item_id=version.evidence_item_id, blob_id=version.blob_id,
        pk__in=grants.values("acquisition_id"),
    ).select_related("evidence_item").order_by("created_at", "pk")
    return tuple(copy for copy in copies if policy.decide(
        user, proceeding, version=version, acquisition=copy, destination=policy.UI,
    ).allowed)


def selection_basis(proceeding, target, proposition, anchor):
    return LinkBasis.objects.filter(
        proceeding=proceeding, proposition_id=proposition["id"], claim_id=target["id"],
        target_digest=target["digest"], anchor__version_id=anchor.version_id, anchor__run_id=anchor.run_id,
        anchor__segments=anchor.segments, anchor__kind=anchor.kind,
    ).select_related("proposal").order_by("pk").first()


def options(user, proceeding, target, proposition, anchor, copies):
    common = [user.pk, proceeding.pk, target["local_id"], proposition["local_id"],
              target["digest"], anchor.pk, anchor.quote_sha256]
    return [{
        "token": signing.dumps([*common, copy.pk], salt=SALT),
        "id": copy.pk, "original_filename": copy.original_filename,
        "received_from": copy.received_from,
        "received_on": copy.received_on.isoformat() if copy.received_on else None,
    } for copy in copies]


def _unavailable():
    return AnalysisError("This copy selection is unavailable. Find evidence again.", 404, "copy_unavailable")


@transaction.atomic
def choose(user, proceeding, token):
    # Use the same publication mutex as regular candidate creation. Foreign-key inserts remain compatible.
    from .evidence_matching import _blocks

    try:
        actor_id, case_id, claim_id, proposition_id, digest, anchor_id, quote_hash, acquisition_id = signing.loads(
            token, salt=SALT, max_age=15 * 60,
        )
    except signing.BadSignature as exc:
        raise _unavailable() from exc
    if actor_id != user.pk or case_id != proceeding.pk or not user.is_active:
        raise _unavailable()
    proceeding = Proceeding.objects.select_for_update(no_key=True).filter(pk=proceeding.pk).first()
    if proceeding is None:
        raise _unavailable()
    target = read_claim_targets(proceeding, claim_local_id=claim_id, proposition_local_id=proposition_id)
    if target is None or target["digest"] != digest:
        raise _unavailable()
    proposition, = target["propositions"]
    anchor = Anchor.objects.filter(
        pk=anchor_id, version__in=scope.all_visible_versions(proceeding), quote_sha256=quote_hash,
        version__evidence_item__area="",
    ).select_related("version__evidence_item", "run__version").first()
    if anchor is None or not anchor.run_id or current_run_ids([anchor.version_id]).get(anchor.version_id) != anchor.run_id:
        raise _unavailable()
    active = eligible_versions(proceeding).filter(evidence_item_id=anchor.version.evidence_item_id)
    if active.values_list("pk", flat=True).first() != anchor.version_id:
        raise _unavailable()
    if acquisition_id not in {copy.pk for copy in eligible_copies(user, proceeding, anchor.version)}:
        raise _unavailable()
    selected_blocks = {segment["block_id"] for segment in anchor.segments}
    if not selected_blocks or _blocks(proceeding, anchor.run).filter(pk__in=selected_blocks).count() != len(selected_blocks):
        raise _unavailable()
    basis = selection_basis(proceeding, target, proposition, anchor)
    if basis and basis.acquisition_id != acquisition_id:
        raise AnalysisError("This passage already has a proposal with a selected copy.", 409, "copy_already_selected")
    try:
        proposal = propose_evidence_use(
            user, proceeding, proposition_id=proposition["id"], anchor_id=anchor.pk, acquisition_id=acquisition_id,
            role=EvidenceUse.Direction.CONTEXT, title="Review evidence for this fact",
            note="Review the selected evidence copy in the context of this fact.",
            claim_local_id=claim_id, claim_target_digest=digest, rule="selected-claim-literal-v1",
        )
    except ProposalError as exc:
        if exc.status in (403, 404):
            raise _unavailable() from exc
        raise AnalysisError(str(exc), exc.status, "proposal_unavailable") from exc
    return {
        "anchor_id": anchor.pk, "acquisition_id": acquisition_id,
        "proposal_id": proposal.pk, "proposal_status": proposal.status,
    }
