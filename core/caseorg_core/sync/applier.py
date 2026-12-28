"""Spoke change applier (S3): write one batch pulled from the hub into this copy's database.

``apply_batch(changes, default_user=…)`` returns ``{"applied", "skipped", "held", "bookkeeping", "integrity_alarms",
"errors"}`` (``bookkeeping``: how many of the applied rows were sync's own activity entries, see ``is_bookkeeping``;
``held``: rows of this batch now waiting for a parent, see below).

The whole batch runs in one transaction with change capture suppressed (nothing pulled is echoed back)
and constraints deferred. Upserts run parents first (``rows.dependency_rank``), deletes children first.
Each change runs in its own savepoint: one refused row is skipped and reported, the rest still apply.

Upserts:
- The local row is found by its sync uuid. A row new to this copy that has a natural key
  (``registry.NATURAL_KEYS``) adopts an existing local row with that key (it takes the hub's uuid), so
  nothing is duplicated. Otherwise it is inserted with the hub's uuid (``caseorg.sync_uuid``), bypassing
  model ``save()`` and signals, with the hub's timestamps.
- Foreign keys are resolved through ``sync_identity``. A row whose required parent is not here yet is retried
  after the rest of the batch (a snapshot parent runs after plain rows). If the parent is still missing, the row
  is **held**: kept as a local "waiting_parent" record (``SyncConflict`` without a device, op ``U``, marker
  ``waits:<parent model>:<uuid>``) that Settings → Sync shows. It never stops the pull cursor; it is applied and
  closed as soon as the parent arrives (later in the same pull or a later one, ``release_held``), and a newer
  applied change for the same row closes it. A missing optional parent is left empty. Users are matched by username, else the
  ``default_user``. Per-machine fields (``registry.LOCAL_FIELDS``) are never written.
- Immutable content never changes. Two references assigned after parsing may be filled once.
- ``safety`` rows merge so the stricter state wins, except that a restriction lifted by staff is lifted here too
  (``safety_merge``).
- A few ``mutable`` rows merge with this copy's row instead of being overwritten (``field_merge``), e.g. the pages a
  person has seen are the union of both copies.
- ``mutable`` and ``derived_kept`` rows take the hub's values, except that a tombstone
  (``registry.TOMBSTONE_FIELDS``) once set is never cleared, and a person's row (``registry.PERSONAL_FIELDS``)
  keeps its local owner.

Deletes remove ``mutable`` and ``derived_kept`` rows only; ``immutable`` and ``safety`` rows are kept. A delete that
this copy's own offline work still depends on is deferred as a local conflict (``_pulled_delete``).
"""

from __future__ import annotations

import logging
import uuid as uuid_mod

from django.contrib.auth import get_user_model
from django.core.exceptions import FieldDoesNotExist, ValidationError
from django.db import DatabaseError, connection, models, transaction
from django.db.models.deletion import ProtectedError

from . import aliases, field_merge, give_way, hooks, registry, rows, safety_merge
from .identity import pk_for_uuid, suppress_change_capture
from .models import SyncChange, SyncIdentity

log = logging.getLogger(__name__)

APPLIED, SKIPPED = "applied", "skipped"
WAITS = "waits:"  # marker of a held row: "waits:<parent model label>:<parent uuid>"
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


class MissingReference(Skip):
    """A required reference is not on this copy. ``uid`` is the sync uuid the change pointed at."""

    def __init__(self, field_name: str, related_model, uid):
        super().__init__(f"{field_name}: not on this computer")
        self.field_name, self.related_model, self.uid = field_name, related_model, uid


class Conflict(Exception):
    """A product hook found that a pushed change competes with the hub's current state.

    The hub records it with the existing conflict records instead of refusing it for retry. A pull never
    raises this (hooks raise it only when judging a desktop's push).
    """

    def __init__(self, fields: list[str]):
        super().__init__(f"Competes with the server's current {', '.join(fields)}")
        self.fields = fields


class Alarm(Exception):
    """An immutable row arrived with different content: kept as it is, and reported."""

    def __init__(self, fields: list[str]):
        super().__init__(f"Immutable row differs in {', '.join(fields)}")
        self.fields = fields


