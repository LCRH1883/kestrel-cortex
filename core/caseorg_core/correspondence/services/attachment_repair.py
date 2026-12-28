"""Prove and record receipt-specific attachment corrections without changing filing permissions."""

from uuid import uuid4

from django.core import signing
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.utils.crypto import salted_hmac

from caseorg_core.correspondence.models import AttachmentReceiptCorrection, MimePart
from caseorg_core.documents import scope, vault
from caseorg_core.documents.models import Acquisition, DocumentVersion, EvidenceItem, FamilyLink, UseGrant
from caseorg_core.documents.volumes import VolumeOffline
from caseorg_core.review.models import Restriction
from caseorg_core.sync.models import Replica, SyncIdentity

from .family import derive_request_id, existing_part, part_request_id
from .sorting import PART_ROLES

SALT = "correspondence.attachment-receipt-correction"
PREVIEW_AGE = 900


def _result(parent, locator, status, reason, *, sources=None):
    return {
        "parent_request_id": parent.request_id,
        "locator": locator,
        "status": status,
        "reason": reason,
        "sources": sources or {},
    }


def _live_heads(proceeding, parent, locator):
    return AttachmentReceiptCorrection.objects.filter(
        proceeding=proceeding, parent_acquisition=parent, locator=locator, superseded_by__isnull=True,
    )


def _local_legacy_origin(parent, child):
    """A machine-local PK can only prove a key on the installation that minted it."""
    local_uuid = Replica.objects.filter(pk=1).values_list("uuid", flat=True).first()
    if local_uuid is None:
        return False
    return SyncIdentity.objects.filter(
        table_name=Acquisition._meta.db_table,
        row_pk__in=(str(parent.pk), str(child.pk)),
        origin_replica=local_uuid,
        deleted_at__isnull=True,
    ).count() == 2


def _has_verified_bytes(blob, verified_blobs):
    if blob.pk in verified_blobs:
        return verified_blobs[blob.pk]
    try:
        verified = vault.sha256_of(blob.path) == blob.sha256
    except (OSError, VolumeOffline):
        verified = False
    verified_blobs[blob.pk] = verified
    return verified


def _lock_access(proceeding, parent, candidates):
    copies = {parent.pk: parent, **candidates}
    item_ids = {copy.evidence_item_id for copy in copies.values()}
    list(UseGrant.objects.select_for_update().filter(
        proceeding=proceeding, acquisition_id__in=copies,
    ).order_by("pk"))
    list(Acquisition.objects.select_for_update().filter(pk__in=copies).order_by("pk"))
    list(EvidenceItem.objects.select_for_update().filter(pk__in=item_ids).order_by("pk"))
    list(Restriction.objects.select_for_update().filter(
        Q(item_id__in=item_ids) | Q(acquisition_id__in=copies),
    ).order_by("pk"))


def _access_revision(proceeding, *copies):
    copy_ids = [copy.pk for copy in copies]
    grants = UseGrant.objects.filter(
        proceeding=proceeding, acquisition_id__in=copy_ids,
    ).order_by("pk").values_list("pk", "status", "reviewed_at")
    restrictions = Restriction.objects.filter(
        Q(item_id__in=[copy.evidence_item_id for copy in copies]) | Q(acquisition_id__in=copy_ids),
    ).filter(
        Q(proceedings=proceeding) | Q(proceedings__isnull=True),
    ).order_by("pk").values_list("pk", "active", "lifted_at").distinct()
    return {
        "grants": [[pk, status, at.isoformat() if at else None] for pk, status, at in grants],
        "restrictions": [[pk, active, at.isoformat() if at else None] for pk, active, at in restrictions],
    }


