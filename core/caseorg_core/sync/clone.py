"""A copied database gets its own sync identity (S3: "a new replica uuid for cloned databases").

A database copied to another computer (a backup restored on a second desktop, a pg_dump/restore into another
PostgreSQL) carries this installation's ``Replica.uuid`` and, on a desktop, its device token. Two copies with one
identity look like one desktop to the server: each copy's pushes are never sent to the other, the server takes one
copy's edits over the other's without a conflict, and both number evidence from the same reserved blocks.

``Replica.instance_fingerprint`` records the database the identity belongs to: a hash of the PostgreSQL system
identifier (new for every ``initdb``) and the database oid. Restoring a backup or an upgrade's restore point into the
same database keeps both, so those never change it. ``check_copied_database()`` runs before pairing, before each sync
and before a desktop numbers from a reserved block:

- no fingerprint yet (older installs): it is recorded;
- the same fingerprint: nothing happens;
- a different one on a desktop (a spoke, or the desktop edition) that no other copy syncs with: this copy is the
  copy. It gets a fresh identity (``issue_fresh_identity``): a new uuid, the rows and outbox entries it made keep
  travelling as its own, reserved blocks stay with the original, and on a desktop the server's token is dropped,
  so it must be paired again. The cursors stay, so re-pairing with the same server sends what is still unsent;
- a different one on a server, or on any copy desktops sync with: it moved or was restored, and its identity must
  stay (desktops check the server's identity). The new fingerprint is recorded (``trust_this_database``).

Not covered: a file-level copy of the whole PostgreSQL data folder keeps the system identifier and the oid.
"""

from __future__ import annotations

import hashlib
import logging

from django.contrib.auth import get_user_model
from django.db import DatabaseError, connections, transaction

from caseorg_core.platform import version

from .identity import _replica_function_sql, current_replica

log = logging.getLogger(__name__)

COPIED_DETAIL = "This copy was restored or copied from another computer. Pair it again to keep syncing."


def database_fingerprint(using: str = "default") -> str | None:
    """sha256 of this PostgreSQL cluster's system identifier and this database's oid; None when unreadable."""
    conn = connections[using]
    if conn.vendor != "postgresql":
        return None
    try:
        with transaction.atomic(using=using), conn.cursor() as cur:
            cur.execute("SELECT system_identifier FROM pg_control_system()")
            system = cur.fetchone()[0]
            cur.execute("SELECT oid FROM pg_database WHERE datname = current_database()")
            oid = cur.fetchone()[0]
    except DatabaseError:
        log.warning("Cannot read the database identity; copied-database check skipped")
        return None
    return hashlib.sha256(f"{system}:{oid}".encode()).hexdigest()


def _has_fingerprint_column(using: str) -> bool:
    """False on a schema older than sync 0007 (new code runs there during an upgrade)."""
    with connections[using].cursor() as cur:
        cur.execute("SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema() "
                    "AND table_name = 'sync_replica' AND column_name = 'instance_fingerprint'")
        return cur.fetchone() is not None


def _may_take_new_identity(replica) -> bool:
    from .models import Replica, SyncDevice

    if SyncDevice.objects.exists():
        return False  # desktops sync with this copy and check its identity
    return replica.role == Replica.Role.SPOKE or version.EDITION == "desktop"


def check_copied_database(using: str = "default") -> str:
    """"recorded", "same", "trusted" or "new_identity" (see the module docstring)."""
    from .models import Replica

    fingerprint = database_fingerprint(using)
    if fingerprint is None or not _has_fingerprint_column(using):
        return "same"
    current_replica(using)
    with transaction.atomic(using=using):
        replica = Replica.objects.using(using).select_for_update().get(pk=1)  # one process decides
        if replica.instance_fingerprint == fingerprint:
            return "same"
        if not replica.instance_fingerprint or not _may_take_new_identity(replica):
            outcome = "recorded" if not replica.instance_fingerprint else "trusted"
            Replica.objects.using(using).filter(pk=1).update(instance_fingerprint=fingerprint)
            return outcome
        issue_fresh_identity(replica, fingerprint, using=using)
        return "new_identity"


def trust_this_database(using: str = "default") -> None:
    """Record this database as the identity's own (after a move or restore that must keep the identity)."""
    from .models import Replica

    fingerprint = database_fingerprint(using)
    if fingerprint is not None and _has_fingerprint_column(using):
        current_replica(using)
        Replica.objects.using(using).filter(pk=1).update(instance_fingerprint=fingerprint)


def issue_fresh_identity(replica, fingerprint: str, using: str = "default") -> None:
    """Give this copy a new replica uuid without losing anything it has not sent yet (see the module docstring)."""
    from caseorg_core import audit
    from caseorg_core.audit import actions

    from .models import Replica, SyncPeer

    old = replica.uuid
    with transaction.atomic(using=using), connections[using].cursor() as cur:
        cur.execute("SELECT caseorg_uuid_v7()")
        new = cur.fetchone()[0]
        Replica.objects.using(using).filter(pk=1).update(uuid=new, instance_fingerprint=fingerprint)
        cur.execute(_replica_function_sql(new))
        # What this copy made stays its own: seeding the outbox and the pairing history look for this origin.
        cur.execute("UPDATE sync_identity SET origin_replica = %s WHERE origin_replica = %s", [new, old])
        cur.execute("UPDATE sync_syncchange SET origin_replica = %s WHERE origin_replica = %s", [new, old])
        peer = SyncPeer.objects.using(using).filter(pk=1).first()
        if peer is not None:
            # The token belongs to the original computer's device on the server.
            SyncPeer.objects.using(using).filter(pk=1).update(
                device_token="", token_prefix="", hub_version="", status=SyncPeer.Status.ERROR, status_detail=COPIED_DETAIL)
            owner = get_user_model()._default_manager.filter(is_active=True, is_superuser=True).order_by("pk").first()
            audit.record(owner, actions.SYNC_DISCONNECTED, target=("sync_peer", 1, peer.hub_name or peer.server_url),
                         detail={"reason": "copied_database", "old_replica_uuid": str(old),
                                 "new_replica_uuid": str(new), "cursor": peer.last_cursor})
    log.warning("This database was copied from another installation: new sync identity %s (was %s)", new, old)
