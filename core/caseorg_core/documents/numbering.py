"""Numbered kinds of stored files: evidence (EV-), and the areas apps add, such as court documents (CD-) and
correspondence (COR-). Each kind has its own number series, so the numbers never mix.

Register an area from your AppConfig.ready()::

    from caseorg_core.documents import numbering
    numbering.register_area("court_documents", "Court documents", "CD-")

The prefix of each kind can be changed in Settings → Numbering (``NumberPrefix``). A change applies to new numbers
only: a label, once given, never changes. An item that changes kind gets a new number in its new series and keeps
its old label as an alias (``LabelAlias``), so the old number still finds it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from django.db import IntegrityError, connection, transaction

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


def areas() -> list[Area]:
    return list(_AREAS.values())


def is_numbered(area: str) -> bool:
    return area in _AREAS


def series_for(area: str) -> str:
    """The label series of an area ("evidence" keeps its historical name)."""
    from caseorg_core.sync.labels import EVIDENCE

    return EVIDENCE if area == EVIDENCE_AREA else f"area:{area}"


def prefix_for(area: str) -> str:
    from .models import NumberPrefix

    row = NumberPrefix.objects.filter(area=area).values_list("prefix", flat=True).first()
    return row or _AREAS[area].default_prefix


def prefixes() -> list[dict]:
    """Settings → Numbering: each kind, its prefix and the next label it would give."""
    from caseorg_core.sync.labels import peek_number

    out = []
    for a in areas():
        prefix = prefix_for(a.slug)
        out.append({
            "area": a.slug,
            "name": a.name,
            "prefix": prefix,
            "default_prefix": a.default_prefix,
            "next_label": f"{prefix}{peek_number(series_for(a.slug)):04d}",
        })
    return out


class PrefixError(ValueError):
    pass


@transaction.atomic
def set_prefixes(changes: dict[str, str]) -> list[dict]:
    """Change prefixes ({area: prefix}). Each must be letters/digits ending in "-", and no two kinds may share one."""
    from .models import NumberPrefix

    wanted = {a.slug: prefix_for(a.slug) for a in areas()}
    for area, prefix in changes.items():
        if area not in _AREAS:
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
            raise PrefixError(f"{_AREAS[seen[prefix]].name} and {_AREAS[area].name} can't both use {prefix}.")
        seen[prefix] = area
    for area in changes:
        NumberPrefix.objects.update_or_create(area=area, defaults={"prefix": wanted[area]})
    return prefixes()


def next_label(area: str = EVIDENCE_AREA) -> str:
    """The next free label of an area's series, e.g. CD-0007.

    A paired desktop numbers from blocks the server reserved for it; without one it uses a provisional label
    (CD-<tag>-0001) so saving a file never waits for sync. Labels taken some other way are skipped.
    """
    from caseorg_core.sync.labels import EVIDENCE, NoLabelBlock, next_number, next_provisional_label

    from .models import EvidenceItem, LabelAlias

    series, prefix = series_for(area), prefix_for(area)

    def free(label: str) -> bool:
        return not (EvidenceItem.objects.filter(label=label).exists() or LabelAlias.objects.filter(label=label).exists())

    while True:
        try:
            n = next_number(series)
        except NoLabelBlock:
            while True:
                label = next_provisional_label(prefix, series, width=4, tag_len=6)
                if free(label):
                    return label
        if series == EVIDENCE and connection.vendor == "postgresql":
            with connection.cursor() as cur:
                cur.execute("SELECT setval('evidence_label_seq', %s)", [n])
        label = f"{prefix}{n:04d}"
        if free(label):
            return label


@transaction.atomic
def renumber(item, area: str) -> str:
    """Give ``item`` a number in ``area``'s series (it changes kind); its old label stays as an alias."""
    from .models import EvidenceItem, LabelAlias

    item = EvidenceItem.objects.select_for_update().get(pk=item.pk)
    if item.area == area:
        return item.label
    old = item.label
    item.label = next_label(area)
    item.area = area
    item.save(update_fields=["label", "area"])
    try:
        with transaction.atomic():
            LabelAlias.objects.create(label=old, evidence_item=item)
    except IntegrityError:
        pass
    return item.label


def resolve(label: str):
    """The item a label names, following an old label to the item that had it; None if neither."""
    from .models import EvidenceItem, LabelAlias

    item = EvidenceItem.objects.filter(label=label).first()
    if item is None:
        alias = LabelAlias.objects.filter(label=label).select_related("evidence_item").first()
        item = alias.evidence_item if alias else None
    return item