class _Users:
    """Usernames to local user ids, with a fallback user for unknown names."""

    def __init__(self, default_user, replica=None):
        self.replica = replica
        self.removed: set = set()  # (table, uuid) of the rows this batch removes (give_way)
        self.actor = default_user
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

    def is_staff(self, user_id) -> bool:
        """Whether a lift by this local user counts: they and the person who paired the copies are both staff."""
        needed = {user_id, getattr(self.actor, "pk", None)}
        return None not in needed and self.model._default_manager.filter(
            pk__in=needed, is_active=True, is_staff=True).count() == len(needed)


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


# Filing an Inbox item in a case (documents.ownership) stores its bytes again in that case's vault. The record of
# what was received does not change, only which stored copy it points at.
STORED_IN = {"documents.Acquisition": "blob_id", "documents.DocumentVersion": "blob_id"}


def _moved_store(model, current: dict, values: dict, differs: list[str]) -> bool | None:
    """Whether to take an otherwise unchangeable row's new storage place or owner. None: not such a change, so the
    difference is an alarm. False: ours is already the filed one, so an older message changes nothing."""
    label = model._meta.label
    if label == "documents.LabelAlias" and differs == ["proceeding_id"]:
        return values["proceeding_id"] is not None
    if differs != [STORED_IN.get(label)] or None in (current["blob_id"], values["blob_id"]):
        return None
    from caseorg_core.documents.models import Blob

    held = Blob.objects.in_bulk([current["blob_id"], values["blob_id"]])
    old, new = held.get(current["blob_id"]), held.get(values["blob_id"])
    if old is None or new is None or old.sha256 != new.sha256:
        return None
    return new.proceeding_id is not None or old.proceeding_id is None


def upsert_order(model, change):
    # A new draft owns its revisions, but its head points back at one of them.
    # Create it first. Existing drafts advance only after the new revision exists.
    rank = rows.dependency_rank(model)
    # A typed reference in JSON can depend on a row outside the model's FK graph.
    apply_after = getattr(hooks.snapshot_handler(model), "apply_after", None)
    if apply_after and (dependency := apply_after(change)):
        rank = max(rank, rows.dependency_rank(dependency) + 1)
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
                uid = uuid_mod.UUID(str(value))
                resolved = pk_for_uuid(field.related_model, uid)
                if resolved is None:
                    resolved = aliases.referenced_pk(field.related_model, uid, users.replica)
            if resolved is None and value is not None:
                if label == "review.Restriction" and field.name in ("item", "acquisition"):
                    raise Skip(f"{field.name}: restriction target is unavailable")
                if label == "documents.EvidenceFlag" and field.name == "anchor":
                    raise Skip("anchor: flag passage is unavailable")
                if not field.null or hooks.needs_reference(label, field.name) or (
                    label == "correspondence.AttachmentReceiptCorrection" and field.name == "supersedes"
                ):
                    raise MissingReference(field.name, field.related_model, uid)
            out[field.attname] = resolved
        else:
            decoded = rows.decode_value(field, value)
            if isinstance(decoded, str) and hooks.has_rewriter(label, field.name):
                decoded = hooks.import_text(label, field.name, decoded)
            out[field.attname] = decoded
    return _in_order(model, out)


