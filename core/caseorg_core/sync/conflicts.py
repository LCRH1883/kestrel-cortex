"""Sync conflicts on the hub (S4): describe them for Settings → Sync and resolve them.

A conflict is recorded by ``push.receive`` when a desktop pushes an edit or delete of a row the hub changed
after that desktop's last pull. The hub kept its row. Staff then choose:

- ``keep_server``: nothing changes; the desktop already receives the server's row on its next pull.
- ``apply_desktop``: the desktop's values (or its delete) are written to the hub's row as an ordinary hub
  change, so every desktop, the one that pushed included, receives the result on its next pull. The
  hub's rules (case policy, sealing, privilege) are checked again first.
- ``merge``: a mix of both versions, detail by detail (``conflict_merge``).
- ``keep_both``: the desktop's version becomes a second record, for kinds that allow it (``hooks.register_keep_both``).

``describe`` also reports a ``kind`` so Settings can explain each conflict in plain words and offer only the
choices that can work:

- ``deferred_delete`` (a desktop's own record, no device, op ``D``): the hub deleted a row that this computer's
  unsent work still uses. Only ``keep_server`` resolves it, once that work is gone (``blocking`` lists it).
- ``waiting_parent`` (no device, op ``U``, marker ``waits:``): a row pulled from the server whose required parent
  (``waiting_for``) has not reached this computer yet (``applier`` holds it). It has no choices: it is added by
  itself when the parent arrives, and shown so that a parent that never arrives is noticed.
- ``missing_target``: a pushed row refers to a record the hub deleted or holds in another pending conflict
  (``targets``). The desktop's change can be discarded; it can be used only once every target is back.
- ``deleted_on_server`` / ``deleted_on_desktop`` / ``edited_both``: the ordinary cases.
- A product's linked review (``linked_review``) carries its own ``kind`` when it has one.

``describe`` also returns ``choices``: each way out, whether it is possible and, when it is not, why
(``conflict_choices``). ``can_keep_server`` and ``can_apply_desktop`` say the same in short. A pushed edit is always
shown beside the server's row as it is now, with ``shown_token``; every choice that writes is refused (``Changed``)
when either copy is no longer the one shown.

Products may register a ``refresh`` callable (``register_refresh``) that records their own local conflicts
before the list is read, for example two separately created links a person must compare.
"""

from __future__ import annotations

import uuid as uuid_mod

from django.db import transaction
from django.db.models.deletion import Collector, ProtectedError, RestrictedError
from django.utils import timezone

from . import applier, conflict_choices, conflict_merge, hooks, rows
from .conflict_apply import CannotResolve, Changed, apply_problem, apply_shown  # noqa: F401 - raised to callers
from .export_scope import ExportScope
from .identity import pk_for_uuid
from .models import SyncConflict, SyncIdentity

PAIR_CHOICES = (SyncConflict.Status.KEEP_SERVER, SyncConflict.Status.APPLY_DESKTOP)
CHOICES = (*PAIR_CHOICES, SyncConflict.Status.MERGE, SyncConflict.Status.KEEP_BOTH)


ONLY_EDITED = "Only a record that was changed in two places can be merged or kept twice."
_REFRESH: list = []


def register_refresh(fn) -> None:
    """A product callable that records or closes its own local conflicts before Settings lists them."""
    if fn not in _REFRESH:
        _REFRESH.append(fn)


def refresh() -> None:
    for fn in _REFRESH:
        fn()


def is_deferred_delete(c: SyncConflict) -> bool:
    fields = c.changed_fields if isinstance(c.changed_fields, list) else []
    return (c.device_id is None and c.op == "D" and bool(fields)
            and all(isinstance(f, str) and f.startswith("depends:") for f in fields))


def is_waiting_parent(c: SyncConflict) -> bool:
    fields = c.changed_fields if isinstance(c.changed_fields, list) else []
    return (c.device_id is None and c.op == "U" and len(fields) == 1 and isinstance(fields[0], str)
            and fields[0].startswith(applier.WAITS))


def _waiting_for(c: SyncConflict) -> str | None:
    """The plain name of the record a held row waits for."""
    from django.apps import apps

    label = c.changed_fields[0][len(applier.WAITS):].rpartition(":")[0]
    try:
        return str(apps.get_model(label)._meta.verbose_name)
    except (LookupError, ValueError):
        return None


