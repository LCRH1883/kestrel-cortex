"""Spoke change applier (S3): write one batch pulled from the hub into this copy's database.

``apply_batch(changes, default_user=…)`` returns ``{"applied", "skipped", "bookkeeping", "integrity_alarms", "errors"}``
(``bookkeeping``: how many of the applied rows were sync's own activity entries, see ``is_bookkeeping``).

The whole batch runs in one transaction with change capture suppressed (nothing pulled is echoed back)
and constraints deferred. Upserts run parents first (``rows.dependency_rank``), deletes children first.
Each change runs in its own savepoint: one refused row is skipped and reported, the rest still apply.

Upserts:
- The local row is found by its sync uuid. A row new to this copy that has a natural key
  (``registry.NATURAL_KEYS``) adopts an existing local row with that key (it takes the hub's uuid), so
  nothing is duplicated. Otherwise it is inserted with the hub's uuid (``caseorg.sync_uuid``), bypassing
  model ``save()`` and signals, with the hub's timestamps.
- Foreign keys are resolved through ``sync_identity``. A missing required parent (held back by the hub's
  policy) skips the row; a missing optional one is left empty. Users are matched by username, else the
  ``default_user``. Per-machine fields (``registry.LOCAL_FIELDS``) are never written.
- Immutable content never changes. Two references assigned after parsing may be filled once.
- ``safety`` rows merge so the stricter state wins (``safety_merge``).
- ``mutable`` and ``derived_kept`` rows take the hub's values, except that a tombstone
  (``registry.TOMBSTONE_FIELDS``) once set is never cleared, and a person's row (``registry.PERSONAL_FIELDS``)
  keeps its local owner.

Deletes remove ``mutable`` and ``derived_kept`` rows only; ``immutable`` and ``safety`` rows are kept.
"""

from __future__ import annotations

import uuid as uuid_mod

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection, models, transaction

from . import hooks, registry, rows, safety_merge
from .identity import pk_for_uuid, suppress_change_capture
from .models import SyncIdentity

APPLIED, SKIPPED = "applied", "skipped"
NO_DELETE = frozenset({registry.IMMUTABLE, registry.SAFETY})
# Sync's own activity entries. They travel like any other, but receiving one is not "something moved": otherwise
# each side's entry about the last sync would make the other side write a new one, every round, forever.
BOOKKEEPING_ACTIONS = frozenset({"sync.pull_completed", "sync.push_received"})


def is_bookkeeping(change: dict) -> bool:
    fields = change.get("fields") if isinstance(change, dict) else None
    return (change.get("model") == "audit.AuditEvent" and isinstance(fields, dict)
            and fields.get("action") in BOOKKEEPING_ACTIONS)


class Skip(Exception):
    """This change cannot be applied on this copy (e.g. its parent was held back by the hub)."""


class Alarm(Exception):
    """An immutable row arrived with different content: kept as it is, and reported."""

    def __init__(self, fields: list[str]):
        super().__init__(f"Immutable row differs in {', '.join(fields)}")
        self.fields = fields


class _Users:
    """Usernames to local user ids, with a fallback user for unknown names."""

    def __init__(self, default_user):
        self.default_id = getattr(default_user, "pk", None)
        self._known: dict[str, int | None] = {}
        self.model = get_user_model()

    def resolve(self, value) -> int | None:
        name = value.get("username") if isinstance(value, dict) else None
        if not name:
            return self.default_id
        if name not in self._known:
            found = self.model._default_manager.filter(**{self.model.USERNAME_FIELD: name}).values_list(
                "pk", flat=True).first()
            self._known[name] = found
        return self._known[name] or self.default_id


# --------------------------------------------------------------------------- decoding


# Rows stored once per pair with the lower id first (a check constraint). Ids differ between copies, so a pair
# that was in order on the sender can arrive reversed: put it back in order here.
ORDERED_PAIRS = {
    "cases.ProceedingLink": ("first_id", "second_id"),
    "documents.EvidenceLink": ("first_id", "second_id"),
}

# The parser creates these rows before it assigns a thread or imports a child file.
# Either assignment can cross a page boundary. Never replace a populated reference.
LATE_LINKS = {
    "correspondence.EmailMessage": "conversation_id",
    "correspondence.MimePart": "child_item_id",
}


