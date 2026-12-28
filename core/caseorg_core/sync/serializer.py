"""Hub change export (S3): one batch of the outbox, as a paired desktop is allowed to see it.

``export_changes`` reads ``SyncChange`` after a cursor and returns::

    {"changes": [...], "next_cursor": int, "has_more": bool, "blob_hashes": [...], "latest_cursor": int}

Each change is ``{"seq", "op", "table", "model", "class", "uuid", "fields"?, "natural_key"?}``:

- Several events for one row in a batch collapse to one: an upsert (``op: "U"``) carrying the row's state
  now, or a delete (``op: "D"``) when the row is gone. An upsert of a row deleted after this batch is left
  out; its delete comes in a later batch.
- Only synced models (``registry.IDENTITY_CLASSES``) are exported; rows are filtered by
  ``export_scope.ExportScope`` (case policy, sealing, privilege, file policy).
- ``blob_hashes`` lists the files of the exported ``documents.Blob`` rows, so the desktop can fetch the
  bytes before applying the rows that point at them.
- S4: a pull leaves out the changes the pulling desktop pushed itself; ``export_local_changes`` builds a
  desktop's push batch from its own outbox in the same format.
"""

from __future__ import annotations

from django.db.models import Max

from . import hooks, registry, rows
from .export_scope import ExportScope
from .identity import uuids_for
from .models import SyncChange, SyncDevice, SyncIdentity

DEFAULT_LIMIT = 200
MAX_LIMIT = 500


def latest_cursor() -> int:
    return SyncChange.objects.aggregate(m=Max("seq"))["m"] or 0


def _collapse(events: list[SyncChange]) -> list[SyncChange]:
    """The last event of each row, in cursor order."""
    last: dict[tuple, SyncChange] = {}
    for ev in events:
        last[(ev.table_name, ev.row_uuid)] = ev
    return sorted(last.values(), key=lambda ev: ev.seq)


def _live_rows(model, events: list[SyncChange]) -> dict:
    """{pk: object} for the rows that still exist with the same sync uuid as their event."""
    pk_field = model._meta.pk
    wanted = {pk_field.to_python(ev.row_pk): ev.row_uuid for ev in events}
    objs = model._base_manager.filter(pk__in=wanted)
    if model._meta.label == "drafts.WorkingRevision":
        objs = objs.select_related("document")
    current = uuids_for(objs)
    return {o.pk: o for o in objs if current.get(o.pk) == wanted[o.pk]}


def _serialize(events: list[SyncChange], scope: ExportScope) -> tuple[list[dict], list[str]]:
    """(changes, blob hashes) for ``events``, collapsed per row and filtered by ``scope``."""
    uuids = rows.UuidCache()
    upserts_by_model: dict = {}
    collapsed = _collapse(events)
    for ev in collapsed:
        model = rows.model_for_table(ev.table_name)
        if model is not None and ev.op != SyncChange.Op.DELETE:
            upserts_by_model.setdefault(model, []).append(ev)

    exported: dict[tuple, dict] = {}
    blob_hashes: list[str] = []
    for model, model_events in upserts_by_model.items():
        live = _live_rows(model, model_events)
        allowed = scope.allowed(model, set(live))
        controls = scope.held_back_controls(model, allowed)
        for ev in model_events:
            pk = model._meta.pk.to_python(ev.row_pk)
            if pk not in allowed:
                continue
            obj = live[pk]
            change = {"fields": rows.encode_row(obj, uuids)}
            if not hooks.prepare_export(model, obj, ev, scope, uuids, change):
                continue
            if model._meta.label == "drafts.WorkingRevision" and obj.document.head_id == pk:
                change["is_head"] = True
            if pk in controls:
                change["target_withheld"] = True
            key = rows.natural_key(obj, uuids)
            if key is not None:
                change["natural_key"] = key
            exported[(ev.table_name, ev.row_uuid)] = change
            if model._meta.label == "documents.Blob" and obj.sha256 not in blob_hashes:
                blob_hashes.append(obj.sha256)

    # A deleted row that came back (a conflict brought it back) is not deleted: its later change carries it. Sending
    # the old delete to a copy that reads everything again would take the records that belong to it along.
    deleted = [ev.row_uuid for ev in collapsed if ev.op == SyncChange.Op.DELETE]
    back = set(SyncIdentity.objects.filter(uuid__in=deleted, deleted_at__isnull=True).values_list("uuid", flat=True)
               ) if deleted else set()

    changes = []
    for ev in collapsed:
        model = rows.model_for_table(ev.table_name)
        if model is None:
            continue
        base = {"seq": ev.seq, "table": ev.table_name, "model": model._meta.label,
                "class": registry.classify(model), "uuid": str(ev.row_uuid)}
        if ev.op == SyncChange.Op.DELETE:
            if ev.row_uuid not in back:
                changes.append({**base, "op": "D"})
        elif (ev.table_name, ev.row_uuid) in exported:
            changes.append({**base, "op": "U", **exported[(ev.table_name, ev.row_uuid)]})
    return changes, blob_hashes


def _batch(events: list[SyncChange], since: int, scope: ExportScope, *, skip_origin=None,
           until: int | None = None) -> dict:
    next_cursor = events[-1].seq if events else since
    if skip_origin is not None:
        events = [ev for ev in events if ev.origin_replica != skip_origin]
    changes, blob_hashes = _serialize(events, scope)
    more = SyncChange.objects.filter(seq__gt=next_cursor)
    if until is not None:
        more = more.filter(seq__lte=until)
    return {
        "changes": changes,
        "next_cursor": next_cursor,
        "has_more": more.exists(),
        "blob_hashes": blob_hashes,
        "latest_cursor": latest_cursor(),
    }


def export_changes(device: SyncDevice, *, since: int = 0, limit: int = DEFAULT_LIMIT,
                   proceeding_uuids: set | None = None, include_own: bool = False) -> dict:
    """One batch of changes after ``since`` for ``device`` (see the module docstring).

    Changes the device itself pushed (S4: ``origin_replica`` is the device) are left out, so a desktop
    never pulls back its own edits; the cursor still moves past them. ``include_own`` keeps them in, for a desktop
    that reads everything again after this server was restored (``restored.py``).
    """
    limit = max(1, min(int(limit), MAX_LIMIT))
    events = list(SyncChange.objects.filter(seq__gt=since).order_by("seq")[:limit])
    return _batch(events, since, ExportScope(device.user, proceeding_uuids),
                  skip_origin=None if include_own else device.replica_uuid)


def export_local_changes(user, *, since: int = 0, limit: int = DEFAULT_LIMIT,
                         proceeding_uuids: set | None = None, until: int | None = None) -> dict:
    """One batch of this copy's own changes after ``since`` for pushing to the hub (S4, desktop side).

    The same shape and the same filter (case choice, ``keep_local_only``, sealing, privilege, file rule)
    as a pull, judged on this copy. Only changes made here are captured: pulled rows never are.
    """
    limit = max(1, min(int(limit), MAX_LIMIT))
    qs = SyncChange.objects.filter(seq__gt=since)
    if until is not None:
        qs = qs.filter(seq__lte=until)
    events = list(qs.order_by("seq")[:limit])
    return _batch(events, since, ExportScope(user, proceeding_uuids, personal_only=False), until=until)
