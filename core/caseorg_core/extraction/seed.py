"""Synthetic non-PDF sources for the demo reader: a Word file, an HTML bulletin with
hostile remote content, Markdown notes with raw HTML and an external image, and a
photographed notice. All invented. Imported into C1 and extracted right away so
the reader works before the worker picks anything up.

Register as "extraction.seed" in seed_demo SEEDERS (after "documents.seed").
"""

import io

from django.db import transaction

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.intake import ImportMeta, import_file
from caseorg_core.documents.models import Acquisition, EvidenceItem

from . import fixtures, jobs
from .models import ExtractionRun

ITEMS = [
    ("EV-0061", "notice.docx", fixtures.notice_docx, "Notice of renovation request (Word, tracked changes)"),
    ("EV-0062", "owners bulletin.html", fixtures.hostile_html, "Owners' bulletin (HTML with remote content)"),
    ("EV-0063", "site visit notes.md", fixtures.hostile_markdown, "Site visit notes (Markdown)"),
    ("EV-0064", "site notice photo.png", fixtures.site_photo_png, "Photo of site notice (image, OCR)"),
]


def seed(user) -> list[str]:
    c1 = Proceeding.objects.get(code="C1")
    out = []
    for label, name, build, title in ITEMS:
        taken = EvidenceItem.objects.filter(label=label).exclude(is_synthetic=True).exists()
        result = import_file(
            user=user, stream=io.BytesIO(build()), filename=name, proceeding=c1,
            request_id=f"seed-w7-{label.lower()}", label=None if taken else label, synthetic=True,
            meta=ImportMeta(title=title, method=Acquisition.Method.OWN_RECORDS, received_from="Synthetic demo set"),
        )
        version = result.version
        pending = version.extraction_runs.filter(status=ExtractionRun.Status.PENDING).order_by("-generation").first()
        if pending is not None:
            jobs.run_extraction(pending.id)
        run = version.extraction_runs.order_by("-generation").first()
        out.append(f"{result.acquisition.evidence_item.label} {version.kind}: {run.status if run else 'no run'}")
    return out


@transaction.atomic
def remove_synthetic() -> int:
    """Rows are removed by documents.seed.remove_synthetic (all synthetic items); nothing extra here."""
    return 0
