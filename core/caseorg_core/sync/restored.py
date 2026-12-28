"""A server put back from an older backup, seen from a desktop that is ahead of it.

A desktop asks for "changes after number N". A restored server starts again from a lower number, so the desktop would
silently miss everything new until the server passes N, and the server would never learn what it lost. Two signs,
both in the server's answer to ``hello``:

- ``latest_cursor`` is lower than the highest number this desktop has seen (``SyncPeer.hub_position``). Every
  version of the server sends it.
- ``restores``: the notes both restore commands leave (``restore_mark``). A note this desktop has not seen, whose
  ``position`` is lower than what the desktop has seen, tells it even after the server has passed that number.

An update, its restore point, pairing again, or a restore that lost nothing this desktop had seen give neither.
An older server sends no ``restores``; then only the first sign is used. An older desktop ignores the field.

``check`` stops the sync before anything is sent or received (``client._hello``). The way out is ``rejoin``, a button
in Settings → Sync on the desktop. It needs no new pairing code and deletes nothing:

1. every record this computer holds is queued to be offered to the server, parents first. What the server already
   has changes nothing; what it lost comes back; what was edited there since the restore becomes a conflict. A
   record the server holds back is refused as always, and not asked again;
2. a deletion this computer had already sent is not repeated: the restore may have been made to get that record back;
3. only when all of that is sent, the server's records are read again from the start, this computer's own included;
4. reserved file numbers are given up, because the restored server may have handed them out again.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime

from django.db import connection
from django.utils import timezone

from . import registry, restore_mark, rows
from .identity import current_replica
from .models import LabelBlock, SyncChange, SyncPeer

DETAIL = (
    "The office server was restored from an older backup, so it is missing work this computer already has. Sync has "
    "stopped and nothing was lost here. Choose Compare and continue: this computer sends back what the server is "
    "missing, then receives what is new there."
)


def mark_restored() -> None:
    """Note in this database that it was just restored. Run by the owner of the database, after the restore."""
    with connection.cursor() as cur:
        cur.execute(restore_mark.MARK_SQL)


def restores() -> list[dict]:
    """The restores noted in this database, oldest first."""
    with connection.cursor() as cur:
        cur.execute(restore_mark.READ_SQL)
        text = cur.fetchone()[0]
    try:
        found = json.loads(text or "{}")
    except ValueError:
        return []
    return _valid(found.get("restores") if isinstance(found, dict) else None) or []


def _valid(value) -> list[dict] | None:
    """The well-formed notes, or None when the server sent no list (an older version)."""
    if not isinstance(value, list):
        return None
    return [n for n in value if isinstance(n, dict) and isinstance(n.get("id"), str) and type(n.get("position")) is int]


def _after(note: dict, moment) -> bool:
    try:
        return datetime.fromisoformat(str(note.get("at"))) > moment
    except (ValueError, TypeError):
        return False


def _unseen(peer: SyncPeer, notes: list[dict]) -> list[dict]:
    if peer.hub_restore_id is None:  # never told: only a restore made since this computer paired concerns it
        return [n for n in notes if _after(n, peer.paired_at)]
    ids = [n["id"] for n in notes]
    return notes[ids.index(peer.hub_restore_id) + 1:] if peer.hub_restore_id in ids else notes


@dataclass
class Verdict:
    behind: bool  # the server lost changes this desktop has seen
    base: int  # up to here the desktop's and the server's history are the same
    restore_id: str | None  # the newest note, "" when there is none, None from an older server


def judge(peer: SyncPeer, hello: dict) -> Verdict:
    seen = max(peer.hub_position, peer.last_cursor)
    notes = _valid(hello.get("restores"))
    lower = [n["position"] for n in _unseen(peer, notes or []) if n["position"] < seen]
    latest = hello.get("latest_cursor")
    behind = bool(lower) or (type(latest) is int and latest < seen)
    # Without a note nobody knows where the histories part: 0 makes every difference a question for a person.
    base = min([*lower, max(peer.last_cursor, peer.rejoin_base or 0)]) if lower else 0
    return Verdict(behind, base, None if notes is None else (notes[-1]["id"] if notes else ""))


def check(peer: SyncPeer, hello: dict) -> bool:
    """True when the sync must stop. Otherwise remembers the newest restore this desktop now knows about."""
    verdict = judge(peer, hello)
    if not verdict.behind and verdict.restore_id is not None and verdict.restore_id != peer.hub_restore_id:
        peer.hub_restore_id = verdict.restore_id
        peer.save(update_fields=["hub_restore_id"])
    return verdict.behind


def rejoin(peer: SyncPeer, hello: dict) -> None:
    """Prepare the way out described above. Runs in the caller's transaction."""
    verdict = judge(peer, hello)
    if verdict.behind:
        _offer_everything(peer)
        LabelBlock.objects.filter(replica=current_replica().uuid, exhausted_at__isnull=True).update(
            exhausted_at=timezone.now())
        peer.rejoin_base = verdict.base
        peer.last_cursor = peer.hub_position = 0
        peer.hub_restore_id = verdict.restore_id
    peer.status, peer.status_detail = SyncPeer.Status.IDLE, ""
    peer.save(update_fields=["rejoin_base", "last_cursor", "hub_position", "hub_restore_id", "status",
                             "status_detail"])


_OFFER_SQL = (
    "INSERT INTO sync_syncchange (table_name, row_pk, row_uuid, op, origin_replica, changed_at) "
    "SELECT s.table_name, s.row_pk, s.uuid, 'U', CASE WHEN EXISTS (SELECT 1 FROM sync_syncchange c "
    "WHERE c.table_name = s.table_name AND c.row_uuid = s.uuid AND c.origin_replica IS DISTINCT FROM %s::uuid) "
    "THEN %s::uuid ELSE %s::uuid END, now() FROM sync_identity s "
    "WHERE s.deleted_at IS NULL AND s.table_name = %s ORDER BY s.created_at, s.id"
)


def _offer_everything(peer: SyncPeer) -> None:
    """Queue every synced record held here. One that only ever came from the server (it has no entry in this
    computer's outbox: received records are not captured) is queued under the server's id, which is how ``offered``
    tells it from this computer's own work."""
    me, hub = str(current_replica().uuid), str(peer.hub_replica_uuid)
    models = sorted(registry.identity_models(), key=lambda m: (rows.dependency_rank(m), m._meta.db_table))
    with connection.cursor() as cur:
        for model in models:
            cur.execute(_OFFER_SQL, [hub, me, hub, model._meta.db_table])


def offered(peer: SyncPeer, seqs) -> set[int]:
    """Which of these outbox entries only offer the server its own records back (refused ones are not retried)."""
    if peer.rejoin_base is None:
        return set()
    return set(SyncChange.objects.filter(seq__in=list(seqs), origin_replica=peer.hub_replica_uuid)
               .values_list("seq", flat=True))


def edited_since_sent(peer: SyncPeer, changes: list[dict]) -> bool:
    """While everything is read again: does this page hold a record edited here after the last push?"""
    keys = {(c.get("table"), str(c.get("uuid"))) for c in changes}
    unsent = SyncChange.objects.filter(seq__gt=peer.last_pushed_cursor).values_list("table_name", "row_uuid")
    return any((table, str(uid)) in keys for table, uid in unsent)
