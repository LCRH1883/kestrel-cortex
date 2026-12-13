"""Synthetic anchors: the EV-0042 page 5 passage used in the demo walkthrough."""

from django.db import transaction
from django.db.models import Q

from caseorg_core.documents.models import DocumentVersion, EvidenceItem
from caseorg_core.extraction import jobs
from caseorg_core.extraction.models import ExtractionRun

from . import services
from .models import Anchor

EV0042_PAGE = 5
EV0042_SENTENCE = "The approval request is still pending."


def _ready_version(label: str) -> DocumentVersion | None:
    version = DocumentVersion.objects.filter(evidence_item__label=label, evidence_item__is_synthetic=True).order_by("number").first()
    if version is None:
        return None
    if services.current_run(version) is None:
        # The seed runs before the worker sees the queued job: extract now so the
        # anchor can be resolved from stored text. The queued task then skips it.
        pending = version.extraction_runs.filter(status=ExtractionRun.Status.PENDING).order_by("-generation").first()
        if pending is not None:
            jobs.run_extraction(pending.id)
    return version if services.current_run(version) else None


def ev0042_anchor() -> Anchor | None:
    """The shared EV-0042 p.5 anchor (other seeders may reuse it)."""
    return (
        Anchor.objects.filter(
            version__evidence_item__label="EV-0042", version__evidence_item__is_synthetic=True,
            kind=Anchor.Kind.TEXT, page_start=EV0042_PAGE, quote=EV0042_SENTENCE,
        )
        .order_by("id")
        .first()
    )


def seed(user) -> list[str]:
    if ev0042_anchor():
        return ["EV-0042 p.5 anchor already present"]
    version = _ready_version("EV-0042")
    if version is None:
        return ["EV-0042 text not ready; anchor not seeded (re-run seed_demo after extraction)"]
    block = services.current_run(version).blocks.get(page=EV0042_PAGE)
    start = block.text.find(EV0042_SENTENCE)
    if start < 0:
        return ["EV-0042 p.5 sentence not found in extracted text; anchor not seeded"]
    anchor = services.create_text_anchor(
        version=version,
        segments=[services.Segment(page=EV0042_PAGE, start=start, end=start + len(EV0042_SENTENCE))],
        user=user,
    )
    return [f"EV-0042 p.5 anchor {anchor.id}: {anchor.quote!r}"]


@transaction.atomic
def remove_synthetic() -> int:
    """Delete every anchor on a synthetic item, and source comments and passage tags in synthetic proceedings."""
    from .models import AnchorTag, SourceComment

    n_comments, _ = SourceComment.objects.filter(proceeding__is_synthetic=True).delete()
    synthetic_items = EvidenceItem.objects.filter(is_synthetic=True)
    n_comments += AnchorTag.objects.filter(
        Q(proceeding__is_synthetic=True) | Q(anchor__version__evidence_item__in=synthetic_items)
    ).delete()[0]
    anchors = Anchor.objects.filter(version__evidence_item__in=synthetic_items)
    count = anchors.count()
    anchors.delete()
    return count + n_comments
