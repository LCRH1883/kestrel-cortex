"""Transfer a frozen print map as one policy-checked, atomic snapshot.

Individual events only contain the current state. Replaying the first edition
event as frozen would lock an empty edition before its pages could arrive.
"""
from __future__ import annotations

from uuid import UUID

from django.core.exceptions import ValidationError

from caseorg_core.sync import applier, rows
from caseorg_core.sync.identity import pk_for_uuid, uuids_for
from caseorg_core.sync.models import SyncChange

from . import services
from .models import BinderEdition, BinderLeaf, BinderPlacement

MEMBERS = {"leaves": BinderLeaf, "placements": BinderPlacement}


def requires_snapshot(fields):
    return fields.get("status") == BinderEdition.Status.FROZEN


def included_in_snapshot(obj):
    return obj.edition.is_frozen


def _visible(edition, policy):
    """Withhold even the manifest if any source or placement is out of scope."""
    if services.verify_for_freeze(edition):
        return False
    visible = services._Scope(edition.binder.proceeding)
    for item in edition.placements.select_related("version__evidence_item"):
        if not visible.version_visible(item.version):
            return False
    if policy is None:  # A pull already passed the sending hub’s export policy.
        return True
    for name, model in MEMBERS.items():
        ids = set(getattr(edition, name).values_list("pk", flat=True))
        if policy.allowed(model, ids) != ids:
            return False
    return True


def prepare(edition, event, policy, uuids, change):
    if not edition.is_frozen:
        return True
    # The draft creation may precede source versions by many batches. Wait
    # for the final event that actually froze the map.
    if SyncChange.objects.filter(row_uuid=event.row_uuid, seq__gt=event.seq).exists():
        return False
    if not _visible(edition, policy):
        return False
    snapshot = {}
    for name in MEMBERS:
        children = getattr(edition, name).order_by("pk")
        ids = uuids_for(children)
        snapshot[name] = [{"uuid": str(ids[obj.pk]), "fields": rows.encode_row(obj, uuids)} for obj in children]
    change["snapshot"] = snapshot
    return True


def _check_map(edition, manifest):
    """Check stable values. The signed-off manifest keeps the sender's original local ids."""
    actual = services.build_manifest(edition)
    for key in ("edition", "print_settings"):
        if actual[key] != manifest[key]:
            raise ValidationError("Edition does not match the frozen manifest.")
    versions = {}
    for name in MEMBERS:
        if len(actual[name]) != len(manifest[name]):
            raise ValidationError("Incomplete frozen map.")
        for local, original in zip(actual[name], manifest[name]):
            if not isinstance(original, dict):
                raise ValidationError("Invalid frozen map.")
            expected = dict(original)
            remote_id = expected.pop("version_id")
            local_id = local.pop("version_id")
            if name == "leaves":
                versions.setdefault(remote_id, local_id)
            else:
                if bool(expected.pop("anchor_id")) != bool(local.pop("anchor_id")):
                    raise ValidationError("Missing placement reference.")
            if versions[remote_id] != local_id or local != expected:
                raise ValidationError("Page does not match the frozen manifest.")


def _add_member(model, entry, edition, users):
    if not isinstance(entry, dict) or not isinstance(entry.get("fields"), dict):
        raise ValidationError("Invalid frozen map entry.")
    uid = UUID(str(entry["uuid"]))
    fields = entry["fields"]
    try:
        values = applier._decode(model, fields, users)
    except applier.Skip as exc:
        # An eligible snapshot with a broken reference needs a retry, not a policy skip.
        raise ValidationError("A frozen map reference is unavailable.") from exc
    if values.get("edition_id") != edition.pk:
        raise ValidationError("Unexpected edition in frozen map.")
    if model is BinderLeaf and fields.get("version") and not values.get("version_id"):
        raise ValidationError("A page source is unavailable.")
    if model is BinderPlacement:
        if not edition.leaves.filter(pk=values["leaf_id"], version_id=values["version_id"]).exists():
            raise ValidationError("Placement is outside the edition.")
        anchor = model._meta.get_field("anchor").related_model
        if fields.get("anchor") and not anchor.objects.filter(
            pk=values.get("anchor_id"), version_id=values["version_id"]
        ).exists():
            raise ValidationError("Placement reference is unavailable.")
    existing = pk_for_uuid(model, uid)
    if existing is None:
        applier._insert(model, values, uid)
    elif model.objects.filter(pk=existing).values(*values).get() != values:
        raise ValidationError("Local draft differs from the incoming print map.")


def receive(pk, uid, values, change, users, policy):
    """Stage a new edition, check its complete contents and freeze in the same savepoint."""
    if not requires_snapshot(values):
        return False
    manifest = values.get("manifest")
    if not isinstance(manifest, dict) or services.manifest_sha256(manifest) != values["manifest_sha256"]:
        raise ValidationError("Invalid frozen manifest hash.")
    if pk is None:
        draft = dict(values, status=BinderEdition.Status.DRAFT, frozen_at=None, frozen_by_id=None,
                     manifest=None, manifest_sha256="")
        applier._insert(BinderEdition, draft, uid)
        pk = pk_for_uuid(BinderEdition, uid)
    edition = BinderEdition.objects.select_for_update().get(pk=pk)
    if edition.is_frozen:
        if any(getattr(edition, key) != value for key, value in values.items()):
            raise applier.Alarm(["manifest"])
        _check_map(edition, manifest)
        return True
    if edition.binder_id != values["binder_id"] or edition.number != values["number"]:
        raise ValidationError("Cannot move an edition during freeze.")
    snapshot = change.get("snapshot")
    if not isinstance(snapshot, dict):
        raise ValidationError("Update both copies before syncing frozen editions.")
    for name, model in MEMBERS.items():
        entries = snapshot.get(name)
        if not isinstance(entries, list) or len(entries) != len(manifest[name]):
            raise ValidationError("Incomplete frozen map.")
        for entry in entries:
            _add_member(model, entry, edition, users)
    edition.print_settings = values["print_settings"]
    if not _visible(edition, policy):
        raise ValidationError("A frozen source is unavailable on this copy.")
    _check_map(edition, manifest)
    BinderEdition.objects.filter(pk=pk).update(**values)
    return True
