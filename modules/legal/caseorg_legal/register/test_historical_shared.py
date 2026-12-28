"""Records shared by the historical register tests (no tests here)."""

from datetime import datetime

from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence.models import Correspondence, CorrespondenceParticipant, EmailMessage
from caseorg_core.documents.models import Acquisition, Blob, DocumentVersion, EvidenceItem, UseGrant

from .models import DocumentClass, DocumentType


def _doc_type(code: str, name: str, home_class: int = DocumentClass.PLEADINGS, is_pleading: bool = True) -> DocumentType:
    dt, _ = DocumentType.objects.get_or_create(
        code=code,
        defaults={"name": name, "home_class": home_class, "is_pleading": is_pleading},
    )
    return dt


def _make_evidence_version(user, proceeding: Proceeding, label: str, *, grant_status: str = UseGrant.Status.APPROVED):
    blob, _ = Blob.objects.get_or_create(
        sha256=f"{label:<64}"[:64].replace(" ", "0"),
        defaults={"size": 64, "media_type": "application/pdf", "relative_path": f"test/{label}.pdf"},
    )
    item = EvidenceItem.objects.create(proceeding=proceeding, label=label, title=label, created_by=user)
    dv = DocumentVersion.objects.create(
        evidence_item=item, number=1, blob=blob, kind="pdf", original_name=f"{label}.pdf", created_by=user
    )
    acq = Acquisition.objects.create(
        evidence_item=item,
        blob=blob,
        original_filename=f"{label}.pdf",
        method=Acquisition.Method.FILED,
        origin_proceeding=proceeding,
        request_id=f"req-{label}",
        created_by=user,
    )
    grant = UseGrant.objects.create(
        acquisition=acq, proceeding=proceeding, status=grant_status, reviewed_by=user
    )
    return dv, acq, grant


def _make_imported_email(
    user,
    proceeding: Proceeding,
    label: str,
    subject: str,
    *,
    sent_at: datetime | None = None,
    received_at: datetime | None = None,
    direction: str = Correspondence.Direction.INCOMING,
    grant_status: str = UseGrant.Status.APPROVED,
    sender: tuple[str, str] | None = None,
    recipients: list[tuple[str, str]] | None = None,
):
    dv, acq, grant = _make_evidence_version(user, proceeding, label, grant_status=grant_status)
    item = dv.evidence_item
    item.area = "correspondence"
    item.title = subject
    item.save(update_fields=["area", "title"])
    corr = Correspondence.objects.create(
        evidence_item=item,
        type=Correspondence.Type.EMAIL,
        subject=subject,
        sent_at=sent_at,
        received_at=received_at,
        direction=direction,
    )
    msg = EmailMessage.objects.create(correspondence=corr, native_version=dv, parser_version="test")
    if sender:
        CorrespondenceParticipant.objects.create(
            correspondence=corr,
            role=CorrespondenceParticipant.Role.FROM,
            position=0,
            display_name=sender[0],
            address=sender[1],
        )
    for idx, rec in enumerate(recipients or ()):
        CorrespondenceParticipant.objects.create(
            correspondence=corr,
            role=CorrespondenceParticipant.Role.TO,
            position=idx,
            display_name=rec[0],
            address=rec[1],
        )
    return corr, msg, dv, acq, grant
