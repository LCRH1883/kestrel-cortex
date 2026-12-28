"""Product hooks for atomic snapshots and text references.

Some text holds this database's integer ids, e.g. an in-app link ``/c/<code>/authorities?id=12`` inside a
draft. Those numbers mean nothing on another copy. A product module registers a rewriter for such a field:

- ``export_fn(text) -> text`` swaps local ids for sync uuids before the row leaves the hub;
- ``import_fn(text) -> text`` swaps sync uuids back to this copy's ids when the row is applied.

Both must leave anything they cannot resolve untouched. ``core`` never imports product modules, so this
registry is the only link between them (the module registers from its ``AppConfig.ready``).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import NamedTuple

TextFn = Callable[[str], str]

_REWRITERS: dict[tuple[str, str], tuple[TextFn, TextFn]] = {}

# A product can send a sealed collection as one change. Its handler owns the
# manifest checks and the order of writes inside the change's savepoint.
_SNAPSHOTS = {}
_MEMBERS = {}
_CAPABILITIES: dict[str, Callable[[dict], bool]] = {}


def register_capability(name: str, *, required_for: Callable[[dict], bool]) -> None:
    """A receiver must understand these changes before it can acknowledge their page."""
    _CAPABILITIES[name] = required_for


_NEEDED_REFERENCES: set[tuple[str, str]] = set()


def require_reference(model_label: str, *field_names: str) -> None:
    """These fields may be empty, but when a change names a row for one, that row must be here first. Without this, a
    nullable reference to a row that has not arrived is stored as empty."""
    _NEEDED_REFERENCES.update((model_label, name) for name in field_names)


def needs_reference(model_label: str, field_name: str) -> bool:
    return (model_label, field_name) in _NEEDED_REFERENCES


_CAPABILITY_MODELS: dict[str, set[str]] = {}


def require_capability_for_models(name: str, models) -> None:
    """Hold back every change to ``models`` ("app.Model" labels) from a copy that does not advertise ``name``.

    For new synced tables: an older copy has no table for them and would drop their rows while moving its cursor
    past them. Several apps (core and a product module) may add their models to the same capability."""
    known = _CAPABILITY_MODELS.setdefault(name, set())
    known.update(models)
    register_capability(name, required_for=lambda change: change.get("model") in known)


def capability_models(name: str) -> frozenset[str]:
    return frozenset(_CAPABILITY_MODELS.get(name, ()))


def capabilities() -> list[str]:
    return sorted(_CAPABILITIES)


def supports_batch(changes: list[dict], advertised: set[str]) -> bool:
    """Check only serialized, in-scope records. Older peers can continue syncing ordinary pages."""
    return all(name in advertised or not any(requires(change) for change in changes)
               for name, requires in _CAPABILITIES.items())


def register_snapshot(model, handler, *, members):
    _SNAPSHOTS[model] = handler
    for child in members:
        _MEMBERS[child] = handler


def snapshot_handler(model):
    return _SNAPSHOTS.get(model)


def prepare_export(model, obj, event, scope, uuids, change) -> bool:
    if model in _MEMBERS:
        return not _MEMBERS[model].included_in_snapshot(obj)
    handler = snapshot_handler(model)
    return handler is None or handler.prepare(obj, event, scope, uuids, change)


def register_text_rewriter(model_label: str, field_name: str, *, export_fn: TextFn, import_fn: TextFn) -> None:
    """Register (or replace) the rewriter for one text field, e.g. ``("drafts.WorkingRevision", "text")``."""
    _REWRITERS[(model_label, field_name)] = (export_fn, import_fn)


def has_rewriter(model_label: str, field_name: str) -> bool:
    return (model_label, field_name) in _REWRITERS


def _apply(model_label: str, field_name: str, text, which: int):
    pair = _REWRITERS.get((model_label, field_name))
    if pair is None or not isinstance(text, str) or not text:
        return text
    return pair[which](text)


def export_text(model_label: str, field_name: str, text: str) -> str:
    """The text as it should leave this copy (local ids → sync uuids)."""
    return _apply(model_label, field_name, text, 0)


def import_text(model_label: str, field_name: str, text: str) -> str:
    """The text as it should be stored on this copy (sync uuids → local ids)."""
    return _apply(model_label, field_name, text, 1)


class PushComparison(NamedTuple):
    compare: Callable
    protected: Callable
    visible: Callable | None


_PUSH_COMPARISONS = {}
_RECONCILERS = {}


def register_reconciler(model, reconcile):
    """Compare concurrent creation of a shared row independently on multiple devices."""
    _RECONCILERS[model] = reconcile


def reconcile_push(model, current, values, changed, *, matched=False):
    fn = _RECONCILERS.get(model)
    return fn(current, values, changed, matched=matched) if fn else (changed, False)


def register_push_comparison(model, compare, protected, *, visible=None):
    """Customize metadata comparison and identify rows requiring explicit conflict review."""
    _PUSH_COMPARISONS[model] = PushComparison(compare, protected, visible)


def push_comparison(model):
    return _PUSH_COMPARISONS.get(model)


_LINKED_REVIEWS = {}


_PULL_REPLAYS: list[Callable] = []


def register_pull_replay(fn: Callable) -> None:
    """A product callable ``fn(owner)`` run at the start of every pull (``client._pull``).

    It replays changes the product held aside on an earlier pull, for example a link kept apart until a person's
    decision about it arrives. It must be idempotent, use its own transactions and recheck access itself.
    """
    if fn not in _PULL_REPLAYS:
        _PULL_REPLAYS.append(fn)


def pull_replays() -> list[Callable]:
    return list(_PULL_REPLAYS)


def register_linked_review(model, handler):
    """Resolve a decision and the record it created as one reviewed change."""
    _LINKED_REVIEWS[model] = handler


def linked_review(model):
    return _LINKED_REVIEWS.get(model)


class KeepBoth(NamedTuple):
    prepare: Callable[[dict], dict]
    reason: str


_KEEP_BOTH: dict = {}


def register_keep_both(model, prepare: Callable[[dict], dict] | None = None, *, reason: str = "") -> None:
    """A record changed in two places may be kept twice. ``prepare(fields)`` returns the second record's fields (wire
    form) without what only one record may hold. With ``reason`` instead, it may not, and this sentence says why."""
    _KEEP_BOTH[model] = KeepBoth(prepare or dict, reason)


def keep_both(model) -> KeepBoth | None:
    return _KEEP_BOTH.get(model)


Parts = tuple[tuple[str, tuple[str, ...]], ...]
_MERGE_PARTS: dict[type, Parts] = {}


def register_merge_parts(model, parts: Parts = ()) -> None:
    """A record changed in two places may be merged detail by detail. ``parts``: ``(name, fields that move together)``;
    every other field is a detail of its own (``conflict_merge.parts``). Each database rule of the record must fall
    inside one part. Do not register links, copies of files, or filed or frozen work."""
    _MERGE_PARTS[model] = tuple(parts)


def merge_parts(model) -> Parts | None:
    return _MERGE_PARTS.get(model)


def mergeable_models() -> list:
    return list(_MERGE_PARTS)
