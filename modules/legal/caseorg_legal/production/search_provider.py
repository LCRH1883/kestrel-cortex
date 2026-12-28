"""Resolve identifiers on currently visible production entries."""

from django.db.models import Q

from caseorg_core.documents import scope

from .models import ProductionEntry


def _entries(proceeding):
    return ProductionEntry.objects.filter(
        edition__production__proceeding=proceeding,
        version_id__in=scope.all_visible_versions(proceeding),
    ).filter(Q(acquisition__isnull=True) | Q(acquisition__in=scope.visible_acquisitions(proceeding)))


def versions_for_production(proceeding, value):
    entries = _entries(proceeding)
    state = value.casefold()
    if state in {"draft", "frozen"}:
        entries = entries.filter(edition__status=state)
    elif state == "sent":
        entries = entries.filter(edition__deliveries__isnull=False)
    else:
        entries = entries.filter(production_number__iexact=value)
    return entries.order_by().values("version_id")


def versions_for_bates(proceeding, value):
    return _entries(proceeding).filter(
        bates_pages__contains=[{"identifier": value}],
    ).order_by().values("version_id")
