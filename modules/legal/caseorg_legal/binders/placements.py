"""Aliases, claim uses and paper placements as one case may see them."""

from __future__ import annotations

import re
from typing import Callable, Iterable

from django.db.models import Exists, OuterRef, Q

from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion

from .models import BinderLeaf, BinderPlacement, CaseAlias


class FrozenEditionError(Exception):
    """The edition is frozen; nothing in it may change."""


class MappingError(ValueError):
    """A requested mapping is invalid (bad range, collision, out of scope)."""


# --------------------------------------------------------------------- scope


class _Scope:
    """Per-request cache over documents.scope for one proceeding."""

    def __init__(self, proceeding):
        self.proceeding = proceeding
        self._item_ids: set[int] | None = None
        self._versions: dict[int, set[int]] = {}

    def item_visible(self, item_id: int) -> bool:
        if self._item_ids is None:
            self._item_ids = set(scope.visible_items(self.proceeding).values_list("pk", flat=True))
        return item_id in self._item_ids

    def version_visible(self, version: DocumentVersion | None) -> bool:
        if version is None:
            return False
        item_id = version.evidence_item_id
        if not self.item_visible(item_id):
            return False
        if item_id not in self._versions:
            self._versions[item_id] = set(
                scope.visible_versions(self.proceeding, version.evidence_item).values_list("pk", flat=True)
            )
        return version.pk in self._versions[item_id]


def _version_visible(proceeding, version: DocumentVersion) -> bool:
    """One version, asked of the database. ``_Scope`` reads the whole case, which only pays off for many versions."""
    return version is not None and scope.all_visible_versions(proceeding).filter(pk=version.pk).exists()


# ------------------------------------------------------------------- aliases


def aliases_for(proceeding, evidence_item) -> list[dict]:
    """This proceeding's own labels for an item, or [] if the item is not visible here."""
    # Search asks this for every result shown, and most items have no label here: check access only when one has.
    found = [alias_dict(a) for a in CaseAlias.objects.filter(proceeding=proceeding, evidence_item=evidence_item)]
    return found if found and scope.visible_items(proceeding).filter(pk=evidence_item.pk).exists() else []


def alias_dict(alias: CaseAlias) -> dict:
    return {
        "id": alias.id,
        "label": alias.label,
        "namespace": alias.namespace,
        "issuer": alias.issuer,
        "notes": alias.notes,
    }


def _alias_map(proceeding, item_ids=None) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    aliases = CaseAlias.objects.filter(proceeding=proceeding)
    if item_ids is not None:
        aliases = aliases.filter(evidence_item_id__in=item_ids)
    for item_id, label in aliases.values_list("evidence_item_id", "label"):
        out.setdefault(item_id, []).append(label)
    return out


def create_alias(proceeding, evidence_item, *, label: str, namespace="", issuer="", notes="") -> CaseAlias:
    if not _Scope(proceeding).item_visible(evidence_item.pk):
        raise MappingError("That evidence item is not available in this proceeding.")
    label = _clean(label)
    if not label:
        raise MappingError("Enter a label.")
    if CaseAlias.objects.filter(proceeding=proceeding, label__iexact=label).exists():
        raise MappingError(f"{label} is already used in {proceeding.code}.")
    return CaseAlias.objects.create(
        proceeding=proceeding, evidence_item=evidence_item, label=label,
        namespace=namespace.strip(), issuer=issuer.strip(), notes=notes,
    )


# ---------------------------------------------------------------- claim uses

# Providers return [{"claim": "A12", "title": "...", ...}] for a version/page in
# a proceeding. The evidence-use owner registers one; until then results are [].
ClaimUseProvider = Callable[[object, DocumentVersion, "int | None"], list]
_CLAIM_USE_PROVIDERS: list[ClaimUseProvider] = []


def register_claim_use_provider(fn: ClaimUseProvider) -> ClaimUseProvider:
    if fn not in _CLAIM_USE_PROVIDERS:
        _CLAIM_USE_PROVIDERS.append(fn)
    return fn


def _claim_uses(proceeding, version: DocumentVersion | None, page: int | None) -> list:
    if version is None:
        return []
    uses: list = []
    for fn in _CLAIM_USE_PROVIDERS:
        try:
            uses.extend(fn(proceeding, version, page) or [])
        except Exception:  # a broken provider must never break paper lookup
            continue
    return uses


# ---------------------------------------------------------------- placements


def _leaf_qs(proceeding):
    return BinderLeaf.objects.filter(edition__binder__proceeding=proceeding).select_related(
        "edition__binder", "version__evidence_item"
    )


def _passage_leaf_ids(leaf_ids: Iterable[int]) -> set[int]:
    return set(BinderPlacement.objects.filter(leaf_id__in=list(leaf_ids)).values_list("leaf_id", flat=True))


