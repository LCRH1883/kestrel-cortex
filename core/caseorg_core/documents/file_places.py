"""Where a file is used inside a case, reported by other apps (a draft that quotes it, a binder, a production).

The Diagnostics screen names these beside a file that has a problem. They come from the ``places`` function of an
app's ``item_uses`` provider. (``register`` here adds one that has nothing else to say.) It is called once per case for
a whole list, never once per file:

    places(user, proceeding, version_ids: set[int]) -> {version id: [{"name": ..., "url": ...}]}

``version_ids`` are already limited to what the case may see; the provider applies scope and policy to anything else it
reads. A provider that raises is skipped (and logged): it never breaks the list.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable

from . import item_uses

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


def places(user, proceeding, version_ids: set[int]) -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = {}
    if not version_ids:
        return out
    for name, fn in {**item_uses.providers("places"), **_REGISTRY}.items():
        try:
            found = fn(user, proceeding, version_ids)
        except Exception:  # noqa: BLE001 - one app's answer must not take the list down
            log.exception("File place provider %s failed", name)
            continue
        for version_id, rows in (found or {}).items():
            out.setdefault(version_id, []).extend(rows)
    return out


def by_edition(what: str, url: str, rows: Iterable[tuple[int, int, str, int, int]]) -> dict[int, list[dict]]:
    """One place per binder or production, naming its editions and opening the newest.

    ``rows``: (version id, owner id, owner title, edition number, edition id).
    """
    held: dict[tuple[int, int], tuple[str, dict[int, int]]] = {}
    for version_id, owner_id, title, number, edition_id in rows:
        held.setdefault((version_id, owner_id), (title, {}))[1][number] = edition_id
    out: dict[int, list[dict]] = {}
    for (version_id, _), (title, editions) in sorted(held.items(), key=lambda row: (row[0][0], row[1][0], row[0][1])):
        numbers = sorted(editions)
        word = "edition" if len(numbers) == 1 else "editions"
        out.setdefault(version_id, []).append({
            "name": f"{what} “{title}”, {word} {', '.join(map(str, numbers))}",
            "url": f"{url}?edition={editions[numbers[-1]]}",
        })
    return out
