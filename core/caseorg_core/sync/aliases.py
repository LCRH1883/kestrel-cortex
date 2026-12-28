"""Translate a verified peer identity without re-keying local history."""

from . import hooks, registry
from .models import SyncIdentity, SyncIdentityAlias


class MatchedChange(dict):
    """Only created locally after validation, never from a flag supplied by a peer."""


def translate(model, change, scope, replica):
    handler = hooks.snapshot_handler(model)
    match = getattr(handler, "match_identity", None)
    if match is None or change.get("op") == "D":
        return change
    translated = match(change, model, scope, replica)
    if translated is None:
        # A replay without its proof must not insert a second, independent row.
        if replica and SyncIdentityAlias.objects.filter(
            replica_uuid=replica, remote_uuid=change["uuid"],
        ).exists():
            from .applier import Alarm

            raise Alarm(["uuid"])
        return change
    return MatchedChange(translated)


def check_pair(replica, remote, local):
    from .applier import Alarm

    if remote != local:
        if SyncIdentity.objects.filter(uuid=remote).exists():
            raise Alarm(["uuid"])
        known = SyncIdentityAlias.objects.filter(replica_uuid=replica, remote_uuid=remote)
        if known.exclude(identity__uuid=local).exists():
            raise Alarm(["uuid"])


def remember(model, original, translated, replica):
    from .applier import Alarm

    if not replica or not isinstance(translated, MatchedChange) or original["uuid"] == translated["uuid"]:
        return
    identity = SyncIdentity.objects.filter(
        table_name=model._meta.db_table, uuid=translated["uuid"], deleted_at__isnull=True,
    ).first()
    if identity is None:
        return  # e.g. a server rejection suppressed the desktop's proposed result
    alias, _ = SyncIdentityAlias.objects.get_or_create(
        replica_uuid=replica, remote_uuid=original["uuid"], defaults={"identity": identity},
    )
    if alias.identity_id != identity.pk:
        raise Alarm(["uuid"])


def remember_twin(model, remote, local, replica):
    """The hub kept its own row for one the desktop made independently (``registry.REFERENCED_TWINS``)."""
    if not replica or remote == local or model._meta.label not in registry.REFERENCED_TWINS:
        return
    identity = SyncIdentity.objects.get(table_name=model._meta.db_table, uuid=local, deleted_at__isnull=True)
    SyncIdentityAlias.objects.update_or_create(
        replica_uuid=replica, remote_uuid=remote, defaults={"identity": identity},
    )


def referenced_pk(model, uid, replica):
    """Only resolve foreign keys. An alias never authorizes updates or deletes."""
    known = model._meta.label in registry.REFERENCED_TWINS or hasattr(hooks.snapshot_handler(model), "match_identity")
    if not replica or not known:
        return None
    pk = SyncIdentityAlias.objects.filter(
        replica_uuid=replica, remote_uuid=uid, identity__table_name=model._meta.db_table,
        identity__deleted_at__isnull=True,
    ).values_list("identity__row_pk", flat=True).first()
    return model._meta.pk.to_python(pk) if pk is not None else None
