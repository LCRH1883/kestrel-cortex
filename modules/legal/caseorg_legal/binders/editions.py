"""Mapping edits on a draft edition: new editions, leaves, families and extra placements."""

from __future__ import annotations

import re

from django.db import transaction
from django.db.models import Max

from caseorg_core.documents.models import DocumentVersion, FamilyLink

from .models import Audience, Binder, BinderEdition, BinderLeaf, BinderPlacement
from .placements import _Scope, FrozenEditionError, MappingError, _version_visible
from .court_use import _check_court_use, court_privilege_problem


# ------------------------------------------------------------- mapping edits


def _check_draft(edition: BinderEdition) -> None:
    if edition.is_frozen:
        raise FrozenEditionError(f"Edition {edition.number} is frozen. Create a new edition to change the mapping.")


def _bump(label: str, step: int) -> str:
    """'1' + 2 → '3'; 'A-7' + 2 → 'A-9'; a label without trailing digits repeats unchanged."""
    m = re.match(r"^(.*?)(\d+)$", label)
    if not m:
        return label
    digits = m.group(2)
    return f"{m.group(1)}{int(digits) + step:0{len(digits)}d}"


def _page_count(version: DocumentVersion) -> int | None:
    run = version.extraction_runs.exclude(page_count__isnull=True).order_by("-generation").first()
    return run.page_count if run else None


def new_edition(binder: Binder, *, copy_from: BinderEdition | None = None, print_settings=None,
                coordinates: dict[int, tuple[str, int]] | None = None) -> BinderEdition:
    """Next edition of a binder; optionally start from an earlier edition's map.

    ``coordinates`` gives copied leaves another tab and leaf number: {old leaf id: (tab, leaf)}."""
    with transaction.atomic():
        Binder.objects.select_for_update().filter(pk=binder.pk).first()
        number = (binder.editions.aggregate(n=Max("number"))["n"] or 0) + 1
        edition = BinderEdition.objects.create(binder=binder, number=number, print_settings=print_settings or {})
        if copy_from is not None:
            if copy_from.binder_id != binder.pk:
                raise MappingError("Copy only from an edition of the same binder.")
            mapping = {}
            for leaf in copy_from.leaves.all():
                old_id = leaf.pk
                leaf.pk = None
                leaf.edition = edition
                if coordinates is not None:
                    leaf.tab, leaf.leaf = coordinates[old_id]
                leaf.save()
                mapping[old_id] = leaf
            for placement in copy_from.placements.all():
                placement.pk = None
                placement.edition = edition
                placement.leaf = mapping[placement.leaf_id]
                placement.save()
        return edition


@transaction.atomic
def add_leaves(
    edition: BinderEdition,
    *,
    volume: int,
    tab: str,
    leaf_start: int,
    leaf_end: int | None = None,
    kind: str = BinderLeaf.Kind.SOURCE,
    version: DocumentVersion | None = None,
    page_start: int | None = None,
    printed_label: str = "",
    note: str = "",
    proceeding=None,
) -> list[BinderLeaf]:
    """Map one leaf or a run of consecutive leaves.

    For source leaves, leaves leaf_start..leaf_end show PDF pages
    page_start..page_start+n-1 of `version`. `printed_label` is the label on the
    first leaf; trailing digits count up across the range ("1" → 1, 2, 3...).
    """
    edition = BinderEdition.objects.select_for_update().select_related("binder__proceeding").get(pk=edition.pk)
    _check_draft(edition)
    proceeding = proceeding or edition.binder.proceeding
    leaf_end = leaf_end if leaf_end is not None else leaf_start
    if volume < 1 or leaf_start < 1 or leaf_end < leaf_start:
        raise MappingError("Volume and leaves start at 1, and the last leaf can't come before the first.")
    count = leaf_end - leaf_start + 1
    if count > 2000:
        raise MappingError("Map at most 2000 leaves at a time.")
    if kind not in BinderLeaf.Kind.values:
        raise MappingError("Unknown leaf type.")
    if kind == BinderLeaf.Kind.SOURCE:
        if version is None or page_start is None:
            raise MappingError("A source leaf needs an evidence version and a PDF page.")
        if not _version_visible(proceeding, version):
            raise MappingError("That version is not available in this proceeding.")
        if page_start < 1:
            raise MappingError("PDF pages start at 1.")
        _check_court_use(edition, proceeding, version)
        pages = _page_count(version)
        if pages is not None and page_start + count - 1 > pages:
            raise MappingError(
                f"{version.evidence_item.label} v{version.number} has {pages} PDF page(s); "
                f"leaves {leaf_start}–{leaf_end} would need pages {page_start}–{page_start + count - 1}."
            )
    else:
        version, page_start = None, None

    taken = list(
        edition.leaves.filter(volume=volume, leaf__gte=leaf_start, leaf__lte=leaf_end).values_list("leaf", flat=True)
    )
    if taken:
        shown = ", ".join(str(n) for n in sorted(taken)[:10])
        raise MappingError(f"Volume {volume} already has leaf {shown}. Remove it first or choose other leaves.")

    printed_label = (printed_label or "").strip()
    leaves = [
        BinderLeaf(
            edition=edition, volume=volume, tab=(tab or "").strip(), leaf=leaf_start + i,
            printed_label=_bump(printed_label, i) if printed_label else "",
            kind=kind, version=version,
            source_page=(page_start + i) if version else None, note=note.strip(),
        )
        for i in range(count)
    ]
    return BinderLeaf.objects.bulk_create(leaves)


