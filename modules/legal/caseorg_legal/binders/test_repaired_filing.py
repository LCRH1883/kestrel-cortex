"""A reviewed historical attachment follows its own email receipt when filed."""

from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence import fixtures
from caseorg_core.correspondence.models import AttachmentReceiptCorrection
from caseorg_core.documents.models import Acquisition, FamilyLink, UseGrant

from caseorg_core.correspondence.tests.conftest import client, user  # noqa: F401
from caseorg_core.correspondence.tests.test_mail import ingest, ingest_shared, message

from .models import BinderEdition


def test_repaired_second_receipt_moves_with_its_attachment(client, user):
    attachment = fixtures.consultant_pdf()
    data = fixtures.with_attachment("Two receipts", "<two@example.invalid>", attachment, "receipt.pdf")
    first = ingest(user, data, code="C1", received_from="First mailbox")
    mail = message(first.label)
    parent = mail.correspondence.evidence_item
    ingest_shared(user, data, parent, "C2", received_from="Second mailbox")
    second = parent.acquisitions.get(received_from="Second mailbox")
    link = FamilyLink.objects.get(parent_version=mail.native_version)
    original = link.child_acquisition
    second_child = link.child_item.acquisitions.get(received_from="Second mailbox")
    assert second_child.pk != original.pk
    base = f"/api/proceedings/C2/evidence/{parent.label}"
    url = f"{base}/attachment-repair"
    args = {"parent_receipt_id": second.pk, "locator": link.locator}
    binder = client.post("/api/proceedings/C2/binders", {"title": "Filed receipt"}, format="json")
    assert binder.status_code == 201, binder.content
    edition_id = binder.json()["editions"][0]["id"]
    edition_url = f"/api/proceedings/C2/binder-editions/{edition_id}"
    leaves = client.post(f"{edition_url}/leaves", {"volume": 1, "tab": "1", "leaf_start": 1,
                         "label": link.child_item.label, "version": link.child_version.number, "page_start": 1},
                         format="json")
    assert leaves.status_code == 201, leaves.content
    frozen = client.post(f"{edition_url}/freeze")
    assert frozen.status_code == 200, frozen.content
    manifest = BinderEdition.objects.values_list("manifest", "manifest_sha256").get(pk=edition_id)
    before = list(UseGrant.objects.order_by("pk").values())
    preview = client.post(url, {**args, "action": "preview"}, format="json")
    assert preview.status_code == 200, preview.content
    assert preview.json()["status"] == "eligible"
    body = {**args, "action": "apply", "reason": "Confirmed the second receipt.", "token": preview.json()["token"]}
    applied = client.post(url, body, format="json")
    assert applied.status_code == 200 and applied.json()["status"] == "applied", applied.content
    retry = client.post(url, body, format="json")
    assert retry.json()["status"] == "already_applied"
    decision = AttachmentReceiptCorrection.objects.get(parent_acquisition=second)
    assert decision.child_acquisition_id == second_child.pk
    assert before == list(UseGrant.objects.order_by("pk").values())
    link.refresh_from_db()
    assert link.child_acquisition_id == original.pk
    assert mail.native_version.blob.path.read_bytes() == data
    assert link.child_version.blob.path.read_bytes() == attachment
    assert BinderEdition.objects.values_list("manifest", "manifest_sha256").get(pk=edition_id) == manifest

    target = Proceeding.objects.create(code="R3", title="Receipt target")
    move = client.get(f"{base}/move", {"to": target.code})
    assert move.status_code == 200, move.content
    assert move.json()["receipts"] == move.json()["parts"] == 1
    result = client.post(f"{base}/move", {"to": target.code, "reason": "Reviewed receipt",
                                         "preview": move.json()["preview"]}, format="json")
    assert result.status_code == 200, result.content
    # The target case gets its own copies of the second receipt and its attachment, and nothing from the first.
    moved = Acquisition.objects.filter(grants__proceeding=target, grants__status="approved")
    assert {(a.received_from, a.blob.sha256) for a in moved} == {
        (a.received_from, a.blob.sha256) for a in (second, second_child)}
    assert not {second.pk, second_child.pk} & {a.pk for a in moved}
    assert original.grants.filter(proceeding__code="C1", status="approved").exists()
    assert client.get(base).status_code == 404
    history = client.get(f"/api/proceedings/R3/evidence/{result.json()['new_label']}").json()
    assert [row["id"] for row in history["acquisitions"]] == [moved.get(evidence_item__label=result.json()['new_label']).pk]
    assert history["acquisitions"][0]["grants"][0]["history"][0]["to_status"] == "approved"