def _proof(actor, proceeding, parent, locator, *, lock=False, verified_blobs=None):
    def result(status, reason, *, sources=None):
        return _result(parent, locator, status, reason, sources=sources), None

    if not parent.blob_id:
        return result("reference_only", "This receipt has no stored file.")

    links = FamilyLink.objects.filter(
        parent_version__evidence_item_id=parent.evidence_item_id,
        parent_version__blob_id=parent.blob_id,
        locator=locator,
    )
    parts = MimePart.objects.filter(
        message__native_version__evidence_item_id=parent.evidence_item_id,
        message__native_version__blob_id=parent.blob_id,
        path=locator, role__in=PART_ROLES,
    )
    if lock:
        links = links.select_for_update(of=("self",))
        parts = parts.select_for_update(of=("self",))
    links = list(links.order_by("pk")[:2])
    parts = list(parts.select_related("message__native_version").order_by("pk")[:2])
    if len(links) > 1 or len(parts) > 1:
        return result("ambiguous", "More than one stored occurrence matches this receipt and locator.")
    link = next(iter(links), None)
    part = next(iter(parts), None)
    if link and link.role == FamilyLink.Role.REFERENCE:
        return result("reference_only", "The recorded occurrence is a reference without a stored attachment.")
    if part is None:
        return result("unavailable", "No parsed attachment can establish the locator for this receipt.")
    if part.child_item_id is None and not part.sha256:
        return result("reference_only", "The parsed attachment has no stored file.")
    if link and (link.parent_version_id != part.message.native_version_id or link.role != part.role):
        return result("contradictory", "The parsed and recorded occurrences disagree.")
    item_ids = {item_id for item_id in (part.child_item_id, link.child_item_id if link else None) if item_id}
    if len(item_ids) > 1:
        return result("contradictory", "The parsed and recorded occurrences disagree.")
    if not item_ids or not part.sha256:
        return result("unavailable", "The available sources do not identify both the attachment item and bytes.")

    stable = part_request_id(parent, locator)
    legacy = derive_request_id("mp", parent.pk, locator)
    possible = {
        copy.pk: copy for copy in Acquisition.objects.filter(request_id__in=[stable, legacy])
        .select_related("evidence_item", "blob")
    }
    if lock:
        _lock_access(proceeding, parent, possible)
        parent.refresh_from_db()
        for copy in possible.values():
            copy.refresh_from_db()
        if not scope.decide(actor, proceeding, acquisition=parent).allowed:
            raise Http404("No such receipt in this proceeding")
    visible = {
        copy.request_id: copy for copy in possible.values()
        if scope.decide(actor, proceeding, acquisition=copy).allowed
    }
    if not visible:
        return result("ambiguous", "The occurrence does not establish an available child for this receipt.")
    if len(visible) > 1 and _local_legacy_origin(parent, visible[legacy]):
        return result("ambiguous", "Both stable and local legacy identities match the locator.")
    child = visible.get(stable) or visible.get(legacy)
    if (child.evidence_item_id not in item_ids or not child.blob_id or child.blob.sha256 != part.sha256
            or (part.size is not None and child.blob.size != part.size)):
        return result("contradictory", "The candidate receipt conflicts with the parsed attachment.")
    if child.request_id == legacy and not _local_legacy_origin(parent, child):
        return result("ambiguous", "The legacy key cannot establish the parent receipt on this installation.")
    scoped_choices = Acquisition.objects.filter(pk__in=[copy.pk for copy in visible.values()])
    if existing_part(parent, locator, child.evidence_item, blob_id=child.blob_id, acquisitions=scoped_choices) != child:
        return result("contradictory", "The candidate receipt conflicts with the retained import provenance.")
    if link and link.child_version_id:
        child_version = link.child_version
        if child_version.evidence_item_id != child.evidence_item_id or child_version.blob_id != child.blob_id:
            return result("contradictory", "The occurrence's version conflicts with the candidate receipt.")
    else:
        versions = list(DocumentVersion.objects.filter(
            evidence_item_id=child.evidence_item_id, blob_id=child.blob_id,
        ).order_by("number")[:2])
        if len(versions) != 1:
            status = "ambiguous" if versions else "unavailable"
            return result(status, "The copy does not identify a single stored version.")
        child_version = versions[0]

    if not scope.decide(actor, proceeding, acquisition=parent, version=part.message.native_version).allowed:
        raise Http404("No such receipt in this proceeding")
    if not scope.decide(actor, proceeding, acquisition=child, version=child_version).allowed:
        return result("unavailable", "The attachment version is unavailable in this proceeding.")

    if verified_blobs is None:
        verified_blobs = {}
    if not _has_verified_bytes(parent.blob, verified_blobs) or not _has_verified_bytes(child.blob, verified_blobs):
        return result("unavailable", "The stored bytes could not be verified.")

    heads = list(_live_heads(proceeding, parent, locator).order_by("pk"))
    if len({head.association for head in heads}) > 1:
        return result("ambiguous", "More than one current correction exists for this receipt and locator.")
    previous = next(iter(heads), None)
    if previous and not scope.decide(actor, proceeding, acquisition=previous.child_acquisition).allowed:
        return result("unavailable", "The current correction is unavailable in this proceeding.")
    sources = {
        "parent_request_id": parent.request_id,
        "parent_version": part.message.native_version.number,
        "parent_sha256": parent.blob.sha256,
        "locator": locator,
        "child_request_id": child.request_id,
        "child_version": child_version.number,
        "child_sha256": child.blob.sha256,
        "identity": "stable" if child.request_id == stable else "legacy",
        "family_occurrence": link.occurrence if link else None,
    }
    if previous and previous.association == (part.message.native_version_id, child.pk, child_version.pk):
        return result("already_correct", "A recorded correction already identifies this receipt and attachment.",
                      sources=sources)
    if len(heads) > 1:
        return result("ambiguous", "The new association conflicts with corrections recorded on multiple installations.")
    if not previous and link and link.child_acquisition_id == child.pk and link.child_version_id == child_version.pk:
        return result("already_correct", "The occurrence already identifies this receipt and attachment.", sources=sources)

    data = _result(parent, locator, "eligible", "The retained sources identify one exact attachment receipt.",
                   sources=sources)
    data["association"] = {"child_label": child.evidence_item.label, "child_version": child_version.number,
                           "child_request_id": child.request_id}
    occurrence_state = (link.pk, link.child_acquisition_id, link.child_version_id) if link else None
    proof_revision = salted_hmac(f"{SALT}.occurrence", repr((part.pk, occurrence_state))).hexdigest()
    return data, (child, child_version, previous, part.message.native_version, proof_revision)


