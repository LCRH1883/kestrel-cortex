from unittest.mock import Mock

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.testing import make_source
from caseorg_core.documents.models import FamilyLink, UseGrant
from caseorg_core.extraction.tests import client, user  # noqa: F401

from .api_attachment_repair import attachment_repair


def test_attachment_repair_api_scopes_receipts_and_validates_confirmation(client, user, monkeypatch):
    case = Proceeding.objects.get(code="C1")
    parent, version, receipt = make_source(user, case, "EV-9110", [("Email", "embedded")])
    child, leaf, child_receipt = make_source(user, case, "EV-9111", [("Attachment", "embedded")])
    FamilyLink.objects.create(
        parent_version=version, child_version=leaf, child_item=child, child_acquisition=child_receipt,
        locator="1.2", role=FamilyLink.Role.ATTACHMENT,
    )
    preview = Mock(side_effect=lambda **kw: {
        "status": "eligible", "locator": kw["locator"], "parent_request_id": kw["parent_request_id"],
        "reason": "Exact part identity", "token": "preview-token", "sources": {},
    })
    confirm = Mock(return_value={"status": "applied", "correction_id": "decision"})
    monkeypatch.setattr(attachment_repair, "preview_attachment_repair", preview)
    monkeypatch.setattr(attachment_repair, "confirm_attachment_repair", confirm)
    url = f"/api/proceedings/{case.code}/evidence/{parent.label}/attachment-repair"
    assert client.get(url).json() == {
        "candidates": [{"parent_receipt_id": receipt.pk, "locator": "1.2", "status": "eligible",
                        "reason": "Exact part identity"}],
        "corrections": [],
    }
    body = {"parent_receipt_id": receipt.pk, "locator": "1.2"}
    result = client.post(url, {**body, "action": "preview"}, format="json")
    assert result.status_code == 200
    assert result.json()["token"] == "preview-token"
    assert "parent_request_id" not in result.json()
    calls = preview.call_count
    assert client.post(url, {**body, "action": "preview", "parent_receipt_id": child_receipt.pk},
                       format="json").status_code == 404
    assert preview.call_count == calls

    assert client.post(url, {**body, "action": "apply"}, format="json").status_code == 400
    confirm.assert_not_called()
    apply = {**body, "action": "apply", "token": "preview-token", "reason": "Verified"}
    assert client.post(url, apply, format="json").json()["status"] == "applied"
    confirm.assert_called_once_with(actor=user, proceeding=case, parent_request_id=receipt.request_id,
                                    locator="1.2", token="preview-token", reason="Verified")
    UseGrant.objects.filter(acquisition=receipt).update(status=UseGrant.Status.REVOKED)
    assert client.post(url, apply, format="json").status_code == 404
    assert confirm.call_count == 1


def test_second_receipt_correction_keeps_original_and_rechecks_access(client, user):
    from caseorg_core.correspondence.fixtures import email_d
    from caseorg_core.correspondence.models import AttachmentReceiptCorrection
    from caseorg_core.correspondence.services.family import part_request_id
    from caseorg_core.correspondence.services.sorting import with_parts
    from caseorg_core.correspondence.tests.test_mail import ingest
    from caseorg_core.documents.models import Acquisition, EvidenceItem

    case = Proceeding.objects.get(code="C1")
    raw = email_d()
    original = ingest(user, raw, received_from="First mailbox")
    item = EvidenceItem.objects.get(label=original.label)
    ingest(user, raw, attach_to=item, received_from="Second mailbox")
    second = item.acquisitions.get(received_from="Second mailbox")
    url = f"/api/proceedings/{case.code}/evidence/{item.label}/attachment-repair"
    candidates = client.get(url).json()["candidates"]
    candidate = next(row for row in candidates if row["parent_receipt_id"] == second.pk
                     and row["status"] == "eligible")
    locator = candidate["locator"]
    link = FamilyLink.objects.get(parent_version__evidence_item=item, locator=locator)
    first_child = link.child_acquisition_id
    second_child = Acquisition.objects.get(request_id=part_request_id(second, locator))
    assert second_child.pk != first_child

    body = {"parent_receipt_id": second.pk, "locator": locator}
    preview = client.post(url, {**body, "action": "preview"}, format="json").json()
    assert preview["status"] == "eligible"
    assert preview["association"]["child_label"] == second_child.evidence_item.label
    assert not AttachmentReceiptCorrection.objects.exists()

    grant = UseGrant.objects.get(acquisition=second_child, proceeding=case)
    original_status = grant.status
    grant.status = UseGrant.Status.REVOKED
    grant.save(update_fields=["status"])
    apply = {**body, "action": "apply", "token": preview["token"], "reason": "Verified the second receipt"}
    assert client.post(url, apply, format="json").status_code == 400
    hidden = client.post(url, {**body, "action": "preview"}, format="json").json()
    assert hidden["status"] in {"ambiguous", "unavailable"}
    assert "association" not in hidden and "token" not in hidden
    grant.status = original_status
    grant.save(update_fields=["status"])

    ready = client.post(url, {**body, "action": "preview"}, format="json").json()
    apply["token"] = ready["token"]
    result = client.post(url, apply, format="json").json()
    assert result["status"] == "applied"
    assert client.post(url, apply, format="json").json() == {**result, "status": "already_applied"}
    assert AttachmentReceiptCorrection.objects.count() == 1
    recorded = client.get(url).json()["corrections"]
    assert len(recorded) == 1 and recorded[0]["id"] == result["correction_id"]
    assert recorded[0]["current"] and recorded[0]["reason"] == apply["reason"]
    link.refresh_from_db()
    assert link.child_acquisition_id == first_child
    assert second_child in with_parts([second], proceeding=case, actor=user)

    detail = f"/api/proceedings/{case.code}/evidence/{second_child.evidence_item.label}"
    origins = client.get(detail).json()["attachment_origins"]
    assert any(origin.get("correction_id") == result["correction_id"]
               and origin["child_receipt_id"] == second_child.pk for origin in origins)
    grant.status = UseGrant.Status.REVOKED
    grant.save(update_fields=["status"])
    assert not client.get(url).json()["corrections"]
    assert all(origin.get("correction_id") != result["correction_id"]
               for origin in client.get(detail).json()["attachment_origins"])
