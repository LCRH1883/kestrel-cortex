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
