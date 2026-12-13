"""Rows on the wire (S3): which fields of a synced model travel, and how values are written and read back.

Shared by the hub's export (``serializer.py``) and the spoke's applier (``applier.py``), so both sides
agree on one format:

- a foreign key to a synced row travels as that row's sync uuid (``"0190…"``) or ``None``;
- a foreign key to a user (``registry.MAPPED_LOCAL``) travels as ``{"username": …}`` or ``None``;
- a per-machine field (``registry.LOCAL_FIELDS``) never travels;
- dates and times travel as ISO text, decimals and uuids as text, durations as Django duration text,
  bytes as base64, JSON as JSON; ``field.to_python`` reads each back exactly;
- an auto-numbered primary key never travels (each copy numbers its own rows);
- search vectors never travel (each copy builds its own).
"""

from __future__ import annotations

import base64
import uuid as uuid_mod
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from functools import cache

from django.db import models
from django.utils.duration import duration_string

from . import hooks, registry

SKIPPED_TYPES = frozenset({"SearchVectorField"})


# --------------------------------------------------------------------------- models and fields


@cache
def models_by_table() -> dict:
    """{db table: model} for every model whose rows sync."""
    return {m._meta.db_table: m for m in registry.identity_models()}


def model_for_table(table: str):
    return models_by_table().get(table)


def is_synced_model(model) -> bool:
    return model is not None and registry.classify(model) in registry.IDENTITY_CLASSES


def is_user_model(model) -> bool:
    return model is not None and model._meta.label in registry.MAPPED_LOCAL


def _travels(model, field) -> bool:
    if field.primary_key and isinstance(field, models.AutoField):
        return False
    if type(field).__name__ in SKIPPED_TYPES or getattr(field, "generated", False):
        return False
    if registry.is_local_field(model, field.name):
        return False
    if field.is_relation:
        target = field.related_model
        return is_synced_model(target) or is_user_model(target)
    return True


@cache
def synced_fields(model) -> tuple:
    """The concrete fields of ``model`` that travel, in model order."""
    return tuple(f for f in model._meta.concrete_fields if _travels(model, f))


@cache
def dependency_rank(model) -> int:
    """0 for a model pointing at no other synced model; otherwise one more than its deepest parent."""
    return _rank(model, frozenset())


def _rank(model, visiting: frozenset) -> int:
    best = 0
    for f in model._meta.concrete_fields:
        target = f.related_model if f.is_relation else None
        if target is None or target is model or target in visiting or not is_synced_model(target):
            continue
        best = max(best, 1 + _rank(target, visiting | {model}))
    return best


# --------------------------------------------------------------------------- values


def encode_value(field, value):
    """A JSON-safe form of one plain (non-relation) value."""
    if value is None or isinstance(field, models.JSONField):
        return value
    if isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return duration_string(value)
    if isinstance(value, (Decimal, uuid_mod.UUID)):
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return base64.b64encode(bytes(value)).decode("ascii")
    if isinstance(value, (list, tuple)):
        return [encode_value(getattr(field, "base_field", field), v) for v in value]
    return str(value)


def decode_value(field, value):
    """The Python value of one plain field, read back from its wire form."""
    if value is None or isinstance(field, models.JSONField):
        return value
    base = getattr(field, "base_field", None)
    if base is not None and isinstance(value, list):
        return [decode_value(base, v) for v in value]
    return field.to_python(value)


class UuidCache:
    """Sync uuids of (model, pk) pairs, looked up once per batch."""

    def __init__(self):
        self._known: dict[tuple, str | None] = {}

    def get(self, model, pk) -> str | None:
        key = (model._meta.db_table, str(pk))
        if key not in self._known:
            from .identity import uuid_for_pk

            found = uuid_for_pk(model, pk)
            self._known[key] = str(found) if found else None
        return self._known[key]


def encode_row(obj, uuids: UuidCache) -> dict:
    """{field name: wire value} for one row. Text fields with a registered rewriter are rewritten."""
    model = type(obj)
    label = model._meta.label
    out = {}
    for field in synced_fields(model):
        raw = getattr(obj, field.attname)
        if field.is_relation:
            if raw is None:
                out[field.name] = None
            elif is_user_model(field.related_model):
                user = getattr(obj, field.name)
                out[field.name] = {"username": user.get_username()}
            else:
                out[field.name] = uuids.get(field.related_model, raw)
        else:
            value = encode_value(field, raw)
            if isinstance(value, str) and hooks.has_rewriter(label, field.name):
                value = hooks.export_text(label, field.name, value)
            out[field.name] = value
    return out


# --------------------------------------------------------------------------- natural keys


def natural_key(obj, uuids: UuidCache) -> dict | None:
    """The row's natural key (``registry.NATURAL_KEYS``), with foreign keys as ``<name>_uuid`` and users as
    ``<name>_user`` (the username)."""
    names = registry.NATURAL_KEYS.get(type(obj)._meta.label)
    if not names:
        return None
    out = {}
    for name in names:
        field = type(obj)._meta.get_field(name)
        if field.is_relation and is_user_model(field.related_model):
            user = getattr(obj, field.name)
            out[f"{name}_user"] = user.get_username() if user is not None else None
        elif field.is_relation:
            raw = getattr(obj, field.attname)
            out[f"{name}_uuid"] = uuids.get(field.related_model, raw) if raw is not None else None
        else:
            out[name] = encode_value(field, getattr(obj, field.attname))
    return out
