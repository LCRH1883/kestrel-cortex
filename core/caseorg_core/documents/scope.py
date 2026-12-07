"""The single place that decides which evidence a proceeding may see in the app.

Every evidence read path (lists, details, file bytes, text, counts) goes
through these helpers. They embed the canonical access policy
(review.policy) for the ``ui`` destination:

- (a) visibility requires an APPROVED grant on an acquisition of the item, for
  the requested proceeding;
- (d) material waiting in the Evidence Inbox has no grant, so it is invisible in
  every proceeding until the reviewer assigns it;
- (e) an active ``sealed`` restriction hides the item (or one copy) from case
  work; only ``review_mode=True`` - the explicit private review mode - sees it.

Privilege review does not hide material from the signed-in reviewer's own case
work; it is flagged instead. Use ``flags_for`` to badge it, and
``review.policy.decide(..., destination=...)`` before anything leaves the app or
reaches a model (local_ai, hosted_ai, export_private, export_shared).

Everything is evaluated per request: revoking a grant, sealing an item or
changing an assessment takes effect on the next read, without a re-index.

Single-user deployment: any signed-in user may open any proceeding. The
per-proceeding check below is what keeps material from leaking between cases.
"""

from django.db.models import Exists, OuterRef, QuerySet
from django.http import Http404

from caseorg_core.cases.models import Proceeding

from .models import Acquisition, DocumentVersion, EvidenceItem, UseGrant


def _policy():
    # Imported lazily: review depends on documents, not the other way round at import time.
    from caseorg_core.review import policy

    return policy


def approved_grants(proceeding: Proceeding) -> QuerySet[UseGrant]:
    return UseGrant.objects.filter(proceeding=proceeding, status=UseGrant.Status.APPROVED)


def visible_acquisitions(proceeding: Proceeding, *, review_mode: bool = False) -> QuerySet[Acquisition]:
    return _policy().ui_acquisitions(proceeding, review_mode=review_mode)


def visible_items(proceeding: Proceeding, *, review_mode: bool = False) -> QuerySet[EvidenceItem]:
    return EvidenceItem.objects.filter(
        Exists(visible_acquisitions(proceeding, review_mode=review_mode).filter(evidence_item=OuterRef("pk")))
    )


def item_or_404(proceeding: Proceeding, label: str, *, review_mode: bool = False) -> EvidenceItem:
    item = visible_items(proceeding, review_mode=review_mode).filter(label=label).first()
    if item is None:
        # Same response whether the item does not exist or is not permitted here.
        raise Http404("No such evidence in this proceeding")
    return item


def visible_versions(
    proceeding: Proceeding, item: EvidenceItem, *, review_mode: bool = False
) -> QuerySet[DocumentVersion]:
    """Only versions whose bytes arrived through an acquisition permitted here."""
    blobs = visible_acquisitions(proceeding, review_mode=review_mode).filter(evidence_item=item).values("blob_id")
    return item.versions.filter(blob_id__in=blobs)


def version_or_404(
    proceeding: Proceeding, label: str, number: int, *, review_mode: bool = False
) -> DocumentVersion:
    item = item_or_404(proceeding, label, review_mode=review_mode)
    version = (
        visible_versions(proceeding, item, review_mode=review_mode)
        .select_related("blob")
        .filter(number=number)
        .first()
    )
    if version is None:
        raise Http404("No such version")
    return version


def flags_for(proceeding: Proceeding, item: EvidenceItem) -> list[dict]:
    """Review badges for an item in this proceeding: [{"code": ..., "label": ...}].

    Codes: privilege_asserted, privilege_disputed, privilege_potential,
    restricted, family_hold (and sealed, only seen in review mode). Empty when
    the item is not visible here.
    """
    return _policy().flags_for(proceeding, item)


def decide(actor, proceeding: Proceeding | None, **kwargs):
    """Shortcut to review.policy.decide for callers that already import scope."""
    return _policy().decide(actor, proceeding, **kwargs)