def upsert_order(model, change):
    # A new draft owns its revisions, but its head points back at one of them.
    # Create it first. Existing drafts advance only after the new revision exists.
    rank = rows.dependency_rank(model)
    if model._meta.label == "drafts.WorkingDocument":
        try:
            known = pk_for_uuid(model, uuid_mod.UUID(str(change["uuid"])))
        except (KeyError, ValueError):
            known = None  # malformed changes are reported by the per-row handler
        rank = rows.dependency_rank(model._meta.get_field("head").related_model) + (1 if known else -1)
    return (bool(change.get("snapshot")), rank, change.get("seq") or 0)


def _in_order(model, values: dict) -> dict:
    pair = ORDERED_PAIRS.get(model._meta.label)
    if pair:
        a, b = pair
        if values.get(a) is not None and values.get(b) is not None and values[a] > values[b]:
            values[a], values[b] = values[b], values[a]
            # Natural keys and changes from older senders have no relationship field.
            if model._meta.label == "documents.EvidenceLink" and "relationship" in values:
                values["relationship"] = model.inverse(values["relationship"])
    return values


def _decode(model, fields: dict, users: _Users) -> dict:
    """{attname: value} for this copy. Raises Skip when a required reference cannot be resolved."""
    label = model._meta.label
    out = {}
    for field in rows.synced_fields(model):
        if field.name not in fields:
            continue
        value = fields[field.name]
        if field.is_relation:
            if value is None:
                resolved = None
            elif rows.is_user_model(field.related_model):
                resolved = users.resolve(value)
            else:
                resolved = pk_for_uuid(field.related_model, uuid_mod.UUID(str(value)))
            if resolved is None and value is not None:
                if label == "review.Restriction" and field.name in ("item", "acquisition"):
                    raise Skip(f"{field.name}: restriction target is unavailable")
                if not field.null:
                    raise Skip(f"{field.name}: not on this computer")
            out[field.attname] = resolved
        else:
            decoded = rows.decode_value(field, value)
            if isinstance(decoded, str) and hooks.has_rewriter(label, field.name):
                decoded = hooks.import_text(label, field.name, decoded)
            out[field.attname] = decoded
    return _in_order(model, out)


def natural_twin(model, key: dict | None, users: _Users | None = None) -> object | None:
    """The pk of a local row with this natural key; None when there is none (or no key)."""
    if not key:
        return None
    filters = {}
    for name, value in key.items():
        base = name[:-5] if name.endswith(("_uuid", "_user")) else name
        field = model._meta.get_field(base)
        if name.endswith("_user"):
            target = (users or _Users(None)).resolve({"username": value}) if value else None
            if target is None:
                return None
            filters[field.attname] = target
        elif field.is_relation:
            if value is None and field.null:
                filters[field.attname] = None  # an empty reference is part of the key (IS NULL)
                continue
            target = pk_for_uuid(field.related_model, uuid_mod.UUID(str(value))) if value else None
            if target is None:
                return None
            filters[field.attname] = target
        else:
            filters[field.attname] = rows.decode_value(field, value)
    return model._base_manager.filter(**_in_order(model, filters)).values_list("pk", flat=True).first()


def _adopt(model, key: dict, row_uuid, users: _Users | None = None) -> object | None:
    """The pk of a local row with this natural key, re-keyed to the hub's uuid; None when there is none."""
    pk = natural_twin(model, key, users)
    if pk is None:
        return None
    SyncIdentity.objects.filter(table_name=model._meta.db_table, row_pk=str(pk), deleted_at__isnull=True).update(
        uuid=row_uuid)
    return pk


# --------------------------------------------------------------------------- writing


def _set_sync_uuid(value: str) -> None:
    with connection.cursor() as cur:
        cur.execute("SELECT set_config('caseorg.sync_uuid', %s, true)", [value])


def _insert(model, values: dict, row_uuid) -> None:
    """Insert one row with the hub's uuid. Raw: no save(), no auto timestamps, no signals."""
    obj = model(**values)
    fields = [f for f in model._meta.concrete_fields if not (f.primary_key and isinstance(f, models.AutoField))]
    _set_sync_uuid(str(row_uuid))
    model._base_manager._insert([obj], fields=fields, returning_fields=model._meta.db_returning_fields, raw=True)
    _set_sync_uuid("")


