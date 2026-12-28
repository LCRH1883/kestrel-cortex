"""Case aliases, binder mapping, freezing and two-way paper lookup.

Public contract used by other apps (keep names and signatures stable):

    aliases_for(proceeding, evidence_item) -> list[dict]
    placements_for(proceeding, version, page=None) -> list[dict]
    resolve(proceeding, text) -> dict
    freeze(edition, user) -> BinderEdition

Every read is filtered through documents.scope for the given proceeding: an
item or version that proceeding may not see never appears, and a revoked grant
removes its placements on the next call. Exact label and location lookup is
plain parsing plus database queries; no AI is involved.

Numbers are always labelled with what they mean:
    "PDF page"            1-based page index in a pinned document version
    "printed page label"  the page number printed on a binder leaf
    "physical leaf"       the leaf's position in the printed volume
"""

from __future__ import annotations

from django.db import connection, transaction

from .models import Audience, Binder, BinderEdition, BinderLeaf, BinderPlacement

# Moved to modules of their own; still imported from here.
from .record_profiles import RECORD_PROFILE_GUIDANCE, profile_guidance  # noqa: F401
from .placements import (  # noqa: F401
    _CLAIM_USE_PROVIDERS,
    DASHES,
    _Scope,
    ClaimUseProvider,
    FrozenEditionError,
    MappingError,
    _alias_map,
    _claim_uses,
    _clean,
    _leaf_dict,
    _leaf_qs,
    _passage_leaf_ids,
    _sort_key,
    _version_visible,
    alias_dict,
    aliases_for,
    create_alias,
    placements_for,
    register_claim_use_provider,
)
from .paper_lookup import (  # noqa: F401
    EV_LABEL,
    EXHIBIT,
    FILLER,
    FORWARD_TAIL,
    LEAF,
    LEAF_OR_PRINTED,
    PDF_PAGE,
    POSITIONAL,
    PRINTED,
    TOKEN,
    _describe,
    _find_item,
    _key,
    _label_key,
    _none,
    _parse_location,
    _resolve_forward,
    _resolve_reverse,
    _tab_key,
    normalize,
    resolve,
)
from .court_use import _check_court_use, court_messages_problem, court_privilege_problem, sharing_problem  # noqa: F401
from .editions import (  # noqa: F401
    _bump,
    _check_draft,
    _page_count,
    add_leaves,
    add_placement,
    delete_leaf,
    new_edition,
    place_family,
)
from .freezing import (  # noqa: F401
    AUDIT_EDITION_FROZEN,
    AUDIT_HEARING_PACK,
    MANIFEST_FORMAT,
    _canonical,
    build_manifest,
    freeze,
    manifest_sha256,
    verify_for_freeze,
)


# --------------------------------------------------------------------- index


def index_rows(proceeding, edition: BinderEdition) -> list[dict]:
    """Printable private index: one row per leaf, scoped at read time."""
    sc = _Scope(proceeding)
    aliases = _alias_map(proceeding)
    # In a binder shared with the court, flag copies that would stop the edition being frozen.
    check_sharing = edition.binder.audience == Audience.SHAREABLE and not edition.is_frozen
    sharing: dict[int, str | None] = {}
    rows = []
    for leaf in edition.leaves.select_related("version__evidence_item").order_by("volume", "leaf"):
        row = {
            "leaf_id": leaf.id,
            "volume": leaf.volume,
            "tab": leaf.tab,
            "leaf": leaf.leaf,
            "printed_label": leaf.printed_label,
            "kind": leaf.kind,
            "evidence_label": None,
            "alias": None,
            "title": {"cover": "Cover / tab sheet", "insert": "Inserted sheet", "blank": "Blank leaf"}.get(leaf.kind, ""),
            "version": None,
            "source_page": None,
            "note": leaf.note,
            "available": True,
            "sharing_problem": None,
        }
        if leaf.kind == BinderLeaf.Kind.SOURCE:
            if sc.version_visible(leaf.version):
                item = leaf.version.evidence_item
                item_aliases = aliases.get(item.pk, [])
                row.update({
                    "evidence_label": item.label,
                    "alias": item_aliases[0] if item_aliases else None,
                    "title": item.title,
                    "version": leaf.version.number,
                    "source_page": leaf.source_page,
                })
                if check_sharing:
                    if leaf.version_id not in sharing:
                        sharing[leaf.version_id] = sharing_problem(proceeding, leaf.version)
                    row["sharing_problem"] = sharing[leaf.version_id]
            else:
                row.update({"title": "Source not available in this proceeding", "available": False})
        rows.append(row)
    return rows


# ------------------------------------------------------------- synthetic purge


def _set_purge(on: bool) -> None:
    with connection.cursor() as cursor:
        cursor.execute(f"SET LOCAL binders.allow_purge = '{'on' if on else 'off'}'")


@transaction.atomic
def purge_binders(binders) -> int:
    """Delete binders including frozen editions. Only for the synthetic-data reset."""
    binders = Binder.objects.filter(pk__in=[b.pk for b in binders])
    editions = BinderEdition.objects.filter(binder__in=binders)
    _set_purge(True)  # transaction-local opt-in past the frozen-edition trigger
    try:
        BinderPlacement.objects.filter(edition__in=editions).delete()
        BinderLeaf.objects.filter(edition__in=editions).delete()
        editions.delete()
        count = binders.count()
        binders.delete()
    finally:
        _set_purge(False)
    return count


__all__ = [
    "aliases_for", "placements_for", "resolve", "freeze", "register_claim_use_provider",
    "FrozenEditionError", "MappingError", "new_edition", "add_leaves", "add_placement", "delete_leaf",
    "build_manifest", "manifest_sha256", "index_rows", "create_alias", "normalize",
]
