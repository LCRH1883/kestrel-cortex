"""Synthetic review data: one unassigned inbox item and one possible-privilege flag.

Runs after documents.seed (EV-0042/43/901 already exist). Everything is invented.
"""

import io

from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from caseorg_core.documents import fixtures
from caseorg_core.documents.intake import ImportMeta, import_file
from caseorg_core.documents.models import Acquisition, EvidenceItem

from .models import ImportBatch, InboxEntry, ItemTag, PrivilegeAssessment, Restriction, ReviewDecision, Tag

INBOX_RID = "seed-review-inbox-0001"
BATCH_RID = "seed-review-batch-0001"


def seed(user) -> list[str]:
    out = []
    batch, _ = ImportBatch.objects.get_or_create(
        request_id=BATCH_RID,
        defaults={
            "source_type": ImportBatch.SourceType.SEED,
            "initiated_by": user,
            "manifest": [{"name": "contractor invoice 5521.pdf"}],
            "counts": {"files": 1},
            "status": ImportBatch.Status.COMPLETE,
            "is_synthetic": True,
        },
    )
    invoice = fixtures.text_pdf([[
        "Harbour Supply Co. - invoice 5521 (synthetic)",
        "Balcony membrane materials, delivered May 8, 2024",
        "Amount due: $3,150.00",
    ]])
    result = import_file(
        user=user, stream=io.BytesIO(invoice), filename="contractor invoice 5521.pdf", proceeding=None,
        request_id=INBOX_RID, batch=batch, synthetic=True,
        meta=ImportMeta(title="Contractor invoice 5521 (unsorted)", method=Acquisition.Method.THIRD_PARTY,
                        received_from="Harbour Supply Co. by post"),
    )
    out.append(f"{result.acquisition.evidence_item.label}: waiting in the Evidence Inbox, no proceeding")

    ev42 = EvidenceItem.objects.filter(proceeding__code="C1", label="EV-0042").first()
    if ev42 and not PrivilegeAssessment.objects.filter(item=ev42).exists():
        PrivilegeAssessment.objects.create(
            item=ev42, state=PrivilegeAssessment.State.POTENTIAL, grounds=["settlement"],
            private_rationale="Synthetic example: the email mentions a without-prejudice offer. Needs review.",
            reviewer=user, reviewed_at=timezone.now(),
        )
        out.append("EV-0042: possible privilege flagged for review (synthetic)")

    tag, _ = Tag.objects.get_or_create(name="commercial correspondence", defaults={"color": "blue"})
    if ev42:
        ItemTag.objects.get_or_create(item=ev42, tag=tag, proceeding=None, defaults={"added_by": user})
    return out


@transaction.atomic
def remove_synthetic() -> int:
    """Remove review rows that point at synthetic evidence (runs before documents' cleanup)."""
    items = EvidenceItem.objects.filter(is_synthetic=True)
    acqs = Acquisition.objects.filter(evidence_item__in=items)
    n = 0
    # Superseding rows reference earlier ones: delete newest first.
    for model in (PrivilegeAssessment, ReviewDecision):
        for row in model.objects.filter(item__in=items).order_by("-id"):
            model.objects.filter(pk=row.pk).delete()
            n += 1
    restr = Restriction.objects.filter(Q(item__in=items) | Q(acquisition__in=acqs))
    restr_ids = list(restr.values_list("id", flat=True))
    n += len(restr_ids)
    for r in restr:
        r.proceedings.clear()
    if restr_ids:
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL caseorg.allow_synthetic_purge = 'on'")
            try:
                cursor.execute("DELETE FROM review_restrictionchange WHERE restriction_id = ANY(%s)", [restr_ids])
            finally:
                cursor.execute("SET LOCAL caseorg.allow_synthetic_purge = 'off'")
        Restriction.objects.filter(id__in=restr_ids).delete()
    n += ItemTag.objects.filter(item__in=items).delete()[0]
    n += InboxEntry.objects.filter(acquisition__in=acqs).delete()[0]
    n += ImportBatch.objects.filter(is_synthetic=True).delete()[0]
    return n
