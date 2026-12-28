"""Rows that go back where they were when another copy turns out to have its own row in their place.

Merging two records of a person moves their role in a case to the kept record. Another copy may meanwhile have given the
kept person that same role. The two rows cannot both be there, and neither can be dropped or made into the other: filed
documents and claims name each. So the moved one goes back to the merged record, on every copy, and only the kept
person's own counts (``cases.roles``). A product registers such a model with the field a merge changes and a function
that tells where a row was moved from.
"""

from __future__ import annotations

from collections.abc import Callable

from django.db import IntegrityError, transaction

from . import registry
from .identity import uuid_for_pk

_MODELS: dict[type, tuple[str, Callable]] = {}


def register(model, field: str, moved_from: Callable) -> None:
    """``moved_from(pk)``: the value ``field`` had before a merge changed it, or None when no merge did."""
    _MODELS[model] = (model._meta.get_field(field).attname, moved_from)


def registered(model) -> bool:
    return model in _MODELS


def _other(model, pk, values: dict):
    """The pk of another row that has the natural key this row would have with ``values`` ({attname: value})."""
    names = [model._meta.get_field(n).attname for n in registry.NATURAL_KEYS.get(model._meta.label, ())]
    key = {n: values[n] for n in names if n in values}
    if not key:
        return None
    if len(key) < len(names):
        now = model._base_manager.filter(pk=pk).values(*names).first()
        if now is None:
            return None
        key = {**now, **key}
    return model._base_manager.filter(**key).exclude(pk=pk).values_list("pk", flat=True).first()


def was_moved(model, pk) -> bool:
    return registered(model) and _MODELS[model][1](pk) is not None


def make_room(model, pk, values: dict, removed=frozenset()) -> None:
    """Before a row (``pk``, or None for a new one) takes ``values``: put back a moved row that is in its place. A row
    that the same batch removes was made again elsewhere, and is matched to its new self instead."""
    if not registered(model) or (other := _other(model, pk, values)) is None:
        return
    if removed and (model._meta.db_table, uuid_for_pk(model, other)) in removed:
        return
    attname, moved_from = _MODELS[model]
    if (before := moved_from(other)) is not None:
        try:
            with transaction.atomic():
                model._base_manager.filter(pk=other).update(**{attname: before})
        except IntegrityError:
            pass  # the merged record has one again: the ordinary rules decide


def place_taken(model, pk, values: dict) -> str | None:
    """The field an edit from a merge would change, when the kept record has its own row here already."""
    if pk is None or not registered(model):
        return None
    attname = _MODELS[model][0]
    if attname not in values or model._base_manager.filter(pk=pk, **{attname: values[attname]}).exists():
        return None
    return attname if _other(model, pk, values) is not None else None
