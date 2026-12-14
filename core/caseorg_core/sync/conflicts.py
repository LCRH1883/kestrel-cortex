"""Sync conflicts on the hub (S4): describe them for Settings → Sync and resolve them.

A conflict is recorded by ``push.receive`` when a desktop pushes an edit or delete of a row the hub changed
after that desktop's last pull. The hub kept its row. Staff then choose:

- ``keep_server``: nothing changes; the desktop already receives the server's row on its next pull.
- ``apply_desktop``: the desktop's values (or its delete) are written to the hub's row as an ordinary hub
  change, so every desktop, the one that pushed included, receives the result on its next pull. The
  hub's rules (case policy, sealing, privilege) are checked again first.
"""

from __future__ import annotations

from django.db import transaction
from django.db.models.deletion import Collector
from django.utils import timezone

from . import applier, hooks, registry, rows
from .export_scope import ExportScope
from .identity import pk_for_uuid
from .models import SyncConflict, SyncIdentity

CHOICES = (SyncConflict.Status.KEEP_SERVER, SyncConflict.Status.APPLY_DESKTOP)


class CannotResolve(Exception):
    """The conflict cannot be resolved that way; the message is plain language."""


def describe(c: SyncConflict) -> dict:
    model = rows.model_for_table(c.table_name)
    return {
        "id": c.pk,
        "model": c.model_label,
        "model_name": str(model._meta.verbose_name).capitalize() if model else c.model_label,
        "table": c.table_name,
        "row_uuid": str(c.row_uuid),
        "proceeding_uuid": str(c.proceeding_uuid) if c.proceeding_uuid else None,
        "device": c.device.name if c.device else None,
        "op": c.op,
        "changed_fields": list(c.changed_fields or []),
        "server_fields": c.server_fields,
        "desktop_fields": c.desktop_fields,
        "status": c.status,
        "created_at": c.created_at,
        "resolved_at": c.resolved_at,
        "resolved_by": c.resolved_by.get_username() if c.resolved_by else None,
    }


def _check_no_protected_cascade(model, pk) -> None:
    obj = model._base_manager.get(pk=pk)
    collector = Collector(using="default")
    collector.collect([obj])
    for child_model, child_objs in collector.data.items():
        if registry.classify(child_model) not in (registry.IMMUTABLE, registry.SAFETY):
            continue
        for child in child_objs:
            if child_model is model and child.pk == pk:
                continue
            raise CannotResolve("Deleting this item would remove protected records on the server.")


def _apply_desktop(c: SyncConflict, user) -> None:
    model = rows.model_for_table(c.table_name)
    if model is None:
        raise CannotResolve("This kind of record no longer syncs.")
    handler = hooks.snapshot_handler(model)
    if handler and handler.requires_snapshot(c.desktop_fields or {}):
        # Conflict records hold only fields. Applying them alone would freeze a partial copy.
        raise CannotResolve("This version needs its complete contents. Keep the server copy and review the original.")
    pk = pk_for_uuid(model, c.row_uuid)
    scope_user = c.device.user if c.device else user
    if pk is None:
        if c.op == "U" and not c.server_fields and c.desktop_fields:
            try:
                values = applier._decode(model, c.desktop_fields, applier._Users(user))
            except applier.Skip as exc:
                raise CannotResolve(f"The desktop version points at something not on the server ({exc}).") from None
            SyncIdentity.objects.filter(table_name=model._meta.db_table, uuid=c.row_uuid,
                                        deleted_at__isnull=False).delete()
            applier._insert(model, values, c.row_uuid)
            new_pk = pk_for_uuid(model, c.row_uuid)
            if new_pk is None or new_pk not in ExportScope(scope_user).allowed(model, {new_pk}):
                raise CannotResolve("The desktop version would restore this item somewhere it may not sync.")
            return
        raise CannotResolve("The item no longer exists on the server.")
    if pk not in ExportScope(scope_user).allowed(model, {pk}):
        raise CannotResolve("This item is now held back on the server (its case, sealing or privilege rules).")
    if c.op == "D":
        _check_no_protected_cascade(model, pk)
        model._base_manager.filter(pk=pk).delete()
        return
    try:
        values = applier._decode(model, c.desktop_fields or {}, applier._Users(user))
    except applier.Skip as exc:
        raise CannotResolve(f"The desktop version points at something not on the server ({exc}).") from None
    current = model._base_manager.filter(pk=pk).values(*values).first() or {}
    personal = registry.personal_field(model)
    if personal:
        values.pop(model._meta.get_field(personal).attname, None)  # still the same person's row
    values = registry.keep_tombstone(model, current, values)
    changed = {k: v for k, v in values.items() if current.get(k) != v}
    if changed:
        model._base_manager.filter(pk=pk).update(**changed)
    if pk not in ExportScope(scope_user).allowed(model, {pk}):
        raise CannotResolve("The desktop version would move this item somewhere it may not sync.")


def resolve(conflict_id: int, choice: str, user) -> SyncConflict:
    """Resolve one pending conflict. Raises SyncConflict.DoesNotExist or CannotResolve."""
    if choice not in CHOICES:
        raise CannotResolve("choice must be keep_server or apply_desktop.")
    with transaction.atomic():
        c = SyncConflict.objects.select_for_update(of=("self",)).select_related("device__user").get(pk=conflict_id)
        if c.status != SyncConflict.Status.PENDING:
            raise CannotResolve("This conflict was already resolved.")
        if choice == SyncConflict.Status.APPLY_DESKTOP:
            _apply_desktop(c, user)
        c.status = choice
        c.resolved_at = timezone.now()
        c.resolved_by = user
        c.save(update_fields=["status", "resolved_at", "resolved_by"])
    return c
