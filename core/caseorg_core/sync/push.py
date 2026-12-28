"""Hub side of a desktop's push (S4): check and apply the changes one desktop made offline.

``receive(device, changes, last_pulled_cursor)`` returns
``{"applied", "skipped", "bookkeeping", "conflicts", "integrity_alarms", "errors", "latest_cursor"}``.

Every change is checked here, on the server, never only in the desktop's UI:

- Only synced models (``registry.IDENTITY_CLASSES``) are accepted; ``local``, ``rebuilt`` and unknown
  tables are skipped.
- A ``documents.Blob`` row is accepted only when its file is already in this vault (upload it first).
- Every other row must be one this hub would itself send to the device (``ExportScope``): not in a
  ``keep_local_only`` case, not in a sealed item or copy, and not privileged unless its case allows
  privileged sync. An existing row is judged before the change (so a row held back on the hub cannot be
  changed or deleted from a desktop) and every written row after the whole batch (so a new item is judged
  with the case links that came with it). A batch whose result breaks the rules is rolled back and
  re-applied without the refused rows, until nothing more is refused.

How rows merge, by sync class:

- ``immutable``: never overwritten or deleted. The same content (or the same thing adopted by its
  natural key) is applied; different content is an integrity alarm and nothing is written.
- ``safety``: merged so the stricter state wins, except a restriction lifted by staff (``safety_merge``); never deleted.
- ``mutable`` / ``derived_kept``: a new row is inserted with the desktop's sync uuid. An edit or delete of
  an existing row is applied, unless the hub changed that row after the desktop's ``last_pulled_cursor``
  (a change from another replica) and the values differ. Then the hub keeps its row and a
  ``SyncConflict`` holds both versions for staff to resolve (Settings → Sync). Models in ``field_merge`` never
  conflict: both copies are merged, and when the merged row differs from what the desktop sent, it is queued
  for that desktop too, so it learns what the hub knew.
- A row removed on the desktop and made again there (``registry.PULL_ONLY_NATURAL_KEYS``, rule ``None``) arrives with
  both changes in one push. The removal comes first: the hub's row takes the new row's sync uuid (``_Change._replace``)
  rather than being matched and then removed. What refers to it on the hub stays as it is.
- A person's row (``registry.PERSONAL_FIELDS``) is always written as the device's paired user's, and a desktop
  cannot change anyone else's (the export scope holds it back). A row deleted by its tombstone
  (``registry.TOMBSTONE_FIELDS``) is never brought back by an edit, and setting the tombstone is never a conflict.

Rows written here are captured into the hub's outbox as coming from the device
(``identity.tag_change_origin``), so other desktops receive them and the pushing desktop does not.
"""

from __future__ import annotations

import os
import uuid as uuid_mod

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection, transaction
from django.db.models.deletion import Collector
from django.utils import timezone

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import vault
from caseorg_core.documents.models import Blob
from caseorg_core.platform import files

from . import aliases, applier, compat, field_merge, give_way, hooks, registry, rows, serializer
from .export_scope import CONTROL_MODELS, ExportScope, owner_paths
from .identity import pk_for_uuid, tag_change_origin, uuid_for_pk
from .models import SyncChange, SyncConflict, SyncDevice, SyncIdentity

MAX_CHANGES = 500
MAX_ROUNDS = 20
APPLIED, SKIPPED, CONFLICT = "applied", "skipped", "conflict"
PUSHABLE = frozenset({registry.IMMUTABLE, registry.MUTABLE, registry.SAFETY, registry.DERIVED_KEPT})
CONFLICT_CLASSES = frozenset({registry.MUTABLE, registry.DERIVED_KEPT})
BLOB = "documents.Blob"
EVIDENCE_LINK = "documents.EvidenceLink"
HELD_BACK = "This item is held back on the server (its case, sealing or privilege rules)."


class Refused(Exception):
    """The hub's rules do not allow this change from a desktop."""


class _Retry(Exception):
    def __init__(self, refused: dict):
        super().__init__("retry")
        self.refused = refused


# --------------------------------------------------------------------------- checks


def _model(change: dict):
    model = rows.model_for_table(str(change.get("table") or ""))
    if model is None or registry.classify(model) not in PUSHABLE:
        return None
    return model


