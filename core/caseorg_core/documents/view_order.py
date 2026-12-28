"""A person's own order for a list, kept in one of their saved views (sort "custom", ``definition["order"]``).

The order is stored as the records' portable ids (``sync.identity``), so it means the same records on every copy of
the case, and is a request like the rest of a view: reading it names only the records the case may see at that moment.
A record it does not list comes after those it does, in the list's ordinary order. Nothing about a record changes.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from uuid import UUID

from caseorg_core.cases.models import Proceeding
from caseorg_core.sync import identity

from . import numbering, scope
from .models import EvidenceItem
from .view_models import SavedEvidenceView

CUSTOM = "custom"
CAPABILITY = "saved-views-order-v1"
MAX_ORDER = 2000


class OrderError(ValueError):
    """An order that cannot be read; the message is plain language."""


@dataclass(frozen=True)
class OrderedRows:
    """How a list names its records, limited to those the case may see now."""

    model: type
    to_pks: Callable[[Proceeding, list], dict]  # {what the list calls it: primary key}
    to_refs: Callable[[Proceeding, list], dict]  # {primary key: what the list calls it}


def has_order(change: dict) -> bool:
    """Sync capability test: a copy that predates own orders would refuse to change such a view."""
    if change.get("model") != SavedEvidenceView._meta.label:
        return False
    definition = (change.get("fields") or {}).get("definition")
    return isinstance(definition, dict) and "order" in definition


def clean(raw) -> list:
    if not isinstance(raw, list) or any(isinstance(r, bool) or not isinstance(r, (int, str)) for r in raw):
        raise OrderError("The order must be a list of rows.")
    if len(raw) > MAX_ORDER:
        raise OrderError(f"Your own order can hold at most {MAX_ORDER} rows.")
    return list(dict.fromkeys(raw))


def _pks(rows: OrderedRows, stored: Iterable[str]) -> dict[str, int]:
    wanted = []
    for value in stored:
        try:
            wanted.append(UUID(str(value)))
        except ValueError:
            continue
    return {str(found): pk for found, pk in identity.pks_for_uuids(rows.model, wanted).items()}


def resolve(rows: OrderedRows, proceeding: Proceeding, stored: Iterable[str]) -> dict[str, object]:
    """{portable id: what the list calls the record}, in the stored order, for records the case may see now."""
    pks = _pks(rows, stored)
    refs = rows.to_refs(proceeding, list(pks.values())) if pks else {}
    return {value: refs[pks[value]] for value in stored if pks.get(value) in refs}


def store(rows: OrderedRows, proceeding: Proceeding, refs: list, before: Iterable[str] = ()) -> list[str]:
    """The portable ids for ``refs``. Records of the order it replaces (``before``) that cannot be seen here now,
    e.g. sealed or not yet synced, were never shown to the person, so they keep their place behind the same record."""
    pks = rows.to_pks(proceeding, refs)
    ids = identity.uuids_for(rows.model._default_manager.filter(pk__in=pks.values())) if pks else {}
    out = list(dict.fromkeys(str(ids[pks[ref]]) for ref in refs if pks.get(ref) in ids))
    if not out:
        return out
    before = list(before)
    shown, kept, previous = set(resolve(rows, proceeding, before)), set(out), None
    for value in before:
        if value not in kept:
            if value in shown:
                continue  # the person took it out of the order
            out.insert(0 if previous is None else out.index(previous) + 1, value)
            kept.add(value)
        previous = value
    return out[:MAX_ORDER]


# --------------------------------------------------------------------------- evidence


def visible_evidence(proceeding: Proceeding):
    return scope.visible_items(proceeding).filter(area=numbering.EVIDENCE_AREA, trashed_at__isnull=True)


def _evidence_pks(proceeding: Proceeding, refs: list) -> dict:
    found: dict = {}
    # The case's own items first: another case may share an item with the same number.
    items = scope.own_first(visible_evidence(proceeding).filter(label__in=[str(r) for r in refs]), proceeding)
    for pk, label in items.values_list("pk", "label"):
        found.setdefault(label, pk)
    return found


def _evidence_refs(proceeding: Proceeding, pks: list) -> dict:
    return dict(visible_evidence(proceeding).filter(pk__in=pks).values_list("pk", "label"))


EVIDENCE = OrderedRows(EvidenceItem, _evidence_pks, _evidence_refs)