def _visible(scope, obj) -> bool:
    try:
        return obj.pk in scope.allowed(type(obj), {obj.pk})
    except Exception:  # noqa: BLE001 - a model the scope cannot judge is treated as hidden
        return False


def _where(obj, scope) -> dict:
    """The case and evidence item a record belongs to, for a link, when this user may see them."""
    out = {"case_code": None, "evidence_label": None}
    if obj is None or scope is None or not _visible(scope, obj):
        return out
    proceeding = getattr(obj, "proceeding", None) if hasattr(type(obj), "proceeding") else None
    item = getattr(obj, "evidence_item", None) if hasattr(type(obj), "evidence_item") else None
    out["case_code"] = getattr(proceeding, "code", None)
    out["evidence_label"] = getattr(item, "label", None) if item is not None and _visible(scope, item) else None
    return out


def _name(model) -> str:
    return str(model._meta.verbose_name) if model else "record"


def _blocking(obj, scope) -> list[dict]:
    """Work on this copy that still protects ``obj`` from deletion (live: it changes as the user works)."""
    try:
        Collector(using="default").collect([obj])
        return []
    except (ProtectedError, RestrictedError) as exc:
        protecting = list(getattr(exc, "protected_objects", None) or getattr(exc, "restricted_objects", None) or [])
    out = []
    for dep in protecting[:20]:
        out.append({"record": _name(type(dep)), **_where(dep, scope)})
    if len(protecting) > 20:
        out.append({"record": f"{len(protecting) - 20} more records", "case_code": None, "evidence_label": None})
    return out


def _targets(c: SyncConflict, model) -> list[dict]:
    """The records a pushed row refers to that this hub does not have (deleted, or held in another conflict)."""
    out = []
    fields = c.desktop_fields or {}
    for name in c.changed_fields or []:
        try:
            field = model._meta.get_field(name)
        except Exception:  # noqa: BLE001 - a field name from an older version
            continue
        if not field.is_relation or not field.many_to_one or rows.is_user_model(field.related_model):
            continue
        try:
            uid = uuid_mod.UUID(str(fields.get(name)))
        except ValueError:
            continue
        related = field.related_model
        table = related._meta.db_table
        if pk_for_uuid(related, uid) is not None:
            state, other = "present", None
        else:
            other = SyncConflict.objects.filter(table_name=table, row_uuid=uid, device_id=c.device_id,
                                                status=SyncConflict.Status.PENDING).values_list("pk", flat=True).first()
            deleted = SyncIdentity.objects.filter(table_name=table, uuid=uid, deleted_at__isnull=False).exists()
            state = "held" if other else "deleted" if deleted else "missing"
        out.append({"field": str(field.verbose_name), "record": _name(related), "state": state, "conflict_id": other})
    return out


def _kind(c: SyncConflict, model, targets, server: dict) -> str:
    if is_deferred_delete(c):
        return "deferred_delete"
    if is_waiting_parent(c):
        return "waiting_parent"
    if c.op == "D":
        return "deleted_on_desktop"
    gone_here = not server
    if any(t["state"] != "present" for t in targets):
        return "missing_target"
    if gone_here and targets and model is not None and not SyncIdentity.objects.filter(
        table_name=model._meta.db_table, uuid=c.row_uuid, deleted_at__isnull=False,
    ).exists():
        return "missing_target"  # never reached the hub: its targets are back, so it can be used now
    return "deleted_on_server" if gone_here else "edited_both"


def _hidden(c: SyncConflict, model, live, scope) -> bool:
    """Whether a pushed change belongs to something this user may not see: the row itself, or, for a row the server
    does not have, any record it refers to."""
    if live is not None:
        return not _visible(scope, live)
    for field in rows.synced_fields(model):
        value = (c.desktop_fields or {}).get(field.name)
        if not field.is_relation or not isinstance(value, str) or rows.is_user_model(field.related_model):
            continue
        try:
            pk = pk_for_uuid(field.related_model, uuid_mod.UUID(value))
        except ValueError:
            continue
        related = field.related_model._base_manager.filter(pk=pk).first() if pk is not None else None
        if related is not None and not _visible(scope, related):
            return True
    return False