def _row_uuid(change: dict) -> uuid_mod.UUID:
    try:
        return uuid_mod.UUID(str(change.get("uuid")))
    except (TypeError, ValueError):
        raise Refused("The change has no valid sync id.") from None


def _uuid_or_none(change: dict) -> uuid_mod.UUID | None:
    try:
        return _row_uuid(change)
    except Refused:
        return None  # refused, with its reason, when its turn comes


def _scope_allows(scope: ExportScope, model, pk) -> bool:
    if model._meta.label == BLOB:
        return True  # judged by its file (below); the rows using it carry the case and item rules
    return pk in scope.allowed(model, {pk})


def _blob_file_present(fields: dict) -> bool:
    sha = fields.get("sha256")
    if not isinstance(sha, str) or len(sha) != 64:
        return False
    # Files enter the vault only through verified, write-once commits (S2 upload).
    from . import blobs as sync_blobs

    rel = sync_blobs.safe_relative_path(fields.get("relative_path"), sha) or vault.blob_relative_path(sha)
    target = settings.VAULT_DIR / rel
    if target.exists():
        return True
    # S2 uploads land in the inbox or another case's verified vault path; materialize a verified copy
    # at this case's path before the pushed Blob row is applied.
    candidates = [
        settings.VAULT_DIR / vault.blob_relative_path(sha),
        settings.VAULT_DIR / vault.legacy_blob_relative_path(sha),
    ]
    for existing in Blob.objects.filter(sha256=sha):
        try:
            candidates.append(existing.path)
        except Exception:  # noqa: BLE001 - offline external drive
            continue
    for src in candidates:
        if not src.exists() or src == target:
            continue
        if vault.sha256_of(src) != sha:
            continue
        tmp = vault.tmp_dir() / f"sync-push-{uuid_mod.uuid4().hex}.part"
        try:
            with open(src, "rb") as fin, open(tmp, "wb") as fout:
                while chunk := fin.read(vault.CHUNK):
                    fout.write(chunk)
                fout.flush()
                os.fsync(fout.fileno())
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.exists():
                files.store(tmp, target)
        finally:
            tmp.unlink(missing_ok=True)
        return target.exists()
    return False


def _proceeding_uuid(model, pk) -> uuid_mod.UUID | None:
    """The sync uuid of the (first) case this row belongs to, for showing a conflict in context."""
    case_paths, _ = owner_paths(model)
    for lookup in case_paths:
        found = model._base_manager.filter(pk=pk).values_list(lookup, flat=True).first()
        if found is not None:
            return uuid_for_pk(Proceeding, found)
    return None


def concurrent_hub_edit(model, row_uuid, device: SyncDevice, last_pulled_cursor: int) -> bool:
    """Did another replica (or the hub itself) change this row after the device's last pull?"""
    return (SyncChange.objects.filter(table_name=model._meta.db_table, row_uuid=row_uuid,
                                      seq__gt=last_pulled_cursor)
            .exclude(origin_replica=device.replica_uuid).exists())


def _meaningful(model, attnames) -> list[str]:
    """Field names whose difference matters (timestamps the database sets on every save do not)."""
    out = []
    for f in rows.synced_fields(model):
        if f.attname in attnames and not getattr(f, "auto_now", False):
            out.append(f.name)
    return out


def _meaningful_attnames(model, attnames) -> list[str]:
    return [f.attname for f in rows.synced_fields(model) if f.attname in attnames and not getattr(f, "auto_now", False)]


# --------------------------------------------------------------------------- conflicts


