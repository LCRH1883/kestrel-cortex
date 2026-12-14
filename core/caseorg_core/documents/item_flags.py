"""Extra badges on evidence items, added by other apps.

The review badges of an item (privilege, restriction, family notice) come from ``review.policy``. Another app can add
its own, for what only it knows about an item. Register from your AppConfig.ready():

    from caseorg_core.documents import item_flags
    item_flags.register("my_kind", my_flags)

A provider is called once for a whole list, never once per item:

    fn(proceeding, items: list[EvidenceItem]) -> {item id: [{"code": ..., "label": ...}]}

``items`` are already limited to what the proceeding may see; the provider applies scope and policy to anything else
it reads. A provider that raises is skipped (and logged): a badge never breaks the evidence list.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

log = logging.getLogger(__name__)

Provider = Callable[..., dict[int, list[dict]]]

_REGISTRY: dict[str, Provider] = {}


def register(name: str, fn: Provider) -> None:
    """Register (or replace) the provider called ``name``. Safe to call again from ready()."""
    if not callable(fn):
        raise TypeError("provider must be callable")
    _REGISTRY[name] = fn


def unregister(name: str) -> None:
    _REGISTRY.pop(name, None)


def extra(proceeding, items) -> dict[int, list[dict]]:
    """{item id: [{code, label}]} from every provider, for these items of ``proceeding``."""
    items = list(items)
    out: dict[int, list[dict]] = {}
    if not items:
        return out
    for name, fn in list(_REGISTRY.items()):
        try:
            found = fn(proceeding, items)
        except Exception:  # noqa: BLE001 - one app's badge must not take the list down
            log.exception("Item flag provider %s failed", name)
            continue
        for item_id, flags in (found or {}).items():
            out.setdefault(item_id, []).extend(flags)
    return out
