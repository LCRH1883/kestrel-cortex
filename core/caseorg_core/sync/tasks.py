"""Background entry points for sync (Django Q). Keep these names: queued and scheduled jobs refer to them."""

from __future__ import annotations

BACKGROUND_SCHEDULE = "sync-with-server"
BACKGROUND_MINUTES = 2
MAX_ROUNDS = 20  # one background run catches up at most this many full sync rounds


def run_sync_pull_task() -> dict:
    """Sync with the paired server once: send this copy's changes, then pull (``client.sync_once``).

    The name says "pull" for the jobs already queued or scheduled under it; since S4 it syncs both ways.
    Does nothing on an unpaired copy.
    """
    from .client import sync_once

    return sync_once()


def run_background_sync() -> dict:
    """The every-few-minutes sync of a paired desktop (and the first sync right after pairing).

    Does nothing on an unpaired copy or the server. While the server is restarting or being updated
    the peer is marked offline and this simply runs again at the next interval; it never disconnects.
    """
    from .client import sync_once
    from .models import Replica, SyncPeer

    if not SyncPeer.objects.filter(pk=1).exists() or not Replica.objects.filter(
            pk=1, role=Replica.Role.SPOKE).exists():
        return {"status": "unpaired"}
    result: dict = {}
    for _ in range(MAX_ROUNDS):
        result = sync_once()
        if not result.get("has_more"):
            break
    return result