def _record_conflict(model, pk, row_uuid, device, op: str, incoming: dict, changed: list[str]) -> SyncConflict:
    if pk is not None:
        obj = model._base_manager.get(pk=pk)
        server = rows.encode_row(obj, rows.UuidCache())
        # Compare both descriptions from the same end of a pair. Otherwise "A supports B"
        # and "B supports A" would both show up as "supports" in conflict review.
        if (model._meta.label == EVIDENCE_LINK and "relationship" in incoming
                and incoming.get("first") == server["second"] and incoming.get("second") == server["first"]):
            incoming = {**incoming, "first": server["first"], "second": server["second"],
                        "relationship": model.inverse(incoming["relationship"])}
        proc_uuid = _proceeding_uuid(model, pk)
    else:
        server = {}
        raw_proc = incoming.get("proceeding") if isinstance(incoming, dict) else None
        try:
            proc_uuid = uuid_mod.UUID(str(raw_proc)) if raw_proc else None
        except (TypeError, ValueError):
            proc_uuid = None
    conflict = SyncConflict.objects.filter(table_name=model._meta.db_table, row_uuid=row_uuid, device=device,
                                           status=SyncConflict.Status.PENDING).first() or SyncConflict(
        table_name=model._meta.db_table, model_label=model._meta.label, row_uuid=row_uuid, device=device)
    conflict.op = op
    conflict.proceeding_uuid = proc_uuid
    conflict.server_fields = server
    conflict.desktop_fields = incoming if op == "U" else {}
    conflict.changed_fields = changed
    conflict.save()
    return conflict


def _check_delete_cascade(model, pk, scope: ExportScope, device: SyncDevice, cursor: int) -> str | None:
    """Inspect rows that deleting ``model(pk)`` would cascade-delete on the hub.

    Raises Refused if any cascaded row is protected (immutable/safety) or held back by ExportScope.
    Returns the conflicting child's model label if a cascaded mutable row was concurrently edited on the hub,
    or None when the delete is safe to run.
    """
    obj = model._base_manager.get(pk=pk)
    collector = Collector(using="default")
    collector.collect([obj])
    for child_model, child_objs in collector.data.items():
        child_cls = registry.classify(child_model)
        for child in child_objs:
            if child_model is model and child.pk == pk:
                continue
            if child_cls in (registry.IMMUTABLE, registry.SAFETY):
                raise Refused("Deleting this item would remove protected records on the server.")
            if child_cls in CONFLICT_CLASSES:
                if not _scope_allows(scope, child_model, child.pk):
                    raise Refused("Deleting this item would remove held-back records on the server.")
                child_uuid = uuid_for_pk(child_model, child.pk)
                if child_uuid is not None and concurrent_hub_edit(child_model, child_uuid, device, cursor):
                    return child_model._meta.label
    return None


def _held_reference(device: SyncDevice, model, change: dict) -> list[str]:
    """Required references this hub deleted (a tombstone), or holds in a pending conflict from ``device``."""
    fields = change.get("fields") or {}
    held = []
    for field in rows.synced_fields(model):
        value = fields.get(field.name)
        if not field.is_relation or value is None or rows.is_user_model(field.related_model):
            continue
        try:
            uid = uuid_mod.UUID(str(value))
        except ValueError:
            continue
        table = field.related_model._meta.db_table
        if pk_for_uuid(field.related_model, uid) is not None:
            continue
        if (SyncIdentity.objects.filter(table_name=table, uuid=uid, deleted_at__isnull=False).exists()
                or SyncConflict.objects.filter(table_name=table, row_uuid=uid, device=device,
                                               status=SyncConflict.Status.PENDING).exists()):
            held.append(field.name)
    return held


def _competing(device: SyncDevice, model, change: dict, changed: list[str]) -> SyncConflict:
    """Record a pushed change that competes with the hub's state; a repeated push updates the same record."""
    row_uuid = _row_uuid(change)
    pk = pk_for_uuid(model, row_uuid)
    return _record_conflict(model, pk, row_uuid, device, "U", change.get("fields") or {}, sorted(changed))


def conflict_summary(c: SyncConflict) -> dict:
    return {"id": c.pk, "model": c.model_label, "uuid": str(c.row_uuid), "op": c.op,
            "changed_fields": list(c.changed_fields or [])}


# --------------------------------------------------------------------------- one change


