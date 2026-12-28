"""Using the desktop's version of a sync conflict on the server, and why that is sometimes not possible.

``conflicts.describe`` asks ``apply_problem`` before offering the choice; ``apply_shown`` asks it again, checks that
the server's row is still the one the person was shown, and writes the desktop's values as an ordinary server change.
"""

from __future__ import annotations

from contextlib import contextmanager

from django.db import DatabaseError, transaction
from django.db.models.deletion import Collector, ProtectedError, RestrictedError

from . import applier, conflict_choices, hooks, registry, rows
from .export_scope import ExportScope
from .identity import pk_for_uuid
from .models import SyncConflict, SyncIdentity

NEEDS_CONTENTS = "This version needs its complete contents. Keep the server copy and review the original."
NOT_ONE_AT_A_TIME = ("A review cannot be restored one record at a time. "
                     "Keep the server copy and review the decision in its original workspace.")
HELD_BACK = "This item is now held back on the server (its case, sealing or privilege rules)."
PROTECTED = "Deleting this item would remove protected records on the server."


class CannotResolve(Exception):
    """The conflict cannot be resolved that way; the message is plain language."""


class Changed(CannotResolve):
    """One of the two copies is no longer the one the person was shown."""

    def __init__(self):
        super().__init__("One of the copies changed. Look again, then choose.")


def apply_problem(c: SyncConflict, model, live, user, targets=()) -> str | None:
    """Why the desktop's version (or its delete) cannot be used, or None. ``_apply_desktop`` checks again."""
    if model is None:
        return "This kind of record no longer syncs."
    handler = hooks.snapshot_handler(model)
    if handler and live is not None and handler.requires_snapshot(conflict_choices.live_fields(live)):
        return "The server's copy is frozen and never changes."
    if handler and handler.requires_snapshot(c.desktop_fields or {}):
        return NEEDS_CONTENTS
    missing = next((t for t in targets if t["state"] != "present"), None)
    if missing:
        return f"The {missing['record']} it belongs to is not on the server."
    if live is None:
        if c.op == "D":
            return "The server has deleted it too."
        return NOT_ONE_AT_A_TIME if hooks.push_comparison(model) else None
    scope_user = c.device.user if c.device else user
    if live.pk not in ExportScope(scope_user).allowed(model, {live.pk}):
        return HELD_BACK
    if c.op == "D":
        try:
            _check_no_protected_cascade(model, live.pk)
        except CannotResolve as exc:
            return str(exc)
    return None


def _check_no_protected_cascade(model, pk) -> None:
    obj = model._base_manager.get(pk=pk)
    collector = Collector(using="default")
    try:
        collector.collect([obj])
    except (ProtectedError, RestrictedError):
        raise CannotResolve("Other records on the server still use this item.") from None
    for child_model, child_objs in collector.data.items():
        if registry.classify(child_model) not in (registry.IMMUTABLE, registry.SAFETY):
            continue
        for child in child_objs:
            if child_model is model and child.pk == pk:
                continue
            raise CannotResolve(PROTECTED)


def _apply_desktop(c: SyncConflict, user, fields: dict | None = None) -> None:
    """Write the desktop's values, or only ``fields`` of them, over the server's row."""
    model = rows.model_for_table(c.table_name)
    if model is None:
        raise CannotResolve("This kind of record no longer syncs.")
    handler = hooks.snapshot_handler(model)
    if handler and handler.requires_snapshot(c.desktop_fields or {}):
        # Conflict records hold only fields. Applying them alone would freeze a partial copy.
        raise CannotResolve(NEEDS_CONTENTS)
    pk = pk_for_uuid(model, c.row_uuid)
    scope_user = c.device.user if c.device else user
    if pk is None:
        if hooks.push_comparison(model):
            # A reviewed record arrives only with the rest of its review.
            raise CannotResolve(NOT_ONE_AT_A_TIME)
        if c.op == "U" and c.desktop_fields:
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
        raise CannotResolve(HELD_BACK)
    comparison = hooks.push_comparison(model)
    if comparison:
        current = model._base_manager.order_by().select_for_update(of=("self",)).filter(pk=pk).values().first() or {}
        if comparison.protected(current):
            raise CannotResolve("A completed review cannot be replaced one record at a time. "
                                "Keep the server copy and review the decision in its original workspace.")
    if c.op == "D":
        _check_no_protected_cascade(model, pk)
        model._base_manager.filter(pk=pk).delete()
        return
    try:
        values = applier._decode(model, (c.desktop_fields if fields is None else fields) or {}, applier._Users(user))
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


def locked_as_shown(c: SyncConflict, model, shown_token) -> tuple:
    """(the server's row locked, its fields) when both copies are still the ones the person was shown (``describe``).
    Without a token the row must still be the one stored with the conflict."""
    if model is None:
        raise CannotResolve("This kind of record no longer syncs.")
    pk = pk_for_uuid(model, c.row_uuid)
    live = (model._base_manager.order_by().select_for_update(of=("self",)).filter(pk=pk).first()
            if pk is not None else None)
    now = conflict_choices.live_fields(live)
    if shown_token is not None:
        unchanged = shown_token == conflict_choices.shown_token(model, now, c.desktop_fields)
    else:
        unchanged = conflict_choices.same_row(model, c.server_fields or {}, now)
    if not unchanged:
        raise Changed()
    return live, now


@contextmanager
def plain_refusal():
    """All or nothing, and a database rule that says no becomes a plain sentence."""
    try:
        with transaction.atomic():
            yield
    except (ProtectedError, RestrictedError, DatabaseError):
        raise CannotResolve("The server does not allow this record to change that way. "
                            "Keep the server version.") from None


def check_scope(c: SyncConflict, user, model, pk) -> None:
    if pk not in ExportScope(c.device.user if c.device else user).allowed(model, {pk}):
        raise CannotResolve("The desktop version would put this item somewhere it may not sync.")


def write(c: SyncConflict, user, fields: dict | None = None) -> None:
    with plain_refusal():
        _apply_desktop(c, user, fields)


def apply_shown(c: SyncConflict, user, shown_token, targets) -> None:
    """Use the desktop's version, only over the server's row the person was shown."""
    model = rows.model_for_table(c.table_name)
    live, now = locked_as_shown(c, model, shown_token)
    problem = apply_problem(c, model, live, user, targets)
    if problem:
        raise CannotResolve(problem)
    write(c, user)
    c.server_fields = now  # what was replaced, as shown
