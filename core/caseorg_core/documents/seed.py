"""Synthetic evidence for the demo: the EV-0042 walkthrough item and a restricted source."""

import io

from django.db import connection, models, transaction

from caseorg_core.cases.models import Proceeding
from caseorg_core.extraction.models import ExtractionRun, Rendition

from . import fixtures
from .intake import ImportMeta, import_file
from .models import Acquisition, CaseEvidence, DocumentVersion, EvidenceItem, FamilyLink, UseGrant

M = Acquisition.Method


def seed(user) -> list[str]:
    c1, c2, c3 = (Proceeding.objects.get(code=c) for c in ("C1", "C2", "C3"))
    email = fixtures.ev0042_email_pdf()
    out = []

    ev42 = _import(user, email, "ev0042-c1", c1, "EV-0042 approval email.pdf", label="EV-0042",
                   meta=ImportMeta(title="Email re renovation approval, May 3, 2024", method=M.DOCUMENT_DISCLOSURE,
                                   received_from="Northgate, list of documents", origin_proceeding=c1,
                                   conditions="Produced in C1; implied undertaking applies"))
    # Same bytes, independently obtained in C2 and C3: each case owns its own item, blob, acquisition and grant.
    _import(user, email, "ev0042-c2", c2, "approval email (own copy).pdf", label="EV-0042",
            meta=ImportMeta(title="Email re renovation approval, May 3, 2024", method=M.OWN_RECORDS,
                            received_from="Jordan Lee's own mailbox"))
    _import(user, email, "ev0042-c3", c3, "approval email.pdf", label="EV-0042",
            meta=ImportMeta(title="Email re renovation approval, May 3, 2024", method=M.OWN_RECORDS,
                            received_from="Jordan Lee's own mailbox"))
    out.append("EV-0042: per-case copies in C1, C2 and C3")

    receipt = fixtures.mixed_pdf(
        ["Delivery receipt - Harbour Supply Co. (synthetic)", "Order 5521, balcony membrane materials"],
        ["RECEIVED IN GOOD ORDER", "Delivered 215 widgets on May 8, 2024", "Signed: site supervisor"],
    )
    _import(user, receipt, "ev0043-c1", c1, "delivery receipt scan.pdf", label="EV-0043",
            meta=ImportMeta(title="Delivery receipt (page 2 scanned)", method=M.OWN_RECORDS,
                            received_from="Contractor's site file"))
    out.append("EV-0043: mixed digital/scanned receipt in C1")

    minutes = fixtures.text_pdf([[
        "Harbourview Owners' Association - council minutes (synthetic)",
        "Item 4: The council discussed the balcony membrane complaint.",
        "Resolution: refer the complaint to the building envelope consultant.",
    ]])
    _import(user, minutes, "ev0901-c3", c3, "council minutes.pdf", label="EV-0901",
            meta=ImportMeta(title="Council minutes (restricted to C3)", method=M.DOCUMENT_DISCLOSURE,
                            received_from="Harbourview, list of documents", origin_proceeding=c3,
                            conditions="Produced in C3 only. Not for use in C1 or C2."))
    out.append("EV-0901: restricted to C3")
    return out


def _import(user, data, rid, proceeding, filename, meta, label=None, attach_to=None):
    result = import_file(
        user=user, stream=io.BytesIO(data), filename=filename, proceeding=proceeding,
        request_id=f"seed-{rid}", meta=meta, label=label, attach_to=attach_to, synthetic=True,
    )
    return result.acquisition.evidence_item


@transaction.atomic
def remove_synthetic() -> int:
    """Delete synthetic evidence rows. Vault bytes are left in place (immutable, re-adoptable)."""
    items = EvidenceItem.objects.filter(is_synthetic=True)
    versions = DocumentVersion.objects.filter(evidence_item__in=items)
    FamilyLink.objects.filter(models.Q(parent_version__in=versions) | models.Q(child_item__in=items)).delete()
    runs = ExtractionRun.objects.filter(version__in=versions)
    for run in runs:
        run.blocks.all().delete()
    runs.delete()
    Rendition.objects.filter(source_version__in=versions).delete()
    grant_ids = list(UseGrant.objects.filter(acquisition__evidence_item__in=items).values_list("id", flat=True))
    if grant_ids:
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL caseorg.allow_synthetic_purge = 'on'")
            try:
                cursor.execute("DELETE FROM documents_usegrantchange WHERE grant_id = ANY(%s)", [grant_ids])
            finally:
                cursor.execute("SET LOCAL caseorg.allow_synthetic_purge = 'off'")
        UseGrant.objects.filter(id__in=grant_ids).delete()
    Acquisition.objects.filter(evidence_item__in=items).delete()
    CaseEvidence.objects.filter(evidence_item__in=items).delete()
    # Children before parents: versions reference their parent version.
    for version in versions.order_by("-number"):
        version.delete()
    count = items.count()
    items.delete()
    from . import purge
    from .models import Blob

    for blob in Blob.objects.filter(proceeding__is_synthetic=True):
        if not purge.still_referenced(Blob, blob.pk):
            blob.delete()
    return count
