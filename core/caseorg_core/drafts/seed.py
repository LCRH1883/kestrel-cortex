"""Synthetic demo note: C1 note quoting EV-0042, PDF page 5."""

from django.db import transaction

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import EvidenceItem
from caseorg_core.extraction import jobs
from caseorg_core.extraction.models import ExtractionRun

from . import services
from .models import DerivedUseApproval, DocumentSourceLink, RevisionRendition, WorkingDocument, WorkingRevision

SENTENCE = "The approval request is still pending."
TITLE = "Approval still pending (EV-0042)"


def _page5_block(user, proceeding=None):
    qs = EvidenceItem.objects.filter(label="EV-0042")
    if proceeding is not None:
        qs = qs.filter(proceeding=proceeding)
    item = qs.order_by("id").first()
    if item is None:
        return None
    version = item.versions.order_by("number").first()
    run = services.newest_ready_run(version)
    if run is None:
        # Fresh seed: extraction was only queued. Run this small text-only PDF now so the
        # demo note can quote it; the queued worker task later finds it done and skips.
        pending = version.extraction_runs.filter(status=ExtractionRun.Status.PENDING).order_by("-generation").first()
        if pending is not None:
            jobs.run_extraction(pending.id)
        run = services.newest_ready_run(version)
    if run is None:
        return None
    return run.blocks.filter(page=5).first()


def seed(user) -> list[str]:
    c1 = Proceeding.objects.filter(code="C1").first()
    if c1 is None:
        return []
    if WorkingDocument.objects.filter(proceeding=c1, title=TITLE).exists():
        return ["Drafts: C1 demo note already present"]
    block = _page5_block(user, c1)
    if block is None or SENTENCE not in block.text:
        return ["Drafts: EV-0042 page 5 text not available; demo note skipped"]
    anchor = services.ensure_block_anchor(block=block, quote=SENTENCE, user=user)
    visible = services.VisibilityCache(c1)
    sections = services.sections_for_anchors(c1, [anchor.id], visible)
    built = services.build_markdown(sections)
    content = built.content + (
        "\nThis supports allegation A2: as of May 3, 2024 the request had not been decided.\n"
    )
    services.create_document(
        proceeding=c1, user=user, title=TITLE, content=content,
        origin=WorkingDocument.Origin.FROM_SOURCE, links=built.links, idempotency_key="seed-initial",
    )
    return [f"Drafts: C1 note '{TITLE}' quoting EV-0042 PDF p. 5 (anchor {anchor.id})"]


@transaction.atomic
def remove_synthetic() -> int:
    docs = WorkingDocument.objects.filter(proceeding__is_synthetic=True)
    # Anchors are left for citations.seed.remove_synthetic, which runs after this layer.
    DocumentSourceLink.objects.filter(revision__document__in=docs).delete()
    DerivedUseApproval.objects.filter(document__in=docs).delete()  # queryset delete: rows go with their draft
    RevisionRendition.objects.filter(revision__document__in=docs).delete()
    count = docs.count()
    docs.update(head=None, derived_from=None)
    # Newest first: parent and conflict_of always point to lower numbers.
    for rev in WorkingRevision.objects.filter(document__in=docs).order_by("-number", "-id"):
        rev.delete()
    docs.delete()
    return count
