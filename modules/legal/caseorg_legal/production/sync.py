"""Transfer a frozen production edition as one policy-checked, atomic snapshot (as binders/sync.py does).

Individual change events only carry a row's current state: replaying the edition's first event as frozen would
lock an empty edition before its entries arrive, and the freeze trigger would then refuse them. So a frozen
edition travels with all its entries in one change, and the receiving copy checks the result against the
manifest before freezing it in the same savepoint.
"""
from __future__ import annotations

from uuid import UUID

from django.core.exceptions import ValidationError

from caseorg_core.sync import applier, rows
from caseorg_core.sync.identity import pk_for_uuid, uuids_for
from caseorg_core.sync.models import SyncChange
from caseorg_legal.binders import services as binder_services

from . import services
from .models import ProductionEdition, ProductionEntry

MEMBERS = {"entries": ProductionEntry}


BATES_CAPABILITY = "production-bates-pages-v1"


def requires_bates_capability(change):
    label = change.get("model")
    if label == "production.ProductionEntry":
        return bool((change.get("fields") or {}).get("bates_pages"))
    if label == "production.ProductionEdition":
        manifest = (change.get("fields") or {}).get("manifest") or {}
        return any(entry.get("bates_pages") for entry in manifest.get("entries", []))
    return False


def requires_snapshot(fields):
    return fields.get("status") == ProductionEdition.Status.FROZEN


def included_in_snapshot(obj):
    return obj.edition.is_frozen


def _visible(edition, policy):
    """Withhold the whole edition if any produced version is out of scope here."""
    sc = binder_services._Scope(edition.production.proceeding)
    for entry in edition.entries.select_related("version"):
        if not sc.version_visible(entry.version):
            return False
    if policy is None:  # a pull already passed the sending hub's export policy
        return True
    for name, model in MEMBERS.items():
        ids = set(getattr(edition, name).values_list("pk", flat=True))
        if policy.allowed(model, ids) != ids:
            return False
    return True


def prepare(edition, event, policy, uuids, change):
    if not edition.is_frozen:
        return True
    # Wait for the last event, the one that froze the edition.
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


def _check(edition, manifest):
    """The manifest has no local ids or times, so the received edition must rebuild it exactly."""
    if services.build_manifest(edition) != manifest:
        raise ValidationError("Edition does not match the frozen manifest.")


def _add_member(model, entry, edition, users):
    if not isinstance(entry, dict) or not isinstance(entry.get("fields"), dict):
        raise ValidationError("Invalid frozen production entry.")
    uid = UUID(str(entry["uuid"]))
    try:
        values = applier._decode(model, entry["fields"], users)
    except applier.Skip as exc:
        raise ValidationError("A produced version is unavailable.") from exc
    if values.get("edition_id") != edition.pk:
        raise ValidationError("Unexpected edition in frozen production.")
    if not values.get("version_id") or not values.get("item_id"):
        raise ValidationError("A produced version is unavailable.")
    existing = pk_for_uuid(model, uid)
    if existing is None:
        applier._insert(model, values, uid)
    elif model.objects.filter(pk=existing).values(*values).get() != values:
        raise ValidationError("Local draft differs from the incoming production.")


def receive(pk, uid, values, change, users, policy):
    """Stage the edition as a draft, add every entry, check the manifest and freeze, in one savepoint."""
    if not requires_snapshot(values):
        return False
    manifest = values.get("manifest")
    if not isinstance(manifest, dict) or services.manifest_sha256(manifest) != values["manifest_sha256"]:
        raise ValidationError("Invalid frozen manifest hash.")
    if pk is None:
        draft = dict(values, status=ProductionEdition.Status.DRAFT, frozen_at=None, frozen_by_id=None,
                     manifest=None, manifest_sha256="")
        applier._insert(ProductionEdition, draft, uid)
        pk = pk_for_uuid(ProductionEdition, uid)
    edition = ProductionEdition.objects.select_for_update().get(pk=pk)
    if edition.is_frozen:
        if any(getattr(edition, key) != value for key, value in values.items()):
            raise applier.Alarm(["manifest"])
        _check(edition, manifest)
        return True
    if edition.production_id != values["production_id"] or edition.number != values["number"]:
        raise ValidationError("Cannot move an edition during freeze.")
    snapshot = change.get("snapshot")
    if not isinstance(snapshot, dict):
        raise ValidationError("Update both copies before syncing frozen productions.")
    for name, model in MEMBERS.items():
        entries = snapshot.get(name)
        if not isinstance(entries, list) or len(entries) != len(manifest["entries"]):
            raise ValidationError("Incomplete frozen production.")
        for entry in entries:
            _add_member(model, entry, edition, users)
    edition.format_default = values["format_default"]
    if not _visible(edition, policy):
        raise ValidationError("A produced version is unavailable on this copy.")
    _check(edition, manifest)
    ProductionEdition.objects.filter(pk=pk).update(**values)
    return True
