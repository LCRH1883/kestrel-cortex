"""Transfer an approved privilege list as one atomic snapshot (as production/sync.py does for frozen editions).

Replaying the approval event first would lock an empty list before its rows arrive, and the trigger would then
refuse them. So an approved list travels with all its rows in one change, and the receiving copy rebuilds the
snapshot from them and checks it before approving it in the same savepoint.
"""
from __future__ import annotations

from uuid import UUID

from django.core.exceptions import ValidationError

from caseorg_core.sync import applier, rows
from caseorg_core.sync.identity import pk_for_uuid, uuids_for
from caseorg_core.sync.models import SyncChange

from . import schedule as svc
from .models import PrivilegeSchedule, PrivilegeScheduleRow

MEMBERS = {"rows": PrivilegeScheduleRow}


def requires_snapshot(fields):
    return fields.get("status") == PrivilegeSchedule.Status.APPROVED


def included_in_snapshot(obj):
    return obj.schedule.is_approved


def _visible(schedule, policy):
    if policy is None:  # a pull already passed the sending hub's export policy
        return True
    for name, model in MEMBERS.items():
        ids = set(getattr(schedule, name).values_list("pk", flat=True))
        if policy.allowed(model, ids) != ids:
            return False
    return True


def prepare(schedule, event, policy, uuids, change):
    if not schedule.is_approved:
        return True
    if SyncChange.objects.filter(row_uuid=event.row_uuid, seq__gt=event.seq).exists():
        return False  # wait for the last event, the one that approved it
    if not _visible(schedule, policy):
        return False
    snapshot = {}
    for name in MEMBERS:
        children = getattr(schedule, name).order_by("pk")
        ids = uuids_for(children)
        snapshot[name] = [{"uuid": str(ids[obj.pk]), "fields": rows.encode_row(obj, uuids)} for obj in children]
    change["snapshot"] = snapshot
    return True


def _add_member(model, entry, schedule, users):
    if not isinstance(entry, dict) or not isinstance(entry.get("fields"), dict):
        raise ValidationError("Invalid privilege list row.")
    uid = UUID(str(entry["uuid"]))
    try:
        values = applier._decode(model, entry["fields"], users)
    except applier.Skip as exc:
        raise ValidationError("A listed document or its privilege review is unavailable.") from exc
    if values.get("schedule_id") != schedule.pk:
        raise ValidationError("Unexpected privilege list in row.")
    if not values.get("item_id") or not values.get("assessment_id"):
        raise ValidationError("A listed document or its privilege review is unavailable.")
    existing = pk_for_uuid(model, uid)
    if existing is None:
        applier._insert(model, values, uid)
    elif model.objects.filter(pk=existing).values(*values).get() != values:
        raise ValidationError("Local draft differs from the incoming privilege list.")


def receive(pk, uid, values, change, users, policy):
    """Stage the list as a draft, add every row, check the snapshot and approve, in one savepoint."""
    if not requires_snapshot(values):
        return False
    snap = values.get("snapshot")
    if not isinstance(snap, dict) or svc.snapshot_sha256(snap) != values["snapshot_sha256"]:
        raise ValidationError("Invalid privilege list snapshot hash.")
    if pk is None:
        draft = dict(values, status=PrivilegeSchedule.Status.DRAFT, approved_at=None, approved_by_id=None,
                     snapshot=None, snapshot_sha256="")
        applier._insert(PrivilegeSchedule, draft, uid)
        pk = pk_for_uuid(PrivilegeSchedule, uid)
    schedule = PrivilegeSchedule.objects.select_for_update().get(pk=pk)
    if schedule.is_approved:
        if any(getattr(schedule, key) != value for key, value in values.items()):
            raise applier.Alarm(["snapshot"])
        return True
    if schedule.proceeding_id != values["proceeding_id"] or schedule.number != values["number"]:
        raise ValidationError("Cannot move a privilege list during approval.")
    incoming = change.get("snapshot")
    if not isinstance(incoming, dict):
        raise ValidationError("Update both copies before syncing approved privilege lists.")
    for name, model in MEMBERS.items():
        entries = incoming.get(name)
        if not isinstance(entries, list) or len(entries) != len(snap["rows"]):
            raise ValidationError("Incomplete approved privilege list.")
        for entry in entries:
            _add_member(model, entry, schedule, users)
    if svc.build_snapshot(schedule) != snap:
        raise ValidationError("Privilege list does not match its approved snapshot.")
    PrivilegeSchedule.objects.filter(pk=pk).update(**values)
    return True
