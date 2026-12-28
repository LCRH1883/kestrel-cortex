"""Numbered kinds of stored files: evidence (EV-), and the areas apps add, such as court documents (CD-) and
correspondence (COR-). Each kind has its own number series, so the numbers never mix.

Register an area from your AppConfig.ready()::

    from caseorg_core.documents import numbering
    numbering.register_area("court_documents", "Court documents", "CD-")

The prefix of each kind can be changed in Settings → Numbering (``NumberPrefix``). A change applies to new numbers
only: a label, once given, never changes. An item that changes kind gets a new number in its new series and keeps
its old label as an alias (``LabelAlias``), so the old number still finds it.

An app may also register a *series* that is not a kind of stored file, e.g. production numbers (P-) that each case
gives in its own run (``register_series``). Its prefix is set in the same place, but no item ever takes it as an
area, and it takes no labels from the shared sequence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from django.db import IntegrityError, connection, transaction
from django.db.models import Q

EVIDENCE_AREA = ""
PREFIX = re.compile(r"^[A-Z0-9]{1,10}-$")


@dataclass(frozen=True)
class Area:
    slug: str
    name: str
    default_prefix: str


_AREAS: dict[str, Area] = {EVIDENCE_AREA: Area(EVIDENCE_AREA, "Evidence", "EV-")}


def register_area(slug: str, name: str, default_prefix: str) -> None:
    if not PREFIX.match(default_prefix):
        raise ValueError(f"Bad default prefix {default_prefix!r}")
    _AREAS[slug] = Area(slug, name, default_prefix)


_SERIES: dict[str, Area] = {}


def register_series(slug: str, name: str, default_prefix: str) -> None:
    """A per-case number series with a prefix in Settings → Numbering; never an area of stored files."""
    if not PREFIX.match(default_prefix):
        raise ValueError(f"Bad default prefix {default_prefix!r}")
    if slug in _AREAS:
        raise ValueError(f"{slug!r} is already an area")
    _SERIES[slug] = Area(slug, name, default_prefix)


def areas() -> list[Area]:
    return list(_AREAS.values())


def _kinds() -> dict[str, Area]:
    """Every kind with a prefix: the areas of stored files, then the per-case series."""
    return {**_AREAS, **_SERIES}


def is_numbered(area: str) -> bool:
    return area in _AREAS


def series_for(area: str, proceeding=None) -> str:
    """The label series of an area, scoped per case when ``proceeding`` is given."""
    from caseorg_core.sync.labels import EVIDENCE

    if proceeding is not None:
        return f"case:{proceeding.storage_key}:{area or 'evidence'}"
    return EVIDENCE if area == EVIDENCE_AREA else f"area:{area}"


def prefix_for(area: str) -> str:
    from .models import NumberPrefix

    row = NumberPrefix.objects.filter(area=area).values_list("prefix", flat=True).first()
    return row or _kinds()[area].default_prefix


def prefixes(proceeding=None) -> list[dict]:
    """Settings → Numbering: each kind, its prefix and the next label it would give."""
    from caseorg_core.sync.labels import peek_number

    out = []
    for a in areas():
        prefix = prefix_for(a.slug)
        if proceeding is not None:
            next_lbl = f"{prefix}{peek_number(series_for(a.slug, proceeding)):04d}"
        else:
            next_lbl = f"{prefix}0001"
        out.append({
            "area": a.slug,
            "name": a.name,
            "prefix": prefix,
            "default_prefix": a.default_prefix,
            "next_label": next_lbl,
            "per_case": True,
        })
    for a in _SERIES.values():
        prefix = prefix_for(a.slug)
        # Each case numbers this series on its own, so a new case starts at 1.
        out.append({"area": a.slug, "name": a.name, "prefix": prefix, "default_prefix": a.default_prefix,
                    "next_label": f"{prefix}0001", "per_case": True})
    return out


class PrefixError(ValueError):
    pass


@transaction.atomic
def set_prefixes(changes: dict[str, str]) -> list[dict]:
    """Change prefixes ({area: prefix}). Each must be letters/digits ending in "-", and no two kinds may share one."""
    from .models import NumberPrefix

    kinds = _kinds()
    wanted = {slug: prefix_for(slug) for slug in kinds}
    for area, prefix in changes.items():
        if area not in kinds:
            raise PrefixError(f"Unknown kind {area!r}.")
        prefix = (prefix or "").strip().upper()
        if prefix and not prefix.endswith("-"):
            prefix += "-"
        if not PREFIX.match(prefix):
            raise PrefixError(f"“{prefix or '(empty)'}” is not a prefix: use 1–10 letters or digits, then “-”.")
        wanted[area] = prefix
    seen: dict[str, str] = {}
    for area, prefix in wanted.items():
        if prefix in seen:
            raise PrefixError(f"{kinds[seen[prefix]].name} and {kinds[area].name} can't both use {prefix}.")
        seen[prefix] = area
    for area in changes:
        NumberPrefix.objects.update_or_create(area=area, defaults={"prefix": wanted[area]})
    return prefixes()


def held(proceeding=None):
    """Items whose labels are in use in a case: its own, and any still shared with it from another case
    (``None``: the Inbox)."""
    from .models import CaseEvidence, EvidenceItem, UseGrant

    if proceeding is None:
        return EvidenceItem.objects.filter(proceeding__isnull=True)
    return EvidenceItem.objects.filter(
        Q(proceeding=proceeding)
        | Q(pk__in=CaseEvidence.objects.filter(proceeding=proceeding).values("evidence_item_id"))
        | Q(pk__in=UseGrant.objects.filter(proceeding=proceeding).values("acquisition__evidence_item_id"))
    )


def is_free(label: str, proceeding=None, *, ignore=None) -> bool:
    """Whether no other item in the case (or Inbox) has or had this label. ``ignore`` is an item that may have it."""
    from .models import LabelAlias

    items = held(proceeding)
    aliases = LabelAlias.objects.filter(Q(proceeding=proceeding) | Q(evidence_item__in=items)) if proceeding else (
        LabelAlias.objects.filter(proceeding__isnull=True))
    if ignore is not None:
        items, aliases = items.exclude(pk=ignore.pk), aliases.exclude(evidence_item=ignore)
    return not (items.filter(label=label).exists() or aliases.filter(label=label).exists())


def next_label(area: str = EVIDENCE_AREA, *, proceeding=None) -> str:
    """The next free label of an area's series, scoped to ``proceeding`` (or Inbox staging when None).

    A paired desktop numbers from blocks the server reserved for it; without one it uses a provisional label
    (CD-<tag>-0001) so saving a file never waits for sync. Labels taken some other way are skipped.
    """
    from caseorg_core.sync.labels import EVIDENCE, NoLabelBlock, next_number, next_provisional_label

    series, prefix = series_for(area, proceeding), prefix_for(area)

    def free(label: str) -> bool:
        return is_free(label, proceeding)

    while True:
        try:
            n = next_number(series)
        except NoLabelBlock:
            while True:
                label = next_provisional_label(prefix, series, width=4, tag_len=6)
                if free(label):
                    return label
        if proceeding is None and series == EVIDENCE and connection.vendor == "postgresql":
            with connection.cursor() as cur:
                cur.execute("SELECT setval('evidence_label_seq', %s)", [n])
        label = f"{prefix}{n:04d}"
        if free(label):
            return label


@transaction.atomic
def renumber(item, area: str) -> str:
    """Give ``item`` a number in ``area``'s series (it changes kind); its old label stays as an alias."""
    from .models import EvidenceItem, LabelAlias

    item = EvidenceItem.objects.select_for_update(of=("self",)).select_related("proceeding").get(pk=item.pk)
    if item.area == area:
        return item.label
    old = item.label
    item.label = next_label(area, proceeding=item.proceeding)
    item.area = area
    item.save(update_fields=["label", "area"])
    try:
        with transaction.atomic():
            LabelAlias.objects.create(proceeding=item.proceeding, label=old, evidence_item=item)
    except IntegrityError:
        pass
    return item.label


def resolve(label: str, *, proceeding=None):
    """The item a label names (scoped to ``proceeding`` when given), following an old label alias."""
    from .models import EvidenceItem, LabelAlias

    items = EvidenceItem.objects.filter(proceeding=proceeding) if proceeding is not None else EvidenceItem.objects.all()
    aliases = LabelAlias.objects.filter(proceeding=proceeding) if proceeding is not None else LabelAlias.objects.all()
    item = items.filter(label=label).first()
    if item is None:
        alias = aliases.filter(label=label).select_related("evidence_item").first()
        item = alias.evidence_item if alias else None
    return item
