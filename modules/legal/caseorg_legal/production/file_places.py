"""For ``documents.file_places``: the productions that include a file."""

from __future__ import annotations

from caseorg_core.documents.file_places import by_edition

from .models import ProductionEntry


def places(user, proceeding, version_ids: set[int]) -> dict[int, list[dict]]:
    rows = (ProductionEntry.objects.filter(edition__production__proceeding=proceeding, version_id__in=version_ids)
            .order_by().values_list("version_id", "edition__production_id", "edition__production__title",
                                    "edition__number", "edition_id"))
    return by_edition("Production", f"/c/{proceeding.code}/productions", rows)