def _leaf_dict(leaf: BinderLeaf, *, aliases: dict[int, list[str]], passages: set[int],
               interpretation: str | None = None, proceeding=None, with_uses: bool = False) -> dict:
    edition = leaf.edition
    version = leaf.version
    item = version.evidence_item if version else None
    item_aliases = aliases.get(item.pk, []) if item else []
    out = {
        "leaf_id": leaf.id,
        "edition_id": edition.id,
        "edition": edition.number,
        "binder_id": edition.binder_id,
        "binder": edition.binder.title,
        "frozen": edition.is_frozen,
        "volume": leaf.volume,
        "tab": leaf.tab,
        "leaf": leaf.leaf,
        "printed_label": leaf.printed_label,
        "leaf_kind": leaf.kind,
        "note": leaf.note,
        "label": item.label if item else None,
        "title": item.title if item else None,
        "alias": item_aliases[0] if item_aliases else None,
        "aliases": item_aliases,
        "version": version.number if version else None,
        "source_page": leaf.source_page,
        "passage": leaf.id in passages,
    }
    if interpretation:
        out["interpretation"] = interpretation
    if with_uses:
        out["claim_uses"] = _claim_uses(proceeding, version, leaf.source_page)
    return out


def _sort_key(row: dict):
    return (row["binder"].lower(), row["binder_id"], row["edition"], row["volume"], row["leaf"])


def placements_for(proceeding, version, page=None) -> list[dict]:
    """Every binder leaf in this proceeding that prints `version` (optionally one PDF page).

    Each dict has at least {edition, binder, volume, tab, leaf, printed_label,
    source_page, frozen}. Passage-level placements (BinderPlacement) that cover
    the page are included too, and flagged with "passage": true.
    """
    if version is None:
        return []
    key = (version.pk, page)
    return search_locations(proceeding, {key}).get(key, ([], []))[1]


def search_locations(proceeding, keys: set[tuple[int, int | None]]) -> dict:
    """Case labels and printed leaves, grouped by the exact version and requested source page."""
    visible = scope.all_visible_versions(proceeding)
    items = dict(visible.filter(pk__in={v for v, _ in keys}).values_list("pk", "evidence_item_id"))
    pages: dict[int, set] = {}
    for version_id, page in keys:
        if version_id in items:
            pages.setdefault(version_id, set()).add(page)
    if not pages:
        return {}

    direct, extra = Q(), Q()
    for version_id, wanted in pages.items():
        if None in wanted:  # all leaves for that version
            direct |= Q(version_id=version_id)
            extra |= Q(version_id=version_id)
        else:
            direct |= Q(version_id=version_id, source_page__in=wanted)
            extra |= Q(version_id=version_id, page_start__lte=max(wanted), page_end__gte=min(wanted))

    by_key = {(v, page): {} for v, wanted in pages.items() for page in wanted}
    passages = set()
    printed = BinderPlacement.objects.filter(
        leaf_id=OuterRef("pk"), version__in=visible, edition__binder__proceeding=proceeding
    )
    for leaf in _leaf_qs(proceeding).filter(direct).annotate(has_passage=Exists(printed)):
        if leaf.has_passage:
            passages.add(leaf.pk)
        for page in (None, leaf.source_page):
            if page in pages[leaf.version_id]:
                by_key[leaf.version_id, page][leaf.pk] = leaf
    # A passage can be printed on an insert or on a leaf from another source.
    # Its own grant does not grant access to that other version.
    placements = BinderPlacement.objects.filter(extra, edition__binder__proceeding=proceeding,
                                                leaf__edition__binder__proceeding=proceeding).filter(
        Q(leaf__version__isnull=True) | Q(leaf__version__in=visible)
    ).select_related("leaf__edition__binder", "leaf__version__evidence_item")
    for placement in placements:
        passages.add(placement.leaf_id)
        for page in pages[placement.version_id]:
            if page is None or placement.page_start <= page <= placement.page_end:
                by_key[placement.version_id, page][placement.leaf_id] = placement.leaf

    leaves = {pk: leaf for group in by_key.values() for pk, leaf in group.items()}
    aliases = _alias_map(proceeding, set(items.values()) | {
        leaf.version.evidence_item_id for leaf in leaves.values() if leaf.version_id
    })
    rows = {pk: _leaf_dict(leaf, aliases=aliases, passages=passages) for pk, leaf in leaves.items()}
    return {
        key: ([label for label in aliases.get(items[key[0]], []) if label],
              sorted((rows[pk] for pk in group), key=_sort_key))
        for key, group in by_key.items()
    }


DASHES = re.compile(r"[‐‑‒–—―−﹘﹣－]")


def _clean(text: str) -> str:
    text = DASHES.sub("-", text or "")
    text = text.replace(" ", " ")
    return re.sub(r"\s+", " ", text).strip()