def _visible_parent(actor, proceeding, parent_request_id):
    parent = scope.visible_acquisitions(proceeding).filter(request_id=parent_request_id).select_related("blob").first()
    if parent is None or not scope.decide(actor, proceeding, acquisition=parent).allowed:
        raise Http404("No such receipt in this proceeding")
    return parent


def _snapshot(actor, proceeding, parent, locator, data, proposal):
    child, version, previous, parent_version, proof_revision = proposal
    return {
        "reviewer": actor.pk,
        "proceeding": proceeding.pk,
        "parent": parent.request_id,
        "locator": locator,
        "sources": data["sources"],
        "version": version.pk,
        "parent_version": parent_version.pk,
        "proof_revision": proof_revision,
        "supersedes": str(previous.pk) if previous else None,
        "access": salted_hmac(f"{SALT}.access", repr(_access_revision(proceeding, parent, child))).hexdigest(),
    }


def preview_attachment_repair(*, actor, proceeding, parent_request_id, locator, verified_blobs=None, issue_token=True):
    parent = _visible_parent(actor, proceeding, parent_request_id)
    data, proposal = _proof(actor, proceeding, parent, locator, verified_blobs=verified_blobs)
    if proposal is not None and issue_token:
        snapshot = _snapshot(actor, proceeding, parent, locator, data, proposal)
        # Compare a second serialization on confirmation, including the exact grant revisions.
        data["token"] = signing.dumps({"snapshot": snapshot, "id": str(uuid4())}, salt=SALT)
    return data


@transaction.atomic
def confirm_attachment_repair(*, actor, proceeding, parent_request_id, locator, token, reason):
    try:
        signed = signing.loads(token, salt=SALT, max_age=PREVIEW_AGE)
    except signing.BadSignature as exc:
        raise ValidationError("The preview expired or is invalid. Preview the correction again.") from exc
    reason = reason.strip()
    if not reason or len(reason) > 4000:
        raise ValidationError("Enter a reason of up to 4000 characters for the correction.")

    proceeding = type(proceeding).objects.select_for_update(no_key=True).filter(
        pk=proceeding.pk, trashed_at__isnull=True,
    ).first()
    if proceeding is None:
        raise Http404("No such proceeding")
    parent = _visible_parent(actor, proceeding, parent_request_id)
    snapshot = signed["snapshot"]
    if (snapshot["reviewer"], snapshot["proceeding"], snapshot["parent"], snapshot["locator"]) != (
        actor.pk, proceeding.pk, parent.request_id, locator,
    ):
        raise ValidationError("The preview does not match this receipt and reviewer.")
    data, proposal = _proof(actor, proceeding, parent, locator, lock=True)
    decided = AttachmentReceiptCorrection.objects.filter(
        pk=signed["id"], proceeding=proceeding, parent_acquisition=parent, locator=locator,
    ).first()
    if decided and scope.decide(
        actor, proceeding, acquisition=decided.child_acquisition, version=decided.child_version,
    ).allowed:
        return {"status": "already_applied", "correction_id": str(decided.pk)}
    if proposal is None or snapshot != _snapshot(actor, proceeding, parent, locator, data, proposal):
        raise ValidationError("The receipt, sources, or access changed. Preview the correction again.")

    child, child_version, previous, parent_version, _ = proposal
    correction = AttachmentReceiptCorrection.objects.create(
        pk=signed["id"], proceeding=proceeding, parent_acquisition=parent, child_acquisition=child,
        child_version=child_version, parent_version=parent_version, locator=locator,
        actor=actor, reason=reason, sources=data["sources"],
        supersedes=previous,
    )
    return {"status": "applied", "correction_id": str(correction.pk)}