def natural_twin(model, key: dict | None, users: _Users | None = None) -> object | None:
    """The pk of a local row with this natural key; None when there is none (or no key)."""
    if not isinstance(key, dict) or not key:
        return None
    filters = {}
    for name, value in key.items():
        try:
            field, own = model._meta.get_field(name), True  # a field may itself be called "first_uuid"
        except FieldDoesNotExist:
            base, own = name[:-5] if name.endswith(("_uuid", "_user")) else name, False
            try:
                field = model._meta.get_field(base)
            except FieldDoesNotExist:
                return None
        if not getattr(field, "concrete", False):
            return None
        if own and not field.is_relation:
            filters[field.attname] = rows.decode_value(field, value)
        elif name.endswith("_user"):
            target = (users or _Users(None)).resolve({"username": value}) if value else None
            if target is None:
                return None
            filters[field.attname] = target
        elif field.is_relation:
            if value is None and field.null:
                filters[field.attname] = None  # an empty reference is part of the key (IS NULL)
                continue
            uid = uuid_mod.UUID(str(value)) if value else None
            target = pk_for_uuid(field.related_model, uid) if uid else None
            if target is None and uid and users is not None:
                target = aliases.referenced_pk(field.related_model, uid, users.replica)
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
    fields = [
        f for f in model._meta.concrete_fields
        if not (f.primary_key and isinstance(f, models.AutoField)) and not getattr(f, "generated", False)
    ]
    for f in fields:
        if (f.attname not in values and not f.null
                and (getattr(f, "auto_now", False) or getattr(f, "auto_now_add", False))
                and getattr(obj, f.attname) is None):
            f.pre_save(obj, add=True)
    _set_sync_uuid(str(row_uuid))
    model._base_manager._insert([obj], fields=fields, returning_fields=model._meta.db_returning_fields, raw=True)
    _set_sync_uuid("")


def insert_copy(model, fields: dict, default_user) -> object:
    """A new row with these wire values and an identity of its own, made on this copy. Returns its pk."""
    obj = model(**_decode(model, fields, _Users(default_user)))
    obj.save(force_insert=True)
    return obj.pk


def _clear_tombstone(model, row_uuid) -> None:
    """The hub sends only rows it holds. A row this copy deleted comes back when its delete met an edit made elsewhere:
    the hub kept the edited row and flagged the delete as a conflict. The old tombstone would block the row's identity.
    """
    SyncIdentity.objects.filter(table_name=model._meta.db_table, uuid=row_uuid, deleted_at__isnull=False).delete()


def _upsert(model, change: dict, users: _Users, *, policy=None) -> str:
    cls = registry.classify(model)
    row_uuid = uuid_mod.UUID(str(change["uuid"]))
    pk = pk_for_uuid(model, row_uuid)
    adopted = False
    if give_way.registered(model):
        give_way.make_room(model, pk, _decode(model, change.get("fields") or {}, users), users.removed)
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
        _clear_tombstone(model, row_uuid)
        _insert(model, values, row_uuid)
        # The document may have arrived on an earlier page before its revision.
        if model._meta.label == "drafts.WorkingRevision" and change.get("is_head") is True:
            parent = model._meta.get_field("document").related_model
            parent.objects.filter(pk=values["document_id"], head_id=None).update(head_id=pk_for_uuid(model, row_uuid))
        return APPLIED
    if not values:
        return APPLIED
    current_fields = set(values)
    if (cls == registry.SAFETY or field_merge.merges(model._meta.label)
            or model._meta.label in registry.TOMBSTONE_FIELDS):
        current_fields.update(f.attname for f in rows.synced_fields(model))
    current = model._base_manager.filter(pk=pk).values(*current_fields).first()
    if current is None:
        return SKIPPED
    if cls == registry.IMMUTABLE:
        differs = [k for k in values if current[k] != values[k]]
        link = LATE_LINKS.get(model._meta.label)
        if link and differs == [link] and current[link] is None and values[link] is not None:
            if model._base_manager.filter(pk=pk, **{link: None}).update(**{link: values[link]}):
                return APPLIED
            if model._base_manager.filter(pk=pk, **{link: values[link]}).exists():
                return APPLIED
        if differs and not adopted:
            moved = _moved_store(model, current, values, differs)
            if moved is None:
                raise Alarm(differs)
            if moved:
                model._base_manager.filter(pk=pk).update(**{differs[0]: values[differs[0]]})
        return APPLIED  # identical (or the same thing adopted by its natural key): nothing to write
    if cls == registry.SAFETY:
        values = safety_merge.merge(model._meta.label, current, values, is_staff=users.is_staff)
    values = field_merge.merge(model._meta.label, current, values)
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