def _upsert(model, change: dict, users: _Users, *, policy=None) -> str:
    cls = registry.classify(model)
    row_uuid = uuid_mod.UUID(str(change["uuid"]))
    pk = pk_for_uuid(model, row_uuid)
    adopted = False
    if pk is None and change.get("natural_key"):
        pk = _adopt(model, change["natural_key"], row_uuid, users)
        adopted = pk is not None
    values = _decode(model, change.get("fields") or {}, users)
    personal = registry.personal_field(model)
    if personal and pk is not None:
        # A person's row keeps the local owner it arrived with; usernames may differ between copies.
        values.pop(model._meta.get_field(personal).attname, None)
    handler = hooks.snapshot_handler(model)
    if handler and handler.receive(pk, row_uuid, values, change, users, policy):
        return APPLIED
    if pk is None:
        _insert(model, values, row_uuid)
        # The document may have arrived on an earlier page before its revision.
        if model._meta.label == "drafts.WorkingRevision" and change.get("is_head") is True:
            parent = model._meta.get_field("document").related_model
            parent.objects.filter(pk=values["document_id"], head_id=None).update(head_id=pk_for_uuid(model, row_uuid))
        return APPLIED
    if not values:
        return APPLIED
    current = model._base_manager.filter(pk=pk).values(*values).first()
    if cls == registry.IMMUTABLE:
        differs = [k for k in values if current[k] != values[k]]
        link = LATE_LINKS.get(model._meta.label)
        if link and differs == [link] and current[link] is None and values[link] is not None:
            if model._base_manager.filter(pk=pk, **{link: None}).update(**{link: values[link]}):
                return APPLIED
            if model._base_manager.filter(pk=pk, **{link: values[link]}).exists():
                return APPLIED
        if differs and not adopted:
            raise Alarm(differs)
        return APPLIED  # identical (or the same thing adopted by its natural key): nothing to write
    if cls == registry.SAFETY:
        values = safety_merge.merge(model._meta.label, current, values)
    values = registry.keep_tombstone(model, current, values)
    changed = {k: v for k, v in values.items() if current[k] != v}
    if changed:
        model._base_manager.filter(pk=pk).update(**changed)
    return APPLIED


def _delete(model, change: dict, users: _Users) -> str:
    if registry.classify(model) in NO_DELETE:
        return SKIPPED
    pk = pk_for_uuid(model, uuid_mod.UUID(str(change["uuid"])))
    if pk is None:
        return SKIPPED
    model._base_manager.filter(pk=pk).delete()
    return APPLIED


def _run(summary: dict, fn, model, change: dict, users: _Users) -> None:
    where = {"model": model._meta.label, "uuid": str(change.get("uuid")), "seq": change.get("seq")}
    try:
        with transaction.atomic():
            outcome = fn(model, change, users)
    except Alarm as exc:
        summary["skipped"] += 1
        summary["integrity_alarms"].append({**where, "fields": exc.fields, "detail": str(exc)})
        return
    except Skip:
        outcome = SKIPPED
    except (DatabaseError, ValidationError, ValueError, TypeError, KeyError) as exc:
        summary["skipped"] += 1
        summary["errors"].append({**where, "detail": str(exc)[:300]})
        return
    summary[outcome] += 1
    if outcome == APPLIED and is_bookkeeping(change):
        summary["bookkeeping"] += 1


def apply_batch(changes: list[dict], *, default_user=None) -> dict:
    """Apply one batch from ``GET /api/sync/v1/changes`` (see the module docstring)."""
    summary = {APPLIED: 0, SKIPPED: 0, "bookkeeping": 0, "integrity_alarms": [], "errors": []}
    users = _Users(default_user)
    upserts, deletes = [], []
    for change in changes:
        model = rows.model_for_table(str(change.get("table") or ""))
        if model is None:
            summary[SKIPPED] += 1
            continue
        (deletes if change.get("op") == "D" else upserts).append((model, change))
    upserts.sort(key=lambda mc: upsert_order(*mc))
    deletes.sort(key=lambda mc: (-rows.dependency_rank(mc[0]), -(mc[1].get("seq") or 0)))
    with suppress_change_capture():
        with connection.cursor() as cur:
            cur.execute("SET CONSTRAINTS ALL DEFERRED")
        for model, change in upserts:
            _run(summary, _upsert, model, change, users)
        for model, change in deletes:
            _run(summary, _delete, model, change, users)
    return summary
