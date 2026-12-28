"""Mutable rows whose copies merge instead of conflicting: how an incoming change is combined with this copy's row.

Most ``mutable`` rows take the other copy's values, and on the hub a concurrent edit is a ``SyncConflict``. A model
listed in ``RULES`` never conflicts: both the spoke's apply (``applier._upsert``) and the hub's push check
(``push._Change.run``) write ``merge(label, current, incoming)``, which keeps what both copies know.

- ``review.PageView`` (pages a person has seen): the union of the pages, the higher ``last_page`` and the later
  ``updated_at``. Reading on two devices while apart only ever adds pages.

``current`` and ``incoming`` are ``{attname: value}``; the result is what to write.
"""

from __future__ import annotations


def _pages(value) -> set[int]:
    if not isinstance(value, list):
        return set()
    return {v for v in value if isinstance(v, int) and not isinstance(v, bool) and v >= 1}


def _later(a, b):
    if a is None:
        return b
    if b is None:
        return a
    return max(a, b)


def _page_view(current: dict, incoming: dict) -> dict:
    out = dict(incoming)
    if "pages" in incoming:
        out["pages"] = sorted(_pages(current.get("pages")) | _pages(incoming["pages"]))
    if "last_page" in incoming:
        out["last_page"] = _later(current.get("last_page"), incoming["last_page"])
    if "updated_at" in incoming:
        out["updated_at"] = _later(current.get("updated_at"), incoming["updated_at"])
    return out


RULES = {
    "review.PageView": _page_view,
}


def merges(label: str) -> bool:
    """True when this model's copies merge (never a conflict)."""
    return label in RULES


def merge(label: str, current: dict, incoming: dict) -> dict:
    """The values to write over ``current`` (unchanged ``incoming`` for models without a rule)."""
    rule = RULES.get(label)
    return rule(current, incoming) if rule else incoming