def _local_only(objs) -> bool:
    """Every row was created on this copy (it has a local insert in the outbox) and never came from the hub."""
    for obj in objs:
        model = type(obj)
        if not rows.is_synced_model(model):
            return False
        uid = SyncIdentity.objects.filter(table_name=model._meta.db_table, row_pk=str(obj.pk),
                                          deleted_at__isnull=True).values_list("uuid", flat=True).first()
        if uid is None or not SyncChange.objects.filter(
            table_name=model._meta.db_table, row_uuid=uid, op=SyncChange.Op.INSERT,
        ).exists():
            return False
    return True


def _pulled_delete(model, change: dict, users: _Users) -> str:
    """A delete from the hub. Offline work on this copy that still depends on the row defers it.

    The hub cannot hold a row that protects the deleted one (it would have refused its own delete), so local
    protecting rows are this copy's unsent or refused work. The delete is recorded as a local conflict, the
    page still completes, and ``retry_deferred_deletes`` applies it once that work is gone. Rows that came
    from the hub keep the old failure, so the page is retried.
    """
    try:
        return _delete(model, change, users)
    except ProtectedError as exc:
        if not _local_only(exc.protected_objects):
            raise
        pk = pk_for_uuid(model, uuid_mod.UUID(str(change["uuid"])))
        # Return rather than raise: the record must survive this change's savepoint.
        _record_deferred_delete(model, pk, change["uuid"], exc.protected_objects)
        return SKIPPED


def _record_deferred_delete(model, pk, row_uuid, protecting) -> None:
    from .models import SyncConflict

    obj = model._base_manager.get(pk=pk)
    labels = sorted({f"depends:{type(o)._meta.label}" for o in protecting})
    conflict = SyncConflict.objects.filter(
        table_name=model._meta.db_table, row_uuid=row_uuid, device__isnull=True, op="D",
        status=SyncConflict.Status.PENDING,
    ).first() or SyncConflict(table_name=model._meta.db_table, model_label=model._meta.label,
                              row_uuid=row_uuid, device=None, op="D")
    conflict.server_fields = {}  # the server deleted it
    conflict.desktop_fields = rows.encode_row(obj, rows.UuidCache())
    conflict.changed_fields = labels
    conflict.save()


def deferred_delete(conflict) -> bool:
    """Apply one deferred hub delete. True when the row is gone; False while local work still protects it."""
    model = rows.model_for_table(conflict.table_name)
    pk = pk_for_uuid(model, conflict.row_uuid) if model else None
    if pk is None:
        return True
    try:
        with transaction.atomic(), suppress_change_capture():
            model._base_manager.filter(pk=pk).delete()
    except ProtectedError:
        return False
    return True


def retry_deferred_deletes() -> int:
    """Apply the hub's deletes that waited for this copy's own dependent work. Returns how many applied."""
    from django.utils import timezone

    from .models import SyncConflict

    done = 0
    pending = SyncConflict.objects.filter(device__isnull=True, op="D", status=SyncConflict.Status.PENDING)
    for conflict in pending.select_for_update(skip_locked=True):
        if deferred_delete(conflict):
            conflict.status = SyncConflict.Status.KEEP_SERVER
            conflict.resolved_at = timezone.now()
            conflict.save(update_fields=["status", "resolved_at"])
            done += 1
    return done


def _unsent_review(model, change, pushed_through):
    """Don't overwrite a local review made after the push pass started."""
    if pushed_through is None or not hooks.push_comparison(model):
        return False
    uid = uuid_mod.UUID(str(change["uuid"]))
    pk = pk_for_uuid(model, uid)
    if pk is not None:
        # Wait for an in-flight review to finish before checking its outbox entry.
        model._base_manager.order_by().select_for_update(of=("self",)).filter(pk=pk).values_list("pk", flat=True).first()
    return SyncChange.objects.filter(
        table_name=model._meta.db_table, row_uuid=uid, seq__gt=pushed_through,
    ).exists()


def _unsent_delete(model, change, pushed_through) -> bool:
    """Don't bring back a row this copy deleted after the push pass started: the delete goes up first."""
    if pushed_through is None or change.get("op") == "D":
        return False
    return SyncChange.objects.filter(table_name=model._meta.db_table, row_uuid=uuid_mod.UUID(str(change["uuid"])),
                                     seq__gt=pushed_through, op=SyncChange.Op.DELETE).exists()


