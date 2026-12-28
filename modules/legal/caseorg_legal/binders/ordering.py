"""Put the documents of a binder edition in another order, always as a new draft edition.

An edition is read as sections: a document's run of leaves under one tab, with the cover sheet in front of it and any
insert or blank that follows. Sections stay in their own volume and take over its leaf numbers in the new order.
Printed page numbers, evidence labels, versions and pages are carried over unchanged.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

from django.db import transaction

from caseorg_core.documents.models import DocumentVersion
from caseorg_core.sync.identity import uuids_for

from .models import BinderEdition, BinderLeaf
from .services import MappingError, new_edition

KEEP_TABS, TABS_IN_ORDER = "keep", "in_order"
CHANGED = "The binder has changed since this order was suggested. Ask for a new one."


@dataclass
class Section:
    volume: int
    leaves: list[BinderLeaf] = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"{self.volume}-{self.leaves[0].leaf}"

    @property
    def tab(self) -> str:
        return self.leaves[0].tab

    @property
    def version(self):
        return next((leaf.version for leaf in self.leaves if leaf.version_id), None)

    @property
    def has_cover(self) -> bool:
        return any(leaf.kind == BinderLeaf.Kind.COVER for leaf in self.leaves)


def read_leaves(edition: BinderEdition) -> list[BinderLeaf]:
    return list(edition.leaves.select_related("version__evidence_item").order_by("volume", "leaf"))


def sections_of(leaves: list[BinderLeaf]) -> list[Section]:
    out: list[Section] = []
    for leaf in leaves:
        now = out[-1] if out else None
        starts = (
            now is None or now.volume != leaf.volume or now.tab != leaf.tab
            or (leaf.kind == BinderLeaf.Kind.COVER and now.version is not None)
            or (leaf.version_id and now.version is not None and now.version.pk != leaf.version_id)
        )
        if starts:
            out.append(Section(leaf.volume))
        out[-1].leaves.append(leaf)
    return out


def map_key(leaves: list[BinderLeaf]) -> str:
    """The same on every copy of the case, and different after any change to the map."""
    ids = uuids_for(DocumentVersion.objects.filter(pk__in={leaf.version_id for leaf in leaves if leaf.version_id}))
    rows = [[leaf.volume, leaf.leaf, leaf.tab, leaf.printed_label, leaf.kind,
             str(ids.get(leaf.version_id, "")), leaf.source_page] for leaf in leaves]
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


def arrange(sections: list[Section], order: list[str], tabs: str = KEEP_TABS) -> list[tuple[Section, str]]:
    """The sections in the asked order, volume by volume, each with the tab it gets."""
    by_key = {section.key: section for section in sections}
    if tabs not in (KEEP_TABS, TABS_IN_ORDER):
        raise MappingError("Tabs either stay with their documents (keep) or follow the new order (in_order).")
    if not isinstance(order, list) or not all(isinstance(key, str) for key in order):
        raise MappingError("Give the order as a list of section ids.")
    unknown = [key for key in order if key not in by_key]
    missing = [key for key in by_key if key not in order]
    if unknown or missing or len(order) != len(by_key):
        detail = f" Not in this edition: {', '.join(unknown[:10])}." if unknown else ""
        detail += f" Left out: {', '.join(missing[:10])}." if missing else ""
        raise MappingError(f"List every section of the edition exactly once.{detail}")
    out: list[tuple[Section, str]] = []
    for volume in sorted({section.volume for section in sections}):
        before = [s for s in sections if s.volume == volume]
        after = [by_key[key] for key in order if by_key[key].volume == volume]
        names = _tabs_in_order(before, after) if tabs == TABS_IN_ORDER else {}
        out += [(section, names.get(section.tab, section.tab)) for section in after]
    if all(section is was and tab == was.tab for (section, tab), was in zip(out, sections)):
        raise MappingError("The binder is already in that order.")
    return out


def _tabs_in_order(before: list[Section], after: list[Section]) -> dict[str, str]:
    """Hand the volume's tabs out again in their old sequence: whichever comes first now gets the first tab."""
    def runs(sections):
        tabs = [s.tab for s in sections if s.tab]
        return [tab for i, tab in enumerate(tabs) if i == 0 or tab != tabs[i - 1]]

    old, new = runs(before), runs(after)
    if len(set(old)) != len(old) or len(set(new)) != len(new):
        raise MappingError("Keep the documents of each tab together to give the tabs out again in order.")
    return dict(zip(new, old))


@transaction.atomic
def new_edition_in_order(edition: BinderEdition, order: list[str], *, tabs: str, expected_map: str) -> BinderEdition:
    """The next edition of the same binder with its documents in the new order. ``edition`` itself is not changed."""
    edition = BinderEdition.objects.select_for_update(of=("self",)).select_related("binder").get(pk=edition.pk)
    leaves = read_leaves(edition)
    if map_key(leaves) != expected_map:
        raise MappingError(CHANGED)
    numbers: dict[int, list[int]] = {}
    for leaf in leaves:
        numbers.setdefault(leaf.volume, []).append(leaf.leaf)
    free = {volume: iter(taken) for volume, taken in numbers.items()}
    coordinates = {
        leaf.pk: (tab, next(free[section.volume]))
        for section, tab in arrange(sections_of(leaves), order, tabs) for leaf in section.leaves
    }
    return new_edition(edition.binder, copy_from=edition, print_settings=edition.print_settings, coordinates=coordinates)
