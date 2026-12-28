"""Records that already used an item in a case and will not change, reported by other apps.

When use of an item in a case is withdrawn (``review.grants.revoke``), records that already used it stay as they
are: they are immutable. Another app tells the user which of its records those are, with the ``kept`` function of its
``item_uses`` provider. (``register`` here adds one that has nothing to show on screen.)

    kept(proceeding, item: EvidenceItem) -> [{"kind": ..., "label": ..., "detail": ...}]

It is asked about the whole item and gets no user: a version hidden from everyone still counts.
``detail`` is one plain sentence. A provider that raises is skipped (and logged): it never stops the change.
``"blocks_delete": True`` marks a court record (filed, frozen, exhibited) that uses the item. It is information
only: deleting is never refused (``trash.blockers`` lists them). ``"locked": True`` marks one the database will not let
go of, so erasing the item for good fails while it exists.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from . import item_uses

log = logging.getLogger(__name__)

Provider = Callable[..., list[dict]]

_REGISTRY: dict[str, Provider] = {}


def register(name: str, fn: Provider) -> None:
    """Register (or replace) the provider called ``name``. Safe to call again from ready()."""
    if not callable(fn):
        raise TypeError("provider must be callable")
    _REGISTRY[name] = fn


def unregister(name: str) -> None:
    _REGISTRY.pop(name, None)


def _providers() -> list[tuple[str, Provider]]:
    return list({**item_uses.providers("kept"), **_REGISTRY}.items())


def everywhere(item, skip=()) -> list[dict]:
    """Every case's kept uses of ``item``, each with its ``proceeding`` code. Strict: a provider that fails raises,
    so a delete is refused rather than allowed on a partial answer."""
    from django.db.models import Q

    from caseorg_core.cases.models import Proceeding

    cases = Proceeding.objects.filter(
        Q(evidence__evidence_item=item) | Q(grants__acquisition__evidence_item=item)
    ).distinct()
    out: list[dict] = []
    for proceeding in cases:
        for name, fn in _providers():
            if name in skip:
                continue
            out += [{**k, "proceeding": proceeding.code} for k in (fn(proceeding, item) or [])]
    return out


def found(proceeding, item) -> list[dict]:
    """[{kind, label, detail}] from every provider, for ``item`` in ``proceeding``."""
    out: list[dict] = []
    for name, fn in _providers():
        try:
            out += list(fn(proceeding, item) or [])
        except Exception:  # noqa: BLE001 - one app's report must not block the change
            log.exception("Kept-use provider %s failed", name)
    return out