def _run(summary: dict, fn, model, change: dict, users: _Users, pushed_through=None, parked=None) -> None:
    """Apply one change in its own savepoint and count the outcome. With ``parked`` (a list), a change whose
    required parent is not on this copy yet is put there instead of being counted, for ``apply_batch`` to retry."""
    where = {"model": model._meta.label, "uuid": str(change.get("uuid")), "seq": change.get("seq")}
    try:
        with transaction.atomic():
            original = change
            if users.replica:
                from .export_scope import ExportScope
                change = aliases.translate(model, change, ExportScope(users.actor), users.replica)
            waiting = _unsent_review(model, change, pushed_through) or _unsent_delete(model, change, pushed_through)
            if waiting:
                summary["skipped"] += 1
                summary["errors"].append({**where, "detail": "A local change is waiting to be sent. Sync again."})
                return
            outcome = fn(model, change, users)
            aliases.remember(model, original, change, users.replica)
            if outcome == APPLIED and change.get("op") != "D":
                _close_holds(model, original)
    except Alarm as exc:
        summary["skipped"] += 1
        summary["integrity_alarms"].append({**where, "fields": exc.fields, "detail": str(exc)})
        return
    except MissingReference as exc:
        if parked is not None:
            parked.append((model, change, exc))
            return
        outcome = SKIPPED
    except (Skip, Conflict):
        outcome = SKIPPED
    except (DatabaseError, ValidationError, ValueError, TypeError, KeyError) as exc:
        summary["skipped"] += 1
        summary["errors"].append({**where, "detail": str(exc)[:300]})
        return
    summary[outcome] += 1
    if outcome == APPLIED and is_bookkeeping(change):
        summary["bookkeeping"] += 1


def _retry_waiting(summary: dict, waiting: list, users: _Users, pushed_through) -> list:
    """Retry rows whose required parent was not here yet: it may have come later in the same batch (a snapshot
    runs after plain rows; a parent can follow its child in the page). Repeats while a pass applies something.
    Returns the rows still waiting."""
    while waiting:
        retry, waiting[:] = list(waiting), []
        for model, change, _exc in retry:
            _run(summary, _upsert, model, change, users, pushed_through, waiting)
        if len(waiting) == len(retry):
            break
    return waiting


# ------------------------------------------------------------------ rows held for a parent


def _held(model=None, row_uuid=None):
    from .models import SyncConflict

    qs = SyncConflict.objects.filter(device__isnull=True, op="U", status=SyncConflict.Status.PENDING,
                                     changed_fields__0__startswith=WAITS)
    if model is not None:
        qs = qs.filter(table_name=model._meta.db_table, row_uuid=row_uuid)
    return qs


def _seq(change: dict) -> int:
    try:
        return int(change.get("seq") or 0)
    except (TypeError, ValueError):
        return 0


def _proceeding_uuid(change: dict):
    value = (change.get("fields") or {}).get("proceeding")
    try:
        return uuid_mod.UUID(str(value)) if value else None
    except ValueError:
        return None


def _hold(model, change: dict, exc: MissingReference, replica) -> None:
    """Keep a row whose required parent is not on this copy until that parent arrives. One record per row; a
    newer change for the row replaces the one held."""
    from .models import SyncConflict

    row_uuid = uuid_mod.UUID(str(change["uuid"]))
    marker = f"{WAITS}{exc.related_model._meta.label}:{exc.uid}"
    held = _held(model, row_uuid).first()
    if held is not None and _seq(held.server_fields.get("change") or {}) > _seq(change):
        return  # an even newer change is already waiting
    held = held or SyncConflict(table_name=model._meta.db_table, model_label=model._meta.label, row_uuid=row_uuid,
                                device=None, op="U")
    held.proceeding_uuid = _proceeding_uuid(change)
    held.server_fields = {"change": change, "replica": str(replica) if replica else None}
    held.desktop_fields = {}
    held.changed_fields = [marker]
    held.save()


