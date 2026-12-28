"""Every place a file is used inside a case, reported by the app that keeps the record.

One registry answers three questions, each with its own function, because the needs differ:

- ``shown``: the places a person may see, for screens. Only file versions ``scope`` allows are asked about. A
  provider that fails is left out and the answer says ``incomplete``, so a screen never shows half a list as whole.
- ``kept_uses`` (its own module): the records that will not change, for guards. Every version counts, hidden or not,
  and a failure is raised.
- ``file_places`` (its own module): one line per place, for Diagnostics.

Register from your AppConfig.ready():

    from caseorg_core.documents import item_uses
    item_uses.register("binders", uses.shown, order=70, kept=..., places=...)

    shown(user, proceeding, versions: {item id: {version ids}}) -> {item id: [item_uses.use(...)]}

``versions`` holds visible versions only; the provider applies scope and policy to anything else it reads. It gets a
whole list and runs a fixed number of queries. ``user`` can be None (no signed-in reader): leave out what needs one.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from django.db import transaction

from . import scope
from .models import DocumentVersion, EvidenceItem

log = logging.getLogger(__name__)

CLAIMS, CHRONOLOGY, WRITING, RECORDS, CORRESPONDENCE = (
    "claims", "chronology", "writing", "records", "correspondence")
# The order on screen, and neutral words. A product may name a group in its own words (``name_group``).
_HEADINGS = {
    CLAIMS: "Claims and facts", CHRONOLOGY: "Chronology", WRITING: "Drafts and notes", RECORDS: "Records",
    CORRESPONDENCE: "Correspondence",
}


@dataclass(frozen=True)
class Provider:
    shown: Callable[..., dict[int, list[dict]]]
    order: int  # where its rows come inside a group, lowest first
    kept: Callable[..., list[dict]] | None = None  # see kept_uses
    places: Callable[..., dict[int, list[dict]]] | None = None  # see file_places


_REGISTRY: dict[str, Provider] = {}


def register(name: str, shown, *, order: int, kept=None, places=None) -> None:
    """Register (or replace) the provider called ``name``. Safe to call again from ready()."""
    if not all(callable(fn) for fn in (shown, kept, places) if fn is not None) or shown is None:
        raise TypeError("provider must be callable")
    _REGISTRY[name] = Provider(shown, order, kept, places)


def unregister(name: str) -> None:
    _REGISTRY.pop(name, None)


def providers(what: str) -> dict[str, Callable]:
    """{name: function} of the providers that answer ``what`` ("kept" or "places")."""
    return {name: fn for name, p in _REGISTRY.items() if (fn := getattr(p, what)) is not None}


def name_group(group: str, heading: str) -> None:
    if group not in _HEADINGS:
        raise ValueError(f"Unknown group {group!r}")
    _HEADINGS[group] = heading


def use(kind: str, group: str, title: str, url: str, *, record, reference: str = "", detail: str = "",
        locked: bool = False, heading: str | None = None, old_title: str | None = None) -> dict:
    """One place. ``record`` identifies it within ``kind``: the same record is listed once, however many passages
    it cites. ``locked``: the record cannot change. ``heading`` and ``old_title`` are the words of the older list
    (``older_groups``); without a heading the place is left out of it."""
    if group not in _HEADINGS:
        raise ValueError(f"Unknown group {group!r}")
    return {"kind": kind, "group": group, "title": title, "url": url, "record": record, "reference": reference,
            "detail": detail, "locked": locked, "heading": heading, "old_title": old_title}


@dataclass
class Answer:
    uses: dict[int, list[dict]] = field(default_factory=dict)  # item id -> places, by provider order
    incomplete: bool = False  # something could not be checked: never read a short list as "that is all"


def shown(user, proceeding, items: Iterable[EvidenceItem], *, strict: bool = False) -> Answer:
    """The places ``user`` may see for each item. ``strict`` raises instead of answering ``incomplete``."""
    versions: dict[int, set[int]] = defaultdict(set)
    rows = scope.all_visible_versions(proceeding).filter(evidence_item__in=[item.pk for item in items])
    for item_id, version_id in rows.values_list("evidence_item_id", "id"):
        versions[item_id].add(version_id)
    answer = Answer()
    if not versions:
        return answer
    seen: dict[int, dict[tuple, dict]] = {item_id: {} for item_id in versions}
    for name, provider in sorted(_REGISTRY.items(), key=lambda entry: entry[1].order):
        try:
            with transaction.atomic():
                found = provider.shown(user, proceeding, {k: set(v) for k, v in versions.items()}) or {}
        except Exception:  # noqa: BLE001 - one app's answer must not take the rest down
            if strict:
                raise
            log.exception("Item use provider %s failed", name)
            answer.incomplete = True
            continue
        for item_id in versions:
            for row in found.get(item_id, []):
                seen[item_id].setdefault((row["kind"], row["record"]), row)
    answer.uses = {item_id: list(rows.values()) for item_id, rows in seen.items()}
    return answer


_PUBLIC = ("kind", "reference", "title", "url", "detail", "locked")


def groups(uses: list[dict]) -> list[dict]:
    """The places of one item under their headings, in the order of the screen."""
    ranks = {group: n for n, group in enumerate(_HEADINGS)}
    out: dict[str, dict] = {}
    for row in sorted(uses, key=lambda row: ranks[row["group"]]):
        group = out.setdefault(row["group"], {"group": row["group"], "heading": _HEADINGS[row["group"]], "links": []})
        group["links"].append({key: row[key] for key in _PUBLIC})
    return list(out.values())


def older_groups(uses: list[dict]) -> list[dict]:
    """The list as screens read it before it was regrouped, kept for one release: its own headings and wording, and
    none of the newer kinds. The record-link picker reads it too."""
    out: dict[str, dict] = {}
    for row in uses:
        if row["heading"] is None:
            continue
        group = out.setdefault(row["heading"], {"heading": row["heading"], "group": row["group"], "links": []})
        group["links"].append({**{key: row[key] for key in _PUBLIC}, "title": row["old_title"] or row["title"]})
    return list(out.values())


def with_originals(proceeding, versions: dict[int, set[int]]) -> dict[int, set[int]]:
    """The versions, and for a copy also its original's visible version with the same bytes. A copy may open its
    original message, letter or register file. It never inherits the original's passages, and a hidden original is
    never followed through a different visible version."""
    out = {item_id: set(ids) for item_id, ids in versions.items()}
    copies = list(EvidenceItem.objects.filter(pk__in=versions, copied_from__isnull=False)
                  .values_list("id", "copied_from_id", "copied_from_version"))
    if not copies:
        return out
    blobs = dict(DocumentVersion.objects.filter(pk__in=set().union(*(versions[pk] for pk, _, _ in copies)))
                 .values_list("id", "blob_id"))
    originals = defaultdict(list)
    for item_id, *rest in (scope.all_visible_versions(proceeding)
                           .filter(evidence_item__in={source for _, source, _ in copies})
                           .values_list("evidence_item_id", "id", "number", "blob_id")):
        originals[item_id].append(rest)
    for pk, source, number in copies:
        same = {blobs[v] for v in versions[pk]}
        out[pk] |= {v for v, n, blob in originals[source] if blob in same and (not number or n == number)}
    return out


def by_item(versions: dict[int, set[int]]) -> dict[int, list[int]]:
    """{version id: item ids}: turns rows found by version back into items."""
    out: dict[int, list[int]] = defaultdict(list)
    for item_id, ids in versions.items():
        for version_id in ids:
            out[version_id].append(item_id)
    return out
