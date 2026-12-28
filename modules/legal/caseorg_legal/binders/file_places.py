"""For ``documents.file_places``: the binders that hold a page of a file, or a passage from it."""

from __future__ import annotations

from caseorg_core.documents.file_places import by_edition

from .models import BinderLeaf, BinderPlacement


def places(user, proceeding, version_ids: set[int]) -> dict[int, list[dict]]:
    rows = set()
    for model in (BinderLeaf, BinderPlacement):
        rows |= set(model.objects.filter(edition__binder__proceeding=proceeding, version_id__in=version_ids).order_by()
                    .values_list("version_id", "edition__binder_id", "edition__binder__title", "edition__number",
                                 "edition_id").distinct())
    return by_edition("Binder", f"/c/{proceeding.code}/binders", rows)