def _close_holds(model, change: dict) -> None:
    """A change for this row applied: an older held change for it is no longer needed."""
    from django.utils import timezone

    from .models import SyncConflict

    for held in _held(model, uuid_mod.UUID(str(change["uuid"]))):
        if _seq(held.server_fields.get("change") or {}) <= _seq(change):
            held.status = SyncConflict.Status.KEEP_SERVER
            held.resolved_at = timezone.now()
            held.save(update_fields=["status", "resolved_at"])


def _parent_here(held, replica) -> bool:
    marker = (held.changed_fields or [""])[0][len(WAITS):]
    label, _, uid = marker.rpartition(":")
    try:
        from django.apps import apps

        parent = apps.get_model(label)
        uid = uuid_mod.UUID(uid)
    except (LookupError, ValueError):
        return True  # unreadable marker: let the retry say what is wrong
    return pk_for_uuid(parent, uid) is not None or aliases.referenced_pk(parent, uid, replica) is not None


def release_held(default_user=None, *, only_ready=True) -> dict:
    """Apply held rows whose parent is now on this copy; close each one that applies. Never adds to a batch's
    errors (a held row must not stop the pull): a row that still cannot be applied stays held, its marker updated.
    Returns ``{"released", "still_held"}``."""
    out = {"released": 0, "still_held": 0}
    while True:
        pass_released = 0
        still_held = 0
        for held in list(_held().order_by("id")):
            stored = held.server_fields or {}
            replica = uuid_mod.UUID(stored["replica"]) if stored.get("replica") else None
            if only_ready and not _parent_here(held, replica):
                still_held += 1
                continue
            change = stored.get("change") or {}
            model = rows.model_for_table(held.table_name)
            if model is None or not change:
                continue
            summary = {APPLIED: 0, SKIPPED: 0, "bookkeeping": 0, "integrity_alarms": [], "errors": []}
            waiting: list = []
            users = _Users(default_user, replica)
            with transaction.atomic(), suppress_change_capture():
                _run(summary, _upsert, model, change, users, None, waiting)
                if waiting:
                    _hold(model, change, waiting[0][2], replica)
            if summary[APPLIED]:
                pass_released += 1  # _run closed the record
            else:
                still_held += 1
                if summary["errors"] or summary["integrity_alarms"]:
                    log.warning("held sync row %s %s could not be applied: %s", held.model_label, held.row_uuid,
                                (summary["errors"] or summary["integrity_alarms"])[0])
        out["released"] += pass_released
        out["still_held"] = still_held
        if pass_released == 0:
            break
    return out


def _release_on_pull(owner) -> None:
    release_held(owner)


hooks.register_pull_replay(_release_on_pull)


def apply_batch(changes: list[dict], *, default_user=None, pushed_through=None, replica=None) -> dict:
    """Apply one batch from ``GET /api/sync/v1/changes`` (see the module docstring)."""
    summary = {APPLIED: 0, SKIPPED: 0, "held": 0, "bookkeeping": 0, "integrity_alarms": [], "errors": []}
    users = _Users(default_user, replica)
    upserts, deletes = [], []
    for change in changes:
        model = rows.model_for_table(str(change.get("table") or ""))
        if model is None:
            summary[SKIPPED] += 1
            continue
        (deletes if change.get("op") == "D" else upserts).append((model, change))
    upserts.sort(key=lambda mc: upsert_order(*mc))
    deletes.sort(key=lambda mc: (-rows.dependency_rank(mc[0]), -(mc[1].get("seq") or 0)))
    users.removed = {(model._meta.db_table, uuid_mod.UUID(str(change["uuid"]))) for model, change in deletes}
    with suppress_change_capture():
        with connection.cursor() as cur:
            cur.execute("SET CONSTRAINTS ALL DEFERRED")
        waiting: list = []
        for model, change in upserts:
            _run(summary, _upsert, model, change, users, pushed_through, waiting)
        for model, change, exc in _retry_waiting(summary, waiting, users, pushed_through):
            _hold(model, change, exc, replica)
            summary["held"] += 1
        for model, change in deletes:
            _run(summary, _pulled_delete, model, change, users, pushed_through)
    # Rows held on an earlier page or pull whose parent this batch brought.
    summary[APPLIED] += release_held(default_user)["released"]
    return summary
