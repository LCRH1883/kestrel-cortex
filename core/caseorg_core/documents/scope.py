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

from django.db.models import Case, Exists, OuterRef, QuerySet, Value, When
from django.http import Http404

from caseorg_core.cases.models import Proceeding

from .models import Acquisition, CaseEvidence, DocumentVersion, EvidenceItem, UseGrant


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


def find_item(proceeding: Proceeding, label: str) -> EvidenceItem | None:
    """The item ``label`` names in this case, before any access check: its own item, else one shared with it.

    For callers that make (and report) their own policy decision. Labels repeat between cases, so an item that only
    another case has is never returned.
    """
    named = EvidenceItem.objects.filter(label=label)
    own = named.filter(proceeding=proceeding).first()
    if own is not None:
        return own
    return named.filter(
        Exists(UseGrant.objects.filter(proceeding=proceeding, acquisition__evidence_item=OuterRef("pk")))
        | Exists(CaseEvidence.objects.filter(proceeding=proceeding, evidence_item=OuterRef("pk")))
    ).order_by("id").first()


def own_first(items: QuerySet[EvidenceItem], proceeding: Proceeding) -> QuerySet[EvidenceItem]:
    """The case's own items before any another case shares with it, which may have the same number."""
    return items.order_by(Case(When(proceeding=proceeding, then=Value(0)), default=Value(1)), "pk")


def named_item(proceeding: Proceeding, label: str, *, review_mode: bool = False) -> EvidenceItem | None:
    """The visible item ``label`` names here, by its current number or an earlier one."""
    items = own_first(visible_items(proceeding, review_mode=review_mode), proceeding)
    # An old label (before the item became a court document, say) still finds it.
    return items.filter(label=label).first() or items.filter(label_aliases__label=label).first()


def require_item(proceeding: Proceeding, item: EvidenceItem, *, review_mode: bool = False) -> EvidenceItem:
    """This exact item, or 404 when it isn't visible here. Never check by label: another case's item may share it."""
    if not visible_items(proceeding, review_mode=review_mode).filter(pk=item.pk).exists():
        raise Http404("No such evidence in this proceeding")
    return item


def require_version(proceeding: Proceeding, version: DocumentVersion) -> DocumentVersion:
    """This exact version, or 404 when it isn't visible here."""
    if not all_visible_versions(proceeding).filter(pk=version.pk).exists():
        raise Http404("No such version")
    return version


def item_or_404(proceeding: Proceeding, label: str, *, review_mode: bool = False) -> EvidenceItem:
    item = named_item(proceeding, label, review_mode=review_mode)
    if item is None:
        # Same response whether the item does not exist or is not permitted here.
        raise Http404("No such evidence in this proceeding")
    return item


def all_visible_versions(proceeding: Proceeding, *, review_mode: bool = False) -> QuerySet[DocumentVersion]:
    """A single permitted acquisition must match both the item and its bytes."""
    copies = visible_acquisitions(proceeding, review_mode=review_mode).filter(
        evidence_item_id=OuterRef("evidence_item_id"), blob_id=OuterRef("blob_id")
    )
    return DocumentVersion.objects.filter(Exists(copies))


def visible_item_and_version_ids(proceeding: Proceeding) -> tuple[set[int], set[int]]:
    """Bulk visibility for serializers that reference both items and specific versions."""
    return (
        set(visible_items(proceeding).values_list("id", flat=True)),
        set(all_visible_versions(proceeding).values_list("id", flat=True)),
    )


def visible_versions(
    proceeding: Proceeding, item: EvidenceItem, *, review_mode: bool = False
) -> QuerySet[DocumentVersion]:
    """Only versions whose bytes arrived through an acquisition permitted here."""
    return all_visible_versions(proceeding, review_mode=review_mode).filter(evidence_item=item)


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


def versions_or_404(proceeding: Proceeding, references: list[tuple[str, int]]) -> list[DocumentVersion]:
    """Resolve an ordered UI selection, preferring current labels just like item_or_404."""
    labels = {label for label, _ in references}
    items = visible_items(proceeding)
    # Own items last, so they win over a shared item with the same number.
    items = own_first(items, proceeding).reverse()
    ids = dict(items.filter(label__in=labels).values_list("label", "pk"))
    missing = labels - ids.keys()
    if missing:
        ids.update(items.filter(label_aliases__label__in=missing).values_list("label_aliases__label", "pk"))
    versions = all_visible_versions(proceeding).filter(
        evidence_item_id__in=ids.values(), number__in={number for _, number in references}
    ).select_related("blob")
    found = {(v.evidence_item_id, v.number): v for v in versions}
    try:
        return [found[ids[label], number] for label, number in references]
    except KeyError:
        raise Http404("No such version") from None


def flags_for(proceeding: Proceeding, item: EvidenceItem) -> list[dict]:
    """Review badges for an item in this proceeding: [{"code": ..., "label": ...}].

    Codes: privilege_asserted, privilege_disputed, privilege_potential,
    restricted, family_hold (and sealed, only seen in review mode). Empty when
    the item is not visible here.
    """
    return _policy().flags_for(proceeding, item)


def flags_for_items(proceeding: Proceeding, items: list[EvidenceItem]) -> dict[int, list[dict]]:
    """Sparse review badges for an already scoped list. Missing entries have no badges."""
    return _policy().flags_for_items(proceeding, items)


def decide(actor, proceeding: Proceeding | None, **kwargs):
    """Shortcut to review.policy.decide for callers that already import scope."""
    return _policy().decide(actor, proceeding, **kwargs)