class _Change:
    def __init__(self, device, users, last_pulled_cursor, removed=frozenset()):
        self.device, self.users = device, users
        self.removed = removed  # (table, uuid) of every row this push removes
        self.scope = ExportScope(device.user)  # fresh per change: earlier changes in the batch may seal or tag
        self.cursor = last_pulled_cursor
        self.conflict: SyncConflict | None = None
        self.twin = False  # the change is a pushed twin applied to the hub's row (registry.PULL_ONLY_NATURAL_KEYS)

    def _link_target(self, model, change, pk, row_uuid):
        """Independent creations of one pair must go through the hub row's scope and conflict checks."""
        fields = change.get("fields") or {}
        if pk is None:
            # Decode the actual endpoints in local order. A supplied natural key
            # must never re-key another pair or skip a concurrent edit check.
            values = applier._decode(model, fields, self.users)
            pair = {name: values[name] for name in ("proceeding_id", "first_id", "second_id")}
            pk = model._base_manager.select_for_update().filter(**pair).values_list("pk", flat=True).first()
            if pk is None:
                return pk, row_uuid, {**change, "natural_key": None}
            row_uuid = uuid_for_pk(model, pk)
            if row_uuid is None:
                raise Refused("The evidence link has no sync identity.")
        # The creation time belongs to the existing row, including after conflict resolution.
        fields = {name: value for name, value in fields.items() if name != "created_at"}
        return pk, row_uuid, {**change, "uuid": str(row_uuid), "fields": fields, "natural_key": None}

    def _hub_twin(self, model, change: dict, row_uuid):
        """registry.PULL_ONLY_NATURAL_KEYS: the hub's row is never re-keyed. (pk, uuid, change) to go on with: a plain
        insert when the key matches nothing, else an edit of the hub's row (or Refused, by the model's rule)."""
        plain = {**change, "natural_key": None}
        twin = applier.natural_twin(model, change.get("natural_key"), self.users)
        if twin is None:
            return None, row_uuid, plain
        if not _scope_allows(self.scope, model, twin):
            raise Refused(HELD_BACK)  # the same answer as for any held-back row: its existence is not told
        hub_uuid = uuid_for_pk(model, twin)
        if hub_uuid is None:
            raise Refused("This record has no sync identity on the server.")
        noun = registry.PULL_ONLY_NATURAL_KEYS[model._meta.label]
        if noun is not None:
            raise Refused(f"The server already has {noun}. "
                          "This computer takes the server's copy when it receives changes; the next sync finishes.")
        if (model._meta.db_table, hub_uuid) in self.removed and not (
                hooks.push_comparison(model) or hooks.snapshot_handler(model)):
            return self._replace(model, twin, hub_uuid, row_uuid, plain)
        if give_way.was_moved(model, twin):
            return None, row_uuid, plain  # both stay: the moved row goes back (applier._upsert)
        self.twin = True
        aliases.remember_twin(model, row_uuid, hub_uuid, self.device.replica_uuid)
        # The creation time belongs to the hub's row, as for an evidence link.
        fields = {name: value for name, value in (change.get("fields") or {}).items() if name != "created_at"}
        return twin, hub_uuid, {**plain, "uuid": str(hub_uuid), "fields": fields}

    def _replace(self, model, pk, old_uuid, new_uuid, change: dict):
        """The desktop removed the row ``old_uuid`` and made it again as ``new_uuid``: the hub's row becomes the new one.
        Removing it first would fail where something still refers to it, or take that along. Other desktops match the
        new uuid to their row by its key, and then find nothing left to remove."""
        table = model._meta.db_table
        # Changed here meanwhile: any difference is a conflict, and the desktop is sent the hub's values too.
        self.twin = concurrent_hub_edit(model, old_uuid, self.device, self.cursor)
        SyncIdentity.objects.filter(table_name=table, uuid=old_uuid, deleted_at__isnull=True).update(uuid=new_uuid)
        SyncIdentity.objects.create(table_name=table, row_pk=str(pk), uuid=old_uuid, deleted_at=timezone.now(),
                                    origin_replica=self.device.replica_uuid)
        # One row, one uuid: what was logged or is still to be resolved about it goes on under the new one.
        SyncChange.objects.filter(table_name=table, row_uuid=old_uuid).update(row_uuid=new_uuid)
        SyncConflict.objects.filter(table_name=table, row_uuid=old_uuid, status=SyncConflict.Status.PENDING).update(
            row_uuid=new_uuid)
        for uid, op in ((new_uuid, SyncChange.Op.UPDATE), (old_uuid, SyncChange.Op.DELETE)):
            SyncChange.objects.create(
                table_name=table, row_pk=str(pk), row_uuid=uid, op=op,
                origin_replica=None if self.twin and uid == new_uuid else self.device.replica_uuid)
        if self.twin:
            change = {**change, "fields": {k: v for k, v in (change.get("fields") or {}).items() if k != "created_at"}}
        return pk, new_uuid, change

    def _stay_put(self, model, pk, row_uuid, change: dict) -> dict:
        """A merge on the desktop moved this row to a record that has its own here: the row stays where it is, and the
        desktop is told (``give_way``)."""
        fields = change.get("fields") or {}
        if pk is None or not give_way.registered(model):
            return change
        taken = give_way.place_taken(model, pk, applier._decode(model, fields, self.users))
        if taken is None:
            return change
        SyncChange.objects.create(table_name=model._meta.db_table, row_pk=str(pk), row_uuid=row_uuid,
                                  op=SyncChange.Op.UPDATE, origin_replica=None)
        return {**change, "fields": {k: v for k, v in fields.items() if model._meta.get_field(k).attname != taken}}

    def _as_device_user(self, model, change: dict) -> dict:
        """A person's row pushed by a desktop belongs to the device's paired user (registry.PERSONAL_FIELDS)."""
        owner = registry.personal_field(model)
        if not owner or change.get("op") == "D":
            return change
        me = {"username": self.device.user.get_username()}
        out = {**change, "fields": {**(change.get("fields") or {}), owner: me}}
        if isinstance(change.get("natural_key"), dict):
            out["natural_key"] = {**change["natural_key"], f"{owner}_user": me["username"]}
        return out

    def _tombstones(self, model, pk, fields: dict) -> tuple[bool, bool]:
        """(the hub's row is deleted, the incoming change deletes it) for registry.TOMBSTONE_FIELDS."""
        name = registry.TOMBSTONE_FIELDS.get(model._meta.label)
        if name is None:
            return False, False
        attname = model._meta.get_field(name).attname
        held = pk is not None and model._base_manager.filter(pk=pk, **{f"{attname}__isnull": False}).exists()
        return held, fields.get(name) is not None

    def _earlier_deletion(self, model, pk, fields: dict) -> bool:
        """Both copies deleted the row and the desktop's deletion came first: its row wins (registry.keep_tombstone)."""
        field = model._meta.get_field(registry.TOMBSTONE_FIELDS[model._meta.label])
        incoming = rows.decode_value(field, fields.get(field.name))
        return model._base_manager.filter(pk=pk, **{f"{field.attname}__gt": incoming}).exists()

    def run(self, model, change: dict) -> tuple[str, object | None]:
        """(outcome, pk written or None). Raises Refused, applier.Skip or applier.Alarm."""
        cls = registry.classify(model)
        row_uuid = _row_uuid(change)
        op = "D" if change.get("op") == "D" else "U"
        pk = pk_for_uuid(model, row_uuid)
        change = self._as_device_user(model, change)
        if (op == "U" and pk is None
                and SyncIdentity.objects.filter(uuid=row_uuid, table_name=model._meta.db_table).exists()):
            if cls in CONFLICT_CLASSES:
                fields = change.get("fields") or {}
                self.conflict = _record_conflict(model, None, row_uuid, self.device, "U", fields, sorted(fields.keys()))
                return CONFLICT, None
            raise Refused("This item was deleted on the server.")
        if op == "U" and model._meta.label == EVIDENCE_LINK:
            pk, row_uuid, change = self._link_target(model, change, pk, row_uuid)
        if op == "U" and pk is None and model._meta.label in registry.PULL_ONLY_NATURAL_KEYS:
            pk, row_uuid, change = self._hub_twin(model, change, row_uuid)
        if pk is not None and not _scope_allows(self.scope, model, pk):
            raise Refused(HELD_BACK)
        if op == "U":
            change = self._stay_put(model, pk, row_uuid, change)
        comparison = hooks.push_comparison(model)
        protected = False
        if comparison and pk is not None:
            # Serialize with a simultaneous local decision, including on partial pushes.
            current = model._base_manager.order_by().select_for_update(of=("self",)).filter(pk=pk).values().first() or {}
            protected = comparison.protected(current)
        if op == "D":
            if pk is None or cls not in CONFLICT_CLASSES:
                return SKIPPED, None
            if protected or concurrent_hub_edit(model, row_uuid, self.device, self.cursor):
                self.conflict = _record_conflict(model, pk, row_uuid, self.device, "D", {}, [])
                return CONFLICT, None
            cascade_conflict = _check_delete_cascade(model, pk, self.scope, self.device, self.cursor)
            if cascade_conflict is not None:
                self.conflict = _record_conflict(model, pk, row_uuid, self.device, "D", {}, [f"cascade:{cascade_conflict}"])
                return CONFLICT, None
            return applier._delete(model, change, self.users), None
        fields = change.get("fields") or {}
        if model._meta.label == BLOB and not _blob_file_present(fields):
            raise Refused("The file has not been uploaded to the server yet; upload files before their rows.")
        deleted_here, deleting = self._tombstones(model, pk, fields)
        if deleted_here and not (deleting and self._earlier_deletion(model, pk, fields)):
            # Deleted stays deleted: the desktop receives the deletion on its next pull.
            return SKIPPED, None
        merging = field_merge.merges(model._meta.label)
        if pk is not None and cls in CONFLICT_CLASSES and not deleting and not merging:  # a deletion wins over a concurrent edit
            values = applier._decode(model, fields, self.users)
            if not comparison:
                current = model._base_manager.filter(pk=pk).values(*values).first() or {}
            differs = [k for k in values if current.get(k) != values[k]]
            changed = _meaningful(model, differs)
            if protected:
                changed = comparison.compare(current, values, changed)
            changed, advance = hooks.reconcile_push(
                model, current, values, changed,
                matched=self.twin or isinstance(change, aliases.MatchedChange),
            )
            if not changed:
                return APPLIED, pk  # the hub already holds these values
            # A twin never saw the hub's row, so any difference is concurrent, even when the device's cursor is past
            # the row (it was held back from the device until a case policy changed).
            if protected or (not advance and (
                    self.twin or concurrent_hub_edit(model, row_uuid, self.device, self.cursor))):
                self.conflict = _record_conflict(model, pk, row_uuid, self.device, "U", fields, changed)
                return CONFLICT, None
        sent = applier._decode(model, fields, self.users) if merging and pk is not None else None
        outcome = applier._upsert(model, change, self.users, policy=self.scope)
        new_pk = pk_for_uuid(model, row_uuid)
        if pk is None and new_pk is not None:
            self._record_adoption(model, new_pk, row_uuid)
        if sent is not None and new_pk is not None:
            self._return_merge(model, new_pk, row_uuid, sent)
        return outcome, new_pk

    def _return_merge(self, model, pk, row_uuid, sent: dict) -> None:
        """A merged row (``field_merge``) that now holds more than the desktop sent goes back to that desktop too:
        the trigger records the write as the desktop's own, which it never pulls."""
        owner = registry.personal_field(model)
        skip = {model._meta.get_field(owner).attname} if owner else set()
        names = [k for k in sent if k not in skip]
        merged = model._base_manager.filter(pk=pk).values(*names).first() or {}
        if any(merged.get(k) != sent[k] for k in _meaningful_attnames(model, names)):
            SyncChange.objects.create(table_name=model._meta.db_table, row_pk=str(pk), row_uuid=row_uuid,
                                      op=SyncChange.Op.UPDATE, origin_replica=None)

    def _record_adoption(self, model, pk, row_uuid) -> None:
        """An existing hub row adopted by its natural key only changed its sync uuid, which no trigger sees:
        record the change so other desktops learn the row under its new uuid."""
        table = model._meta.db_table
        if not SyncChange.objects.filter(table_name=table, row_uuid=row_uuid).exists():
            SyncChange.objects.create(table_name=table, row_pk=str(pk), row_uuid=row_uuid,
                                      op=SyncChange.Op.UPDATE, origin_replica=self.device.replica_uuid)


