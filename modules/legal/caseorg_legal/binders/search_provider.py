"""Resolve recorded case binder placements for search."""

import re

from django.db.models import Q

from caseorg_core.documents import scope

from .models import Binder, BinderLeaf, BinderPlacement


def _selector(value: str) -> Q:
    """Conditions on an edition: a binder's title or number, optionally ``/edition``."""
    if match := re.fullmatch(r"([1-9][0-9]{0,17})(?:/([1-9][0-9]{0,8}))?", value):
        selector = Q(edition__binder_id=int(match[1]))
        return selector & Q(edition__number=int(match[2])) if match[2] else selector
    selector = Q(edition__binder__title__iexact=value)
    if match := re.fullmatch(r"(.+)/([1-9][0-9]{0,8})", value):
        selector |= Q(edition__binder__title__iexact=match[1], edition__number=int(match[2]))
    return selector


def versions_for_binder(proceeding, value):
    """Visible document versions a binder prints or cites, as a subquery."""
    visible = scope.all_visible_versions(proceeding)
    inside = _selector(value) & Q(edition__binder__proceeding=proceeding)
    printed = BinderLeaf.objects.filter(inside, version__isnull=False).order_by().values("version_id")
    cited = BinderPlacement.objects.filter(inside).order_by().values("version_id")
    return visible.filter(Q(pk__in=printed) | Q(pk__in=cited)).values("pk")


def pick(v, value: str, page: str):
    """``binder:`` with an optional ``page:``: the documents in that binder, or what is on that page of it.

    A page number is read as the resolver reads it (the physical leaf or the printed page label), and the edition,
    volume and leaf of every match are shown, so an old edition is never mistaken for the current one.
    """
    from caseorg_core.correspondence.services import search_scopes, visibility
    from caseorg_core.search.record_filters import FilterProblem, Picked, page_passages

    from . import services

    title = _selector(value)
    known = Binder.objects.filter(proceeding=v.p, editions__isnull=False)
    if not BinderLeaf.objects.filter(title, edition__binder__in=known).exists() and not known.filter(
            title__iexact=value).exists():
        return None

    def with_mail(versions: set[int]) -> set[str]:
        items = {v.sc.versions[x].evidence_item_id for x in versions if x in v.sc.versions}
        mail = search_scopes.with_versions(v.p, visibility.mailbox(v.p), versions) if versions else ()
        return {f"item:{i}" for i in items if i in v.sc.items} | {f"correspondence:{m.pk}" for m in mail}

    if not page:
        versions = set(versions_for_binder(v.p, value).values_list("pk", flat=True))
        return Picked(keys=with_mail(versions), passages=Q(run__version_id__in=versions))

    leaves = [
        leaf for leaf in services._leaf_qs(v.p).filter(title).filter(
            ~Q(printed_label="") | (Q(leaf=int(page)) if re.fullmatch(r"[0-9]{1,9}", page) else Q(pk__in=[])))
        if (str(leaf.leaf) == page.lstrip("0") or services._label_key(leaf.printed_label or "") == services._label_key(page))
        and (leaf.kind != BinderLeaf.Kind.SOURCE or leaf.version_id in v.sc.versions)
    ]
    if not leaves:
        raise FilterProblem(f"No page {page} in binder {value}.")
    pages: dict[int, set[int]] = {}
    notes: dict[str, str] = {}
    for leaf in leaves:
        if leaf.version_id is None:
            continue
        pages.setdefault(leaf.version_id, set()).add(leaf.source_page)
        key = f"item:{leaf.version.evidence_item_id}"
        place = f"{leaf.edition.binder.title}, edition {leaf.edition.number}, volume {leaf.volume}, leaf {leaf.leaf}"
        notes[key] = "; ".join(filter(None, (notes.get(key), place)))
    keys = {f"leaf:{leaf.id}" for leaf in leaves} | with_mail(set(pages))
    return Picked(keys=keys, passages=page_passages(v.sc, pages), notes=notes)


def leaf_rows(proceeding, ids: list[int]) -> list[dict]:
    from caseorg_core.search.service import binder_result

    from . import services

    sc = services._Scope(proceeding)
    leaves = [leaf for leaf in services._leaf_qs(proceeding).filter(id__in=ids)
              if leaf.kind != BinderLeaf.Kind.SOURCE or sc.version_visible(leaf.version)]
    aliases = services._alias_map(proceeding)
    passages = services._passage_leaf_ids(leaf.id for leaf in leaves)
    rows = [services._leaf_dict(leaf, aliases=aliases, passages=passages, proceeding=proceeding, with_uses=True)
            for leaf in leaves]
    rows.sort(key=services._sort_key)
    return [
        binder_result(proceeding.code, row, match=("filter",), excerpt=(
            f"{row['binder']}, edition {row['edition']} ({'frozen' if row['frozen'] else 'draft'}), "
            f"volume {row['volume']}, leaf {row['leaf']}"
            + (f", printed page {row['printed_label']}" if row["printed_label"] else "")))
        for row in rows
    ]
