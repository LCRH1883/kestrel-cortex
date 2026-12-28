"""Case-scoped importance annotations and their source permissions."""

from collections.abc import Callable

from django.db.models import F, Q, QuerySet

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.models import Anchor

from . import scope
from .models import EvidenceFlag


def visible_anchors(proceeding: Proceeding) -> QuerySet[Anchor]:
    return Anchor.objects.filter(
        Q(run__isnull=True) | Q(run__version_id=F("version_id")),
        Q(rendition__isnull=True) | Q(rendition__source_version_id=F("version_id")),
        version__in=scope.all_visible_versions(proceeding),
    )


def visible_flags(proceeding: Proceeding) -> QuerySet[EvidenceFlag]:
    """Permitted flag rows, including cleared rows that sync to paired devices."""
    return EvidenceFlag.objects.filter(
        Q(anchor__isnull=True)
        | Q(anchor__in=visible_anchors(proceeding), anchor__version__evidence_item_id=F("evidence_item_id")),
        proceeding=proceeding,
        evidence_item__in=scope.visible_items(proceeding),
    )


# Products can narrow the list using their own models for linked records.
_link_filter: Callable[..., QuerySet[EvidenceFlag]] | None = None


def register_link_filter(provider: Callable[..., QuerySet[EvidenceFlag]]) -> None:
    global _link_filter
    _link_filter = provider


def filter_links(
    flags: QuerySet[EvidenceFlag], proceeding: Proceeding, *, linked=None, direction=None, target=None,
) -> QuerySet[EvidenceFlag]:
    if linked is None and direction is None and target is None:
        return flags
    if _link_filter is None:
        return flags if linked == "no" and direction is None and target is None else flags.none()
    return _link_filter(flags, proceeding, linked=linked, direction=direction, target=target)
