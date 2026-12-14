"""Correspondence has its own numbers (COR-0001) and is not evidence; "Mark as evidence" makes an evidence copy."""

import io
import uuid
from email.message import EmailMessage
from hashlib import sha256

import pytest

from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence import fixtures
from caseorg_core.correspondence.models import Correspondence
from caseorg_core.correspondence.separate import separate_correspondence
from caseorg_core.correspondence.services.ingest import MailOptions, import_mail_file
from caseorg_core.documents import numbering
from caseorg_core.documents.models import CaseEvidence, DocumentVersion, EvidenceItem, FamilyLink


def ingest(user, data: bytes, **opts):
    proceeding = Proceeding.objects.get(code="C1")
    return import_mail_file(user=user, stream=io.BytesIO(data), filename="message.eml", request_id=uuid.uuid4().hex,
                            options=MailOptions(proceeding=proceeding, **opts))


def placed(item: EvidenceItem) -> str:
    return CaseEvidence.objects.get(proceeding__code="C1", evidence_item=item).placed_in


@pytest.mark.django_db
def test_imported_email_and_its_attachments_are_correspondence(user):
    out = ingest(user, fixtures.email_a())
    assert out.label.startswith("COR-")
    item = EvidenceItem.objects.get(label=out.label)
    assert item.area == "correspondence" and placed(item) == "correspondence"
    children = FamilyLink.objects.filter(parent_version__evidence_item=item)
    assert children.exists()
    for link in children:
        assert link.child_item.label.startswith("COR-") and placed(link.child_item) == "correspondence"


@pytest.mark.django_db
def test_unnamed_spreadsheet_parts_are_typed_by_content_and_remain_correspondence(user):
    mail = EmailMessage()
    mail["From"] = "report@example.invalid"
    mail["To"] = "recipient@example.invalid"
    mail["Subject"] = "Synthetic attachments"
    mail.set_content("Attached files.")
    parts = [
        ("text", "x-csv", b"Date,Amount\n2026-04-20,35.07\n", DocumentVersion.Kind.CSV),
        ("text", "csv", bytes(range(128)), DocumentVersion.Kind.OTHER),
        ("application", "vnd.openxmlformats-officedocument.spreadsheetml.sheet",
         b"Plain text, not a workbook package", DocumentVersion.Kind.OTHER),
    ]
    for media, subtype, content, _ in parts:
        mail.add_attachment(content, maintype=media, subtype=subtype, disposition="attachment")
    parent = ingest(user, mail.as_bytes(), synthetic=True)
    links = FamilyLink.objects.filter(parent_version__evidence_item__label=parent.label).order_by("locator")
    for link, (_, _, content, expected) in zip(links, parts, strict=True):
        version = link.child_version
        assert link.child_item.label.startswith("COR-") and placed(link.child_item) == "correspondence"
        assert version.kind == expected and version.blob.sha256 == sha256(content).hexdigest()
        if expected == DocumentVersion.Kind.OTHER:
            assert version.extraction_runs.get().status == "unsupported"


@pytest.mark.django_db
def test_mark_as_evidence_copies_the_email_once(user, client):
    out = ingest(user, fixtures.email_a())
    url = f"/api/proceedings/C1/correspondence/{out.label}/evidence-status"
    r = client.patch(url, {"in_evidence": True}, format="json")
    assert r.status_code == 200, r.content
    body = r.json()
    assert body["label"] == out.label and body["in_evidence"] is True
    copy = EvidenceItem.objects.get(label=body["evidence_label"])
    assert copy.label.startswith("EV-") and copy.area == "" and copy.copied_from.label == out.label
    assert placed(copy) == ""
    # The original stays correspondence; marking again gives the same copy.
    assert EvidenceItem.objects.get(label=out.label).area == "correspondence"
    assert client.patch(url, {"in_evidence": True}, format="json").json()["evidence_label"] == copy.label
    # Clearing the mark leaves the copy alone.
    assert client.patch(url, {"in_evidence": False}, format="json").json()["in_evidence"] is False
    assert EvidenceItem.objects.filter(pk=copy.pk, trashed_at__isnull=True).exists()


@pytest.mark.django_db
def test_import_straight_into_evidence_makes_a_copy(user):
    out = ingest(user, fixtures.email_a(), in_evidence=True)
    assert out.label.startswith("COR-")
    assert EvidenceItem.objects.filter(copied_from__label=out.label, area="").count() == 1


@pytest.mark.django_db
def test_old_correspondence_only_emails_get_cor_numbers(user):
    kept = ingest(user, fixtures.email_a())
    marked = ingest(user, fixtures.email_b())
    # Simulate legacy evidence numbers with explicit filing for only one message.
    for out in (kept, marked):
        item = EvidenceItem.objects.get(label=out.label)
        numbering.renumber(item, "")
        CaseEvidence.objects.filter(evidence_item=item).update(placed_in="correspondence" if out is kept else "")
    old_kept = EvidenceItem.objects.get(label_aliases__label=kept.label)
    assert old_kept.label.startswith("EV-")
    marked_item = EvidenceItem.objects.get(label_aliases__label=marked.label)
    Correspondence.objects.filter(evidence_item=marked_item).update(in_evidence=True)

    done = separate_correspondence()
    old_kept.refresh_from_db()
    marked_item.refresh_from_db()
    assert old_kept.label.startswith("COR-") and placed(old_kept) == "correspondence"
    assert marked_item.label.startswith("EV-")  # marked as evidence: stays evidence
    assert any(old_kept.label in line for line in done)
    assert numbering.resolve(kept.label) == old_kept
    assert separate_correspondence() == []  # nothing left to do
