"""Test helpers: build a permitted source with stored text, without running extraction."""

import hashlib
import uuid

from caseorg_core.documents.models import Acquisition, Blob, CaseEvidence, DocumentVersion, EvidenceItem, UseGrant
from caseorg_core.extraction.models import ExtractionRun, SourceBlock


def words_for(text: str) -> list[list[float]]:
    """Fake geometry: each line 0.05 high, each code point 0.01 wide."""
    words, pos = [], 0
    for li, line in enumerate(text.split("\n")):
        col = 0
        for part in line.split(" "):
            if part:
                s = pos + col
                words.append([s, s + len(part), 0.1 + col * 0.01, 0.1 + li * 0.05,
                              0.1 + (col + len(part)) * 0.01, 0.14 + li * 0.05])
            col += len(part) + 1
        pos += len(line) + 1
    return words


def make_source(user, proceeding, label: str, pages: list[tuple[str, str]], blob_seed: str | None = None):
    """An item visible in `proceeding` with one READY run; pages = [(text, origin)]."""
    digest = hashlib.sha256((blob_seed or label).encode()).hexdigest()
    blob, _ = Blob.objects.get_or_create(
        sha256=digest, defaults={"size": 1, "media_type": "application/pdf", "relative_path": f"t/{digest}"}
    )
    item, _ = EvidenceItem.objects.get_or_create(
        label=label, defaults={"title": f"{label} (test)", "created_by": user, "is_synthetic": True}
    )
    version = item.versions.filter(blob=blob).first() or DocumentVersion.objects.create(
        evidence_item=item, number=item.versions.count() + 1, blob=blob,
        original_name=f"{label}.pdf", kind=DocumentVersion.Kind.PDF, created_by=user,
    )
    acquisition = grant(user, proceeding, item, blob)
    run = ExtractionRun.objects.create(
        version=version, generation=version.extraction_runs.count() + 1, profile="test",
        status=ExtractionRun.Status.READY, page_count=len(pages),
    )
    for i, (text, origin) in enumerate(pages, start=1):
        SourceBlock.objects.create(
            run=run, order=i, page=i, origin=origin, text=text, search_text=text.casefold(),
            words=words_for(text), page_width=612, page_height=792,
        )
    return item, version, acquisition


def grant(user, proceeding, item, blob, status=UseGrant.Status.APPROVED) -> Acquisition:
    acquisition = Acquisition.objects.create(
        evidence_item=item, blob=blob, original_filename=f"{item.label}.pdf",
        request_id=uuid.uuid4().hex, created_by=user,
    )
    UseGrant.objects.create(acquisition=acquisition, proceeding=proceeding, status=status)
    CaseEvidence.objects.get_or_create(proceeding=proceeding, evidence_item=item)
    return acquisition
