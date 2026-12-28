"""Synthetic production fixtures: two cases, evidence built row by row with chosen grants, runs and areas."""

import io
import itertools

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import fixtures, vault
from caseorg_core.documents.models import Acquisition, CaseEvidence, DocumentVersion, EvidenceItem, UseGrant
from caseorg_core.extraction.models import ExtractionRun

PASSWORD = "a-long-synthetic-password"
_n = itertools.count(1)


class World:
    def __init__(self, user, case, other):
        self.user, self.case, self.other = user, case, other

    def blob(self, text: str, media_type="application/pdf", data: bytes | None = None):
        data = data if data is not None else fixtures.text_pdf([[text]], title="Synthetic")
        blob, _ = vault.commit(vault.receive(io.BytesIO(data)), media_type)
        return blob

    def item(self, label=None, *, title="Synthetic letter", case=None, audience=UseGrant.Audience.SHAREABLE,
             status=UseGrant.Status.APPROVED, kind=DocumentVersion.Kind.PDF, run=ExtractionRun.Status.READY,
             area="", ocr_pages=None, grant=True):
        case = case or self.case
        n = next(_n)
        label = label or f"EV-{9000 + n:04d}"
        item = EvidenceItem.objects.create(label=label, title=title, created_by=self.user, is_synthetic=True,
                                           area=area)
        CaseEvidence.objects.create(proceeding=case, evidence_item=item, placed_in=area)
        version = self.version(item, f"{label} body {n}", kind=kind, run=run, ocr_pages=ocr_pages, case=case,
                               audience=audience, status=status, grant=grant)
        return item, version

    def version(self, item, text, *, kind=DocumentVersion.Kind.PDF, run=ExtractionRun.Status.READY, case=None,
                audience=UseGrant.Audience.SHAREABLE, status=UseGrant.Status.APPROVED, ocr_pages=None, grant=True):
        case = case or self.case
        media = "application/pdf" if kind == DocumentVersion.Kind.PDF else "application/octet-stream"
        data = None if kind == DocumentVersion.Kind.PDF else f"{text}".encode()
        blob = self.blob(text, media, data)
        acq = Acquisition.objects.create(
            evidence_item=item, blob=blob, original_filename=f"{item.label}.bin",
            method=Acquisition.Method.OWN_RECORDS, request_id=f"req-{item.label}-{blob.sha256[:12]}",
            created_by=self.user,
        )
        if grant:
            UseGrant.objects.create(acquisition=acq, proceeding=case, audience=audience, status=status,
                                    reviewed_by=self.user, reviewed_at=timezone.now())
        number = (item.versions.count() or 0) + 1
        version = DocumentVersion.objects.create(evidence_item=item, number=number, blob=blob,
                                                 original_name=f"{item.label}.bin", kind=kind, created_by=self.user)
        if run is not None:
            ExtractionRun.objects.create(version=version, generation=1, profile="synthetic", status=run,
                                         page_count=1, ocr_pages=ocr_pages or [], finished_at=timezone.now())
        return version


@pytest.fixture
def world(db, settings, tmp_path):
    settings.VAULT_DIR = tmp_path / "vault"
    settings.VAULT_DIR.mkdir(parents=True, exist_ok=True)
    user = get_user_model().objects.create_user(username="producer", password=PASSWORD)
    case = Proceeding.objects.create(code="PRD1", title="Alpha v. Beta", court="Synthetic", court_file_number="S-1",
                                     is_synthetic=True)
    other = Proceeding.objects.create(code="PRD2", title="Gamma v. Delta", court="Synthetic",
                                      court_file_number="S-2", is_synthetic=True)
    return World(user, case, other)


@pytest.fixture
def client(world):
    c = APIClient()
    assert c.login(username="producer", password=PASSWORD)
    return c
