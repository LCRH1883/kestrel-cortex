"""Journal visibility and evidence checks for both existing and proposed citations."""

from django.db.models import Exists, OuterRef

from .documents.scope import source_anchors
from .journal_models import ResearchCitation
from .models import ResearchEntry
from .work_service import verified_citations


def readable_entries(inv, user):
    if not user.is_authenticated:
        return ResearchEntry.objects.none()
    hidden = ResearchCitation.objects.filter(entry_id=OuterRef("pk")).exclude(
        anchor_id__in=source_anchors(inv, user),
    )
    return ResearchEntry.objects.filter(~Exists(hidden), investigation=inv, investigation__owner=user)


def entry_citations(inv, user, row, proposed=None, *, lock=False):
    """Verify removed citations too, before an edit or deletion can drop their pins."""
    prior = list(row.citations.values_list("anchor_id", flat=True)) if row is not None else []
    ids = prior if proposed is None else proposed
    references = verified_citations(inv, user, sorted(set(prior).union(ids)), lock=lock)
    return [references[pk] for pk in ids]


def replace_citations(row, ids):
    existing = set(row.citations.values_list("anchor_id", flat=True))
    row.citations.exclude(anchor_id__in=ids).delete()
    ResearchCitation.objects.bulk_create([
        ResearchCitation(entry=row, anchor_id=pk) for pk in ids if pk not in existing
    ])