@transaction.atomic
def place_family(
    edition: BinderEdition,
    *,
    proceeding,
    parent_version: DocumentVersion,
    volume: int,
    tab: str,
    leaf_start: int,
    include_attachments: bool = True,
    skip_privileged: bool = False,
    printed_label: str = "",
    note: str = "",
) -> dict:
    """Place an email (its fixed PDF reading copy) and optionally its visible attachments
    consecutively starting at `leaf_start`.

    Per-item privilege is enforced on shareable binders: the email and each
    attachment are checked independently. If an attachment is privileged on a
    shareable binder, raises MappingError unless `skip_privileged=True`.
    Attachments without a fixed/PDF page count are skipped and reported.
    """
    edition = BinderEdition.objects.select_for_update().select_related("binder__proceeding").get(pk=edition.pk)
    _check_draft(edition)
    proceeding = proceeding or edition.binder.proceeding
    if not _version_visible(proceeding, parent_version):
        raise MappingError("That version is not available in this proceeding.")
    _check_court_use(edition, proceeding, parent_version)
    parent_pages = _page_count(parent_version)
    if not parent_pages:
        raise MappingError(
            f"{parent_version.evidence_item.label} v{parent_version.number} has no fixed PDF pages to place in a binder."
        )

    queue: list[tuple[DocumentVersion, int, str]] = [(parent_version, parent_pages, "email")]
    skipped: list[dict] = []

    if include_attachments:
        sc = _Scope(proceeding)
        links = (
            FamilyLink.objects.filter(
                parent_version=parent_version,
                role__in=[FamilyLink.Role.ATTACHMENT, FamilyLink.Role.EMBEDDED_MESSAGE],
            )
            .select_related("child_version__evidence_item")
            .order_by("locator", "occurrence", "id")
        )
        seen_versions: set[int] = {parent_version.pk}
        for link in links:
            child_v = link.child_version
            if child_v is None or child_v.pk in seen_versions or not sc.version_visible(child_v):
                continue
            seen_versions.add(child_v.pk)
            if edition.binder.audience == Audience.SHAREABLE:
                problem = court_privilege_problem(proceeding, child_v)
                if problem:
                    if skip_privileged:
                        skipped.append({
                            "label": child_v.evidence_item.label,
                            "version": child_v.number,
                            "reason": "privileged",
                            "detail": problem,
                        })
                        continue
                    raise MappingError(problem)
            pages = _page_count(child_v)
            if not pages:
                skipped.append({
                    "label": child_v.evidence_item.label,
                    "version": child_v.number,
                    "reason": "no_pages",
                    "detail": f"{child_v.evidence_item.label} has no PDF page count yet.",
                })
                continue
            queue.append((child_v, pages, link.role))

    cursor = leaf_start
    label_offset = 0
    placed: list[dict] = []
    for ver, pages, role in queue:
        first_printed = _bump(printed_label.strip(), label_offset) if printed_label.strip() else ""
        created = add_leaves(
            edition,
            volume=volume,
            tab=tab,
            leaf_start=cursor,
            leaf_end=cursor + pages - 1,
            kind=BinderLeaf.Kind.SOURCE,
            version=ver,
            page_start=1,
            printed_label=first_printed,
            note=note,
            proceeding=proceeding,
        )
        placed.append({
            "label": ver.evidence_item.label,
            "version": ver.number,
            "role": role,
            "leaf_start": cursor,
            "leaf_end": cursor + pages - 1,
            "pages": pages,
            "leaf_count": len(created),
        })
        cursor += pages
        label_offset += pages

    return {"placed": placed, "skipped": skipped, "next_leaf": cursor}


@transaction.atomic
def add_placement(edition: BinderEdition, leaf: BinderLeaf, *, version: DocumentVersion, page_start: int,
                  page_end: int | None = None, anchor=None, proceeding=None) -> BinderPlacement:
    edition = BinderEdition.objects.select_for_update().select_related("binder__proceeding").get(pk=edition.pk)
    _check_draft(edition)
    proceeding = proceeding or edition.binder.proceeding
    if leaf.edition_id != edition.pk:
        raise MappingError("That leaf belongs to another edition.")
    if not _version_visible(proceeding, version):
        raise MappingError("That version is not available in this proceeding.")
    if anchor is not None and anchor.version_id != version.pk:
        raise MappingError("The passage belongs to a different version.")
    _check_court_use(edition, proceeding, version, anchor)
    page_end = page_end or page_start
    return BinderPlacement.objects.create(
        edition=edition, leaf=leaf, anchor=anchor, version=version, page_start=page_start, page_end=page_end
    )


@transaction.atomic
def delete_leaf(edition: BinderEdition, leaf: BinderLeaf) -> None:
    edition = BinderEdition.objects.select_for_update().get(pk=edition.pk)
    _check_draft(edition)
    if leaf.edition_id != edition.pk:
        raise MappingError("That leaf belongs to another edition.")
    leaf.placements.all().delete()
    leaf.delete()
