"""Test helpers shared by drafts and search tests. Synthetic data only."""

import hashlib
import uuid

from django.contrib.auth import get_user_model
from django.core.management import call_command
from rest_framework.test import APIClient

from caseorg_core.documents import seed as documents_seed
from caseorg_core.documents.models import Acquisition, Blob, CaseEvidence, DocumentVersion, EvidenceItem, UseGrant
from caseorg_core.extraction import jobs
from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_core.extraction.pdf import normalize_for_search

PASSWORD = "a-long-test-password"


def setup_proceedings(monkeypatch):
    monkeypatch.setenv("DEMO_USERNAME", "tester")
    monkeypatch.setenv("DEMO_PASSWORD", PASSWORD)
    call_command("seed_demo", "--no-files")
    return get_user_model().objects.get(username="tester")


def client_for(user) -> APIClient:
    c = APIClient()
    assert c.login(username=user.get_username(), password=PASSWORD)
    return c


def seed_evidence(user, ocr: bool = False) -> None:
    """EV-0042 (C1, C2, C3), EV-0043 (C1, page 2 scanned) and EV-0901 (C3 only), extracted.

    OCR of EV-0043 takes a few seconds, so it only runs when asked for.
    """
    documents_seed.seed(user)
    for run in ExtractionRun.objects.filter(status=ExtractionRun.Status.PENDING).select_related(
        "version__evidence_item"
    ):
        if ocr or run.version.evidence_item.label != "EV-0043":
            jobs.run_extraction(run.id)


def block(label: str, page: int, proceeding: str = "C1") -> SourceBlock:
    return (
        SourceBlock.objects.filter(
            run__version__evidence_item__proceeding__code=proceeding,
            run__version__evidence_item__label=label,
            page=page,
            run__status=ExtractionRun.Status.READY,
        )
        .order_by("-run__generation")
        .first()
    )


def revoke(label: str, code: str) -> None:
    UseGrant.objects.filter(acquisition__evidence_item__label=label, proceeding__code=code).update(
        status=UseGrant.Status.REVOKED
    )


def make_text_source(user, proceeding, label: str, pages: list[str], origin: str = "embedded") -> DocumentVersion:
    """A permitted item with one READY run built from text (no PDF), e.g. for Korean text."""
    digest = hashlib.sha256(f"{label}-{uuid.uuid4()}".encode()).hexdigest()
    blob = Blob.objects.create(
        proceeding=proceeding, sha256=digest, size=1, media_type="application/pdf", relative_path=f"t/{digest}"
    )
    item = EvidenceItem.objects.create(
        proceeding=proceeding, label=label, title=f"{label} (synthetic test)", created_by=user, is_synthetic=True
    )
    version = DocumentVersion.objects.create(evidence_item=item, number=1, blob=blob, original_name=f"{label}.pdf",
                                             kind=DocumentVersion.Kind.PDF, created_by=user)
    acq = Acquisition.objects.create(evidence_item=item, blob=blob, original_filename=f"{label}.pdf",
                                     request_id=uuid.uuid4().hex, created_by=user)
    UseGrant.objects.create(acquisition=acq, proceeding=proceeding, status=UseGrant.Status.APPROVED)
    CaseEvidence.objects.create(proceeding=proceeding, evidence_item=item)
    run = ExtractionRun.objects.create(version=version, generation=1, profile="test",
                                       status=ExtractionRun.Status.READY, page_count=len(pages))
    for i, text in enumerate(pages, start=1):
        SourceBlock.objects.create(run=run, order=i, page=i, origin=origin, text=text,
                                   search_text=normalize_for_search(text), words=[])
    return version