def describe(c: SyncConflict, user=None) -> dict:
    model = rows.model_for_table(c.table_name)
    comparison = hooks.push_comparison(model)
    protected = withheld = False
    if comparison:
        pk = pk_for_uuid(model, c.row_uuid)
        obj = model._base_manager.filter(pk=pk).first() if pk is not None else None
        scope = ExportScope(user)
        withheld = obj is None or user is None or pk not in scope.allowed(model, {pk})
        if not withheld and comparison.visible:
            withheld = not comparison.visible(obj, scope)
        if not withheld:
            protected = comparison.protected(vars(obj))
    handler = hooks.linked_review(model)
    required = bool(handler and handler.candidate(c))
    independent = bool(required and getattr(handler, "independent", None) and handler.independent(c))
    if independent:
        # A product's own local record (no device): it checks this user's access itself, also for rows the
        # ordinary comparison treats as superseded.
        linked = handler.describe(c, user) if user is not None else None
        withheld, protected = linked is None, False
    else:
        linked = handler.describe(c, user) if required and protected and not withheld else None
        if required and not linked:
            withheld = True
    pending = c.status == SyncConflict.Status.PENDING
    scope = ExportScope(user) if user is not None else None
    pk = pk_for_uuid(model, c.row_uuid) if model is not None else None
    live = model._base_manager.filter(pk=pk).first() if pk is not None else None
    obj = None if withheld else live
    # A pushed change is judged against the server's row as it is now, not as it was when they met.
    pushed = pending and c.device_id is not None and model is not None and not required
    server = conflict_choices.live_fields(live) if pushed else c.server_fields or {}
    changed_fields = list(c.changed_fields or [])
    if pushed and c.op == "U" and server and not conflict_choices.same_row(model, c.server_fields or {}, server):
        changed_fields = conflict_choices.differing(model, server, c.desktop_fields or {})
    if c.device_id and model is not None and scope is not None and not (withheld or required) and _hidden(c, model, live, scope):
        withheld, protected, obj = True, False, None
    targets = _targets(c, model) if model is not None and c.op == "U" and c.device_id else []
    if required:
        kind = (linked or {}).get("kind") or (handler.kind(c) if hasattr(handler, "kind") else "linked_review")
    else:
        kind = _kind(c, model, targets, server)
    blocking = _blocking(live, None if withheld else scope) if kind == "deferred_delete" and live and pending else []
    desktop = c.desktop_fields or {}
    both_changed = pushed and kind == "edited_both" and not (withheld or protected)
    options = conflict_choices.choices(
        kind, withheld=withheld, protected=protected, blocked=bool(blocking), linked=linked, linked_required=required,
        apply_problem=apply_problem(c, model, live, user, targets) if not (withheld or protected or required) else None,
        merge_problem=conflict_merge.merge_problem(model, server, desktop) if both_changed else ONLY_EDITED,
        both_problem=conflict_merge.keep_both_problem(model) if both_changed else ONLY_EDITED,
    ) if pending else []
    can_keep = conflict_choices.allowed(options, SyncConflict.Status.KEEP_SERVER)
    # A linked review offers its own choices (with its token); a single-row override never applies to it.
    can_apply = not required and conflict_choices.allowed(options, SyncConflict.Status.APPLY_DESKTOP)
    where = _where(obj, scope) if not withheld else {"case_code": None, "evidence_label": None}
    if not withheld and where["case_code"] is None and c.proceeding_uuid and scope is not None:
        from caseorg_core.cases.models import Proceeding

        proceeding = Proceeding.objects.filter(pk=pk_for_uuid(Proceeding, c.proceeding_uuid)).first()
        where["case_code"] = proceeding.code if proceeding and _visible(scope, proceeding) else None
    return {
        "kind": kind,
        **where,
        "blocking": blocking,
        "targets": [] if withheld else targets,
        "can_keep_server": can_keep,
        "can_apply_desktop": can_apply,
        "choices": options,
        "merge_details": (conflict_merge.details(model, server, desktop, scope or ExportScope(user))
                          if conflict_choices.allowed(options, conflict_choices.MERGE) and both_changed else []),
        "shown_token": conflict_choices.shown_token(model, server, desktop) if pushed and not withheld else None,
        "server_gone": pushed and not withheld and not server,
        "linked_review": linked,
        "linked_review_required": required,
        "id": c.pk,
        "model": c.model_label,
        "model_name": str(model._meta.verbose_name).capitalize() if model else c.model_label,
        "table": c.table_name,
        "row_uuid": str(c.row_uuid),
        "proceeding_uuid": str(c.proceeding_uuid) if c.proceeding_uuid else None,
        "device": c.device.name if c.device else None,
        "op": c.op,
        # Internal markers (what a deferred delete waits for, which link a pair repeats) are never shown.
        "changed_fields": ([] if kind in ("deferred_delete", "duplicate_link", "waiting_parent")
                           else changed_fields),
        # A held row keeps the server's whole change for its retry; that is not something to compare.
        "server_fields": {} if withheld or kind == "waiting_parent" else server,
        "waiting_for": _waiting_for(c) if kind == "waiting_parent" else None,
        "desktop_fields": {} if withheld else c.desktop_fields,
        "withheld": withheld,
        "protected_review": protected,
        "status": c.status,
        "created_at": c.created_at,
        "resolved_at": c.resolved_at,
        "resolved_by": c.resolved_by.get_username() if c.resolved_by else None,
    }


