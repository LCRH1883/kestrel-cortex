import pytest
from rest_framework.exceptions import ValidationError

from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence.apps import ATTACHMENT_RECEIPT_CORRECTIONS_CAPABILITY
from caseorg_core.correspondence.fixtures import email_d
from caseorg_core.correspondence.models import AttachmentReceiptCorrection
from caseorg_core.correspondence.services.attachment_repair import confirm_attachment_repair, preview_attachment_repair
from caseorg_core.correspondence.services.family import derive_request_id, part_request_id
from caseorg_core.correspondence.services.sorting import with_parts
from caseorg_core.documents.models import Acquisition, EvidenceItem, FamilyLink, UseGrant
from caseorg_core.sync import hooks
from caseorg_core.sync.models import SyncIdentity

from .test_mail import ingest


def test_legacy_receipt_proof_is_local_and_checks_provenance(user):
    case = Proceeding.objects.get(code="C1")
    raw = email_d()
    first = ingest(user, raw, received_from="First mailbox")
    item = EvidenceItem.objects.get(label=first.label)
    ingest(user, raw, attach_to=item, received_from="Second mailbox")
    parent = item.acquisitions.get(received_from="Second mailbox")
    link = FamilyLink.objects.filter(parent_version__evidence_item=item).first()
    child = Acquisition.objects.get(request_id=part_request_id(parent, link.locator))
    Acquisition.objects.filter(pk=child.pk).update(request_id=derive_request_id("mp", parent.pk, link.locator))
    args = {"actor": user, "proceeding": case, "parent_request_id": parent.request_id, "locator": link.locator}

    result = preview_attachment_repair(**args)
    assert result["status"] == "eligible"
    assert result["sources"]["identity"] == "legacy"

    competitor = Acquisition.objects.create(
        request_id=part_request_id(parent, link.locator), evidence_item=child.evidence_item,
        blob=child.blob, created_by=user, original_filename=child.original_filename,
    )
    permission = UseGrant.objects.create(
        proceeding=case, acquisition=competitor, status=UseGrant.Status.APPROVED,
    )
    assert preview_attachment_repair(**args)["status"] == "ambiguous"
    permission.status = UseGrant.Status.REVOKED
    permission.save(update_fields=["status"])
    assert preview_attachment_repair(**args)["status"] == "eligible"

    Acquisition.objects.filter(pk=child.pk).update(received_from="Unrelated mailbox")
    assert preview_attachment_repair(**args)["status"] == "contradictory"
    Acquisition.objects.filter(pk=child.pk).update(received_from=parent.received_from)

    identity = SyncIdentity.objects.filter(table_name=Acquisition._meta.db_table, row_pk=str(child.pk))
    identity.update(origin_replica=None)
    assert preview_attachment_repair(**args)["status"] == "ambiguous"


def test_correction_sync_requires_peer_capability():
    change = {"model": AttachmentReceiptCorrection._meta.label}
    assert not hooks.supports_batch([change], set())
    assert hooks.supports_batch([change], {ATTACHMENT_RECEIPT_CORRECTIONS_CAPABILITY})


def test_agreeing_offline_corrections_keep_filing_available(user):
    case = Proceeding.objects.get(code="C1")
    raw = email_d()
    first = ingest(user, raw, received_from="First mailbox")
    item = EvidenceItem.objects.get(label=first.label)
    ingest(user, raw, attach_to=item, received_from="Second mailbox")
    parent = item.acquisitions.get(received_from="Second mailbox")
    link = FamilyLink.objects.filter(parent_version__evidence_item=item).first()
    args = {"actor": user, "proceeding": case, "parent_request_id": parent.request_id, "locator": link.locator}
    preview = preview_attachment_repair(**args)
    confirm_attachment_repair(**args, token=preview["token"], reason="Verified by the first installation")
    decision = AttachmentReceiptCorrection.objects.get()
    copied = {
        "actor": user, "proceeding": case, "parent_acquisition": parent, "parent_version": decision.parent_version,
        "child_version": decision.child_version, "locator": link.locator, "sources": decision.sources,
    }
    AttachmentReceiptCorrection.objects.create(
        **copied, child_acquisition=decision.child_acquisition, reason="Verified by the second installation",
    )
    assert AttachmentReceiptCorrection.objects.count() == 2
    assert preview_attachment_repair(**args)["status"] == "already_correct"
    assert decision.child_acquisition in with_parts([parent], proceeding=case, actor=user)

    AttachmentReceiptCorrection.objects.create(
        **copied, child_acquisition=link.child_acquisition, reason="Conflicting decision from another installation",
    )
    assert preview_attachment_repair(**args)["status"] == "ambiguous"
    with pytest.raises(ValidationError, match="Cannot identify the exact attachment receipt"):
        with_parts([parent], proceeding=case, actor=user)
