"""For ``documents.item_uses``: the binder pages that hold a file, and the exhibit numbers a hearing gave it."""

from __future__ import annotations

from collections import defaultdict
from urllib.parse import quote

from caseorg_core.documents import item_uses

from .models import BinderEdition, BinderLeaf, BinderPlacement, CourtExhibit

MAX_SPOTS = 3


def _spots(spots: set[tuple[int, str]]) -> str:
    """"Volume 2, tab 7": where in the binder, a few places at most."""
    ordered = sorted(spots)
    words = [f"Volume {volume}, tab {tab}" if tab else f"Volume {volume}" for volume, tab in ordered[:MAX_SPOTS]]
    more = len(ordered) - MAX_SPOTS
    return " · ".join([*words, f"{more} more"] if more > 0 else words)


def binders(user, proceeding, versions) -> dict[int, list[dict]]:
    wanted = item_uses.by_item(versions)
    spots: dict[int, dict[int, set]] = defaultdict(lambda: defaultdict(set))  # edition -> item -> {(volume, tab)}
    leaves = BinderLeaf.objects.filter(edition__binder__proceeding=proceeding, version_id__in=list(wanted))
    passages = BinderPlacement.objects.filter(edition__binder__proceeding=proceeding, version_id__in=list(wanted))
    for rows in (leaves.order_by().values_list("edition_id", "version_id", "volume", "tab").distinct(),
                 passages.order_by().values_list("edition_id", "version_id", "leaf__volume", "leaf__tab").distinct()):
        for edition_id, version_id, volume, tab in rows:
            for item_id in wanted[version_id]:
                spots[edition_id][item_id].add((volume, tab))
    out: dict[int, list[dict]] = defaultdict(list)
    for edition in BinderEdition.objects.filter(pk__in=list(spots)).select_related("binder"):
        for item_id, held in spots[edition.id].items():
            out[item_id].append(item_uses.use(
                "binder", item_uses.RECORDS, f"{edition.binder.title}, edition {edition.number}",
                f"/c/{proceeding.code}/binders?edition={edition.id}", record=edition.id, detail=_spots(held),
                locked=edition.is_frozen, heading="Binders",
                old_title=f"{edition.binder.title} · Edition {edition.number}"))
    return out


def court_exhibits(user, proceeding, versions) -> dict[int, list[dict]]:
    """Withdrawn exhibits are left out. One marked on a version that is hidden here is not mentioned."""
    out: dict[int, list[dict]] = defaultdict(list)
    exhibits = (CourtExhibit.objects.filter(proceeding=proceeding, evidence_item_id__in=list(versions))
                .exclude(status=CourtExhibit.Status.WITHDRAWN).order_by("hearing", "designation"))
    for exhibit in exhibits:
        if exhibit.version_id and exhibit.version_id not in versions[exhibit.evidence_item_id]:
            continue
        at = f" · {exhibit.hearing}" if exhibit.hearing else ""
        out[exhibit.evidence_item_id].append(item_uses.use(
            "court_exhibit", item_uses.RECORDS, exhibit.designation,
            f"/c/{proceeding.code}/binders?q={quote(exhibit.designation, safe='')}", record=exhibit.id,
            detail=f"Court exhibit, {exhibit.get_status_display().lower()}{at}"))
    return out
