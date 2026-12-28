"""A newer version of the app, learned from paired computers only: nothing here asks the internet."""

from __future__ import annotations

from datetime import timedelta

from django.utils import timezone

from . import version
from .access import UPDATE_SERVER, can

SEEN_WITHIN = timedelta(days=90)


def newer(user) -> dict | None:
    """On a server, for someone who may update it: the highest version a paired computer runs, when above its own.

    On a desktop: its server's version, when above this app's. Else, while sync waits for this app to be updated, what
    Settings › Sync says about it (``detail``, with an empty ``version``).
    """
    if version.EDITION != "server":
        return _from_server()
    return _from_desktops() if can(user, UPDATE_SERVER) else None


def _from_desktops() -> dict | None:
    from caseorg_core.sync.compat import semver
    from caseorg_core.sync.models import SyncDevice

    own = semver(version.APP_VERSION)
    if own is None:
        return None
    devices = SyncDevice.objects.select_related("user").filter(
        revoked_at__isnull=True, last_seen_at__gte=timezone.now() - SEEN_WITHIN).exclude(app_version="")
    found = [(semver(d.app_version), d) for d in devices if d.is_active]
    best = max((f for f in found if f[0] and f[0] > own), key=lambda f: f[0], default=None)
    if best is None:
        return None
    return {"version": best[1].app_version, "computer": best[1].name, "detail": "", "source": "desktop"}


def _from_server() -> dict | None:
    from caseorg_core.sync.compat import semver
    from caseorg_core.sync.models import SyncPeer

    peer = SyncPeer.objects.filter(pk=1).first()
    if peer is None:
        return None
    found = {"version": "", "computer": peer.hub_name, "detail": "", "source": "server"}
    own, theirs = semver(version.APP_VERSION), semver(peer.hub_version)
    if own and theirs and theirs > own:
        return {**found, "version": peer.hub_version}
    if peer.status == SyncPeer.Status.PAUSED_UPDATE_DESKTOP:
        return {**found, "detail": peer.status_detail or peer.get_status_display()}
    return None
