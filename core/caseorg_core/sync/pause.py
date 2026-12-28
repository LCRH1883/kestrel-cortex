"""Pausing this desktop's sync, by a person (Settings → Sync).

A pause is not a disconnect: the pairing, the reserved evidence numbers and the place reached on both sides stay. While
it lasts nothing is sent to or asked of the server. Changes made here wait in the outbox, which is never pruned, and go
up first when sync resumes. A pause with an end time ends by itself at the next background run; one without stays until
a person resumes.
"""

from __future__ import annotations

from collections import Counter

from django.db.models import Q
from django.utils import timezone

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent

from . import rows
from .export_scope import ExportScope
from .models import SyncChange, SyncPeer

DETAIL = "Sync is paused on this computer. Resume it to send and receive changes."
WAITING_MOST = 1000  # counted up to here; more is shown as "more than 1,000"
_READ_MOST = 5000
NOT_PAUSED = {"paused_at": None, "paused_until": None, "paused_by": None}


def _on(now):
    return Q(paused_at__isnull=False) & (Q(paused_until__isnull=True) | Q(paused_until__gt=now))


def active() -> bool:
    """Whether sync must not run now (read again from the database: a pause can start while a sync is running)."""
    return SyncPeer.objects.filter(_on(timezone.now()), pk=1).exists()


def end_if_over() -> None:
    SyncPeer.objects.filter(pk=1, paused_until__lte=timezone.now()).update(**NOT_PAUSED)


def state(peer: SyncPeer, user=None) -> dict | None:
    if peer.paused_at is None or (peer.paused_until and peer.paused_until <= timezone.now()):
        return None
    by = peer.paused_by
    return {"since": peer.paused_at, "until": peer.paused_until, "by": by.get_username() if by else None,
            "by_you": bool(by and user is not None and by.pk == user.pk)}


def start(user, until=None) -> bool:
    """Pause until a time, or until someone resumes. False when this computer has no server."""
    changed = SyncPeer.objects.filter(pk=1).update(paused_at=timezone.now(), paused_until=until, paused_by=user)
    if changed:
        audit.record(user, actions.SYNC_PAUSED, target=_target(),
                     detail={"until": until.isoformat() if until else None})
    return bool(changed)


def resume(user) -> bool:
    changed = SyncPeer.objects.filter(pk=1, paused_at__isnull=False).update(**NOT_PAUSED)
    if changed:
        audit.record(user, actions.SYNC_RESUMED, target=_target())
    return bool(changed)


def _target():
    peer = SyncPeer.objects.get(pk=1)
    return ("sync_peer", 1, peer.hub_name or peer.server_url)


def waiting(peer: SyncPeer, user) -> dict:
    """How many records changed here wait to be sent, by kind. Judged by the same rules as sending, so what stays on
    this computer ("not for court", sealed, a case that is not synced) is not counted. The queries depend on the number
    of kinds, never on the number of changes."""
    from .client import NO_CASES  # the client asks this module whether it may run

    chosen = None if peer.sync_all_cases else {str(u) for u in peer.selected_proceeding_uuids or []} or {NO_CASES}
    scope = ExportScope(user, chosen, personal_only=False)
    events = list(SyncChange.objects.filter(seq__gt=peer.last_pushed_cursor).exclude(
        table_name=AuditEvent._meta.db_table).order_by("seq").values_list("table_name", "row_pk", "row_uuid", "op")[:_READ_MOST])
    last: dict[str, dict] = {}
    for table, pk, row_uuid, op in events:
        last.setdefault(table, {})[row_uuid] = (pk, op)
    kinds: Counter = Counter()
    for table, found in last.items():
        model = rows.model_for_table(table)
        if model is None:
            continue
        gone = sum(1 for _, op in found.values() if op == SyncChange.Op.DELETE)
        pks = {model._meta.pk.to_python(pk) for pk, op in found.values() if op != SyncChange.Op.DELETE}
        live = set(model._base_manager.filter(pk__in=pks).values_list("pk", flat=True)) if pks else set()
        count = gone + (len(scope.allowed(model, live)) if live else 0)
        if count:
            kinds[str(model._meta.verbose_name_plural)] += count
    total = sum(kinds.values())
    return {"count": min(total, WAITING_MOST), "more": total > WAITING_MOST or len(events) == _READ_MOST,
            "kinds": [{"kind": kind, "count": n} for kind, n in kinds.most_common()]}
