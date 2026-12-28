"""Extra columns on the evidence list, added by other apps (e.g. the exhibit number a hearing gave an item).

Core cannot know about hearings or binders, so a product module registers a provider from AppConfig.ready():

    from caseorg_core.documents import item_columns
    item_columns.register("exhibit", my_exhibits)

A provider is called once for a whole list:

    fn(proceeding, items: list[EvidenceItem]) -> {item id: {column key: value}}

``items`` are already limited to what the proceeding may see; the provider applies scope and policy to anything else
it reads. A provider that raises is skipped (and logged): a column never breaks the evidence list.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

log = logging.getLogger(__name__)

Provider = Callable[..., dict[int, dict]]

_REGISTRY: dict[str, Provider] = {}


def register(name: str, fn: Provider) -> None:
    if not callable(fn):
        raise TypeError("provider must be callable")
    _REGISTRY[name] = fn


def unregister(name: str) -> None:
    _REGISTRY.pop(name, None)


def extra(proceeding, items) -> dict[int, dict]:
    items = list(items)
    out: dict[int, dict] = {}
    if not items:
        return out
    for name, fn in list(_REGISTRY.items()):
        try:
            found = fn(proceeding, items)
        except Exception:  # noqa: BLE001 - one app's column must not take the list down
            log.exception("Item column provider %s failed", name)
            continue
        for item_id, values in (found or {}).items():
            out.setdefault(item_id, {}).update(values)
    return out