def _resolve_deferred_delete(c: SyncConflict, choice: str) -> None:
    """A desktop's record of a server delete that waited for this computer's offline work (``applier``).

    ``keep_server`` applies the delete, only once that work is gone: dependent reviews are never removed here.
    ``apply_desktop`` is refused: this computer would keep a record no other copy has.
    """
    if choice != SyncConflict.Status.KEEP_SERVER:
        # Keeping a row the server deleted would leave this computer out of step with every other copy.
        raise CannotResolve("The server deleted this record. Remove or change the work on this computer that "
                            "uses it, then keep the server version.")
    if not applier.deferred_delete(c):
        raise CannotResolve("Work on this computer still depends on this record. "
                            "Remove or re-review that work first, then keep the server version.")


def _write(c: SyncConflict, choice: str, user, shown_token, picks) -> str:
    """Write the chosen result over the server's row. Returns the status that describes it."""
    model = rows.model_for_table(c.table_name)
    pk = pk_for_uuid(model, c.row_uuid) if model is not None else None
    live = model._base_manager.filter(pk=pk).first() if pk is not None else None
    if model is not None and c.device_id and _hidden(c, model, live, ExportScope(user)):
        raise CannotResolve(conflict_choices.HIDDEN)
    targets = _targets(c, model) if model is not None and c.op == "U" else ()
    if choice == SyncConflict.Status.APPLY_DESKTOP:
        apply_shown(c, user, shown_token, targets)
        return choice
    if c.op != "U" or c.device_id is None:
        raise CannotResolve(ONLY_EDITED)
    if choice == SyncConflict.Status.MERGE:
        return conflict_merge.merge_shown(c, user, shown_token, picks, targets)
    return conflict_merge.keep_both_shown(c, user, shown_token, targets)


def resolve(conflict_id: int, choice: str, user, *, review_token=None, shown_token=None,
            picks=None) -> SyncConflict:
    """Resolve one pending conflict. Raises SyncConflict.DoesNotExist, Changed or CannotResolve."""
    if choice not in CHOICES:
        raise CannotResolve("choice must be keep_server, apply_desktop, merge or keep_both.")
    with transaction.atomic():
        query = SyncConflict.objects.select_related("device__user")
        c = query.get(pk=conflict_id)
        handler = hooks.linked_review(rows.model_for_table(c.table_name))
        if review_token is not None or (handler and handler.candidate(c)):
            if not handler or not isinstance(review_token, str) or not review_token or choice not in PAIR_CHOICES:
                raise CannotResolve("Review the linked changes together before choosing a version.")
            # The product locks the source rows before the conflicts, as the push path does.
            ids = handler.resolve(c, user, choice, review_token)
            c.refresh_from_db()
            c.resolved_conflict_ids = ids
            return c
        c = query.select_for_update(of=("self",)).get(pk=conflict_id)
        if handler and handler.candidate(c):
            raise CannotResolve("The linked review changed. Refresh and review both changes.")
        if c.status != SyncConflict.Status.PENDING:
            raise CannotResolve("This conflict was already resolved.")
        if is_waiting_parent(c):
            raise CannotResolve("This record is added by itself when the record it belongs to arrives from the "
                                "server. Nothing needs to be chosen.")
        if is_deferred_delete(c):
            _resolve_deferred_delete(c, choice)
        elif choice != SyncConflict.Status.KEEP_SERVER:
            choice = _write(c, choice, user, shown_token, picks)
        c.status = choice
        c.resolved_at = timezone.now()
        c.resolved_by = user
        c.save(update_fields=["status", "resolved_at", "resolved_by", "server_fields"])
    return c