# --------------------------------------------------------------------------- the batch


def _where(model, change: dict) -> dict:
    return {"model": model._meta.label if model else None, "table": change.get("table"),
            "uuid": str(change.get("uuid")), "seq": change.get("seq")}


def _apply_round(device: SyncDevice, changes: list[dict], last_pulled_cursor: int, excluded: dict) -> tuple:
    summary = {APPLIED: 0, SKIPPED: 0, "bookkeeping": 0, "conflicts": [], "integrity_alarms": [], "errors": []}
    users = applier._Users(device.user, device.replica_uuid)
    upserts, deletes = [], []
    for index, change in enumerate(changes):
        model = _model(change) if isinstance(change, dict) else None
        if model is None:
            summary[SKIPPED] += 1
            summary["errors"].append({**_where(None, change if isinstance(change, dict) else {}),
                                      "detail": compat.LEGACY_RECORD_REFUSAL,
                                      "code": compat.RECORD_NOT_SYNCABLE})
            continue
        if index in excluded:
            summary[SKIPPED] += 1
            summary["errors"].append({**_where(model, change), "detail": excluded[index]})
            continue
        (deletes if change.get("op") == "D" else upserts).append((index, model, change))
    upserts.sort(key=lambda imc: applier.upsert_order(imc[1], imc[2]))
    deletes.sort(key=lambda imc: (-rows.dependency_rank(imc[1]), -(imc[2].get("seq") or 0)))

    removed = {(model._meta.db_table, uid) for _, model, change in deletes if (uid := _uuid_or_none(change))}

    written: list[tuple[int, object, object]] = []
    with connection.cursor() as cur:
        cur.execute("SET CONSTRAINTS ALL DEFERRED")
    for index, model, change in upserts + deletes:
        where = _where(model, change)
        step = _Change(device, users, last_pulled_cursor, removed)
        try:
            with transaction.atomic():
                translated = aliases.translate(model, change, step.scope, device.replica_uuid)
                outcome, pk = step.run(model, translated)
                aliases.remember(model, change, translated, device.replica_uuid)
        except applier.Alarm as exc:
            summary[SKIPPED] += 1
            summary["integrity_alarms"].append({**where, "fields": exc.fields, "detail": str(exc)})
            continue
        except applier.Conflict as exc:
            summary["conflicts"].append(conflict_summary(_competing(device, model, change, exc.fields)))
            continue
        except applier.Skip as exc:
            held = (_held_reference(device, model, change)
                    if isinstance(exc, applier.MissingReference) and change.get("op") != "D" else None)
            if held:
                # Offline work on a record the hub deleted meanwhile, or on one held in this device's pending
                # conflict: one conflict, never a refusal retried on every sync.
                summary["conflicts"].append(conflict_summary(_competing(device, model, change, held)))
                continue
            summary[SKIPPED] += 1
            if model._meta.label in CONTROL_MODELS and change.get("target_withheld") is True:
                continue  # the target was intentionally excluded and has never arrived here
            summary["errors"].append({**where, "detail": str(exc) or "A record it depends on is not on the server."})
            continue
        except Refused as exc:
            summary[SKIPPED] += 1
            summary["errors"].append({**where, "detail": str(exc)})
            continue
        except (DatabaseError, ValidationError, ValueError, TypeError, KeyError) as exc:
            summary[SKIPPED] += 1
            summary["errors"].append({**where, "detail": str(exc)[:300]})
            continue
        if outcome == CONFLICT:
            summary["conflicts"].append(conflict_summary(step.conflict))
            continue
        summary[outcome] += 1
        if outcome == APPLIED and applier.is_bookkeeping(change):
            summary["bookkeeping"] += 1
        if outcome == APPLIED and pk is not None and model._meta.label != BLOB:
            written.append((index, model, pk))
    return summary, written


def _refused_after(device: SyncDevice, written: list) -> dict:
    """{change index: reason} for written rows the hub's rules do not allow in the batch's final state."""
    scope = ExportScope(device.user)
    by_model: dict = {}
    for index, model, pk in written:
        by_model.setdefault(model, []).append((index, pk))
    refused = {}
    for model, entries in by_model.items():
        allowed = scope.allowed(model, {pk for _, pk in entries})
        for index, pk in entries:
            if pk not in allowed:
                refused[index] = HELD_BACK
    return refused


def receive(device: SyncDevice, changes: list[dict], last_pulled_cursor: int) -> dict:
    """Check and apply one push from ``device`` (see the module docstring)."""
    excluded: dict[int, str] = {}
    for _ in range(MAX_ROUNDS):
        try:
            with tag_change_origin(device.replica_uuid):
                summary, written = _apply_round(device, changes, last_pulled_cursor, excluded)
                refused = _refused_after(device, written)
                if refused:
                    raise _Retry(refused)
        except _Retry as retry:
            excluded.update(retry.refused)
            continue
        break
    else:
        raise Refused("The server could not apply these changes within its rules.")
    summary["latest_cursor"] = serializer.latest_cursor()
    return summary
