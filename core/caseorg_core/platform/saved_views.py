"""Saved views for any list screen, keyed by surface (events, files, people, cases, transcripts).

A view is a person's named request for one case's list: filter rows, columns (order, widths, pinned), sort, row
height, search text and whether it opens first (starred). It is never data or permission: opening it runs the
ordinary list under the scope and policy in force at that moment.

Storage (expand first, contract later): views are rows of the existing ``documents.SavedEvidenceView`` with
``definition["surface"]`` set. Evidence views have no surface and keep working unchanged (``documents.saved_views``
leaves surfaced rows out). They therefore sync exactly as evidence views do (``sync/registry.py``): personal to
their owner, tombstoned on delete, and the same view saved on two copies becomes one (``client_key``). A receiver
that predates surfaced views is not sent them (capability ``saved-views-surface-v1``), so it never shows an events
view in its evidence list.

A list registers its surface once (``register_surface``) with the fields it can filter on, its columns and sorts, and
how its rows are named when a person may put them in their own order (``documents.view_order``).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from django.db import connection, transaction
from django.utils import timezone

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import view_order
from caseorg_core.documents.saved_views import CLIENT_KEY, MAX_VIEWS, QUERY_MAX, ViewError, clean_name, content_key
from caseorg_core.documents.view_models import SavedEvidenceView

from . import filter_rows

CAPABILITY = "saved-views-surface-v1"
DENSITIES = ("comfortable", "compact")
WIDTH_MIN, WIDTH_MAX = 40, 1200


@dataclass(frozen=True)
class Surface:
    name: str
    fields: dict[str, str]  # filter field -> label
    columns: tuple[str, ...]
    sorts: tuple[str, ...]
    ordered: view_order.OrderedRows | None = None  # set when a person may put the rows in their own order


_SURFACES: dict[str, Surface] = {}


def register_surface(name: str, *, fields: dict[str, str], columns: tuple[str, ...], sorts: tuple[str, ...],
                     ordered: view_order.OrderedRows | None = None) -> None:
    _SURFACES[name] = Surface(name, dict(fields), tuple(columns),
                              tuple(sorts) + ((view_order.CUSTOM,) if ordered else ()), ordered)


def surface(name) -> Surface:
    found = _SURFACES.get(name) if isinstance(name, str) else None
    if found is None:
        raise ViewError("This list has no saved views.", 404)
    return found


def has_surface(change: dict) -> bool:
    """Sync capability test: a saved view that belongs to a list other than evidence."""
    if change.get("model") != SavedEvidenceView._meta.label:
        return False
    definition = (change.get("fields") or {}).get("definition")
    return isinstance(definition, dict) and "surface" in definition


# --------------------------------------------------------------------------- definitions


def _keys(raw, allowed: tuple[str, ...], what: str) -> list[str]:
    if raw in (None, []):
        return []
    if not isinstance(raw, list) or any(k not in allowed for k in raw):
        raise ViewError(f"The view names {what} this list does not have.")
    return list(dict.fromkeys(raw))


def clean_definition(found: Surface, raw) -> dict:
    """The canonical definition: known keys only, defaults dropped, ``surface`` always present."""
    raw = {} if raw is None else raw
    if not isinstance(raw, dict):
        raise ViewError("The view's settings must be an object.")
    known = {"surface", "filters", "columns", "widths", "pinned", "sort", "density", "starred", "q", "order"}
    unknown = sorted(set(raw) - known)
    if unknown:
        raise ViewError(f"Unknown view settings: {', '.join(unknown)}.")
    if raw.get("surface", found.name) != found.name:
        raise ViewError("The view belongs to another list.")
    out: dict = {"surface": found.name}
    try:
        filters = filter_rows.clean(raw.get("filters"), found.fields)
    except filter_rows.FilterError as exc:
        raise ViewError(str(exc)) from exc
    if filters:
        out["filters"] = filters
    columns = _keys(raw.get("columns"), found.columns, "columns")
    if columns:
        out["columns"] = columns
    widths = raw.get("widths") or {}
    if not isinstance(widths, dict) or any(
        k not in found.columns or isinstance(v, bool) or not isinstance(v, int) or not WIDTH_MIN <= v <= WIDTH_MAX
        for k, v in widths.items()
    ):
        raise ViewError(f"Column widths must be between {WIDTH_MIN} and {WIDTH_MAX} pixels.")
    if widths:
        out["widths"] = dict(sorted(widths.items()))
    pinned = _keys(raw.get("pinned"), found.columns, "pinned columns")
    if pinned:
        out["pinned"] = pinned
    sort = raw.get("sort")
    if sort not in (None, ""):
        if sort not in found.sorts:
            raise ViewError("Choose a sort order from the list.")
        out["sort"] = sort
        if sort == view_order.CUSTOM:
            try:
                out["order"] = view_order.clean(raw.get("order"))
            except view_order.OrderError as exc:
                raise ViewError(str(exc)) from exc
    density = raw.get("density")
    if density not in (None, "", "comfortable"):
        if density not in DENSITIES:
            raise ViewError("Row height is compact or comfortable.")
        out["density"] = density
    if raw.get("starred") not in (None, False, True):
        raise ViewError("'starred' must be true or false.")
    if raw.get("starred"):
        out["starred"] = True
    q = raw.get("q")
    if q not in (None, ""):
        if not isinstance(q, str) or len(q.strip()) > QUERY_MAX:
            raise ViewError(f"The search text must be at most {QUERY_MAX} characters.")
        if q.strip():
            out["q"] = q.strip()
    return out


def _comparable(definition: dict) -> dict:
    return {k: v for k, v in definition.items() if k != "starred"}


# --------------------------------------------------------------------------- reading


def live_views(user, proceeding: Proceeding, name: str):
    return SavedEvidenceView.objects.filter(owner=user, proceeding=proceeding, deleted_at__isnull=True,
                                            definition__surface=name)


def payload(view: SavedEvidenceView) -> dict:
    definition = view.definition
    if "order" in definition:
        found = surface(definition["surface"])
        named = view_order.resolve(found.ordered, view.proceeding, definition["order"]) if found.ordered else {}
        definition = {**definition, "order": list(named.values())}
    return {"id": view.pk, "name": view.name, "definition": definition, "revision": view.revision,
            "starred": bool(view.definition.get("starred")), "updated_at": view.updated_at}


def payloads(user, proceeding: Proceeding, name: str) -> list[dict]:
    surface(name)
    out = [payload(v) for v in live_views(user, proceeding, name).select_related("proceeding")]
    out.sort(key=lambda p: (not p["starred"], p["name"].lower(), p["id"]))
    return out


# --------------------------------------------------------------------------- writing


def _serialize(user, proceeding: Proceeding) -> None:
    """One write at a time per person and case; the same lock as evidence views (they share a table)."""
    if connection.vendor == "postgresql":
        with connection.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [f"evidence-views:{user.pk}:{proceeding.pk}"])


def _keep_order(found: Surface, proceeding: Proceeding, definition: dict, before: dict | None = None) -> dict:
    """The person's own order as portable ids, which mean the same rows on every copy."""
    if "order" not in definition:
        return definition
    order = view_order.store(found.ordered, proceeding, definition["order"], (before or {}).get("order") or ())
    if not order:
        raise ViewError("None of the rows in this order are in this case.")
    return {**definition, "order": order}


def _check_unique(user, proceeding, name: str, definition: dict, exclude: int | None = None) -> None:
    others = live_views(user, proceeding, definition["surface"])
    if exclude is not None:
        others = others.exclude(pk=exclude)
    same_name = others.filter(name__iexact=name).first()
    if same_name is not None:
        raise ViewError("You already have a view with this name. Choose a different name.", 409)
    for other in others.only("pk", "name", "definition"):
        if _comparable(other.definition) == _comparable(definition):
            raise ViewError(f"These settings are already saved as “{other.name}”.", 409)


def _unstar_others(user, proceeding, definition: dict, keep: int) -> None:
    """Only one view per list opens first."""
    if not definition.get("starred"):
        return
    for other in live_views(user, proceeding, definition["surface"]).exclude(pk=keep).select_for_update():
        if other.definition.get("starred"):
            other.definition = {k: v for k, v in other.definition.items() if k != "starred"}
            other.revision += 1
            other.save(update_fields=["definition", "revision", "updated_at"])


@transaction.atomic
def create_view(user, proceeding: Proceeding, name: str, *, title, definition, client_key=None):
    """(view, created). A retry with the same ``client_key`` returns the view it already made."""
    found = surface(name)
    _serialize(user, proceeding)
    title = clean_name(title)
    definition = _keep_order(found, proceeding, clean_definition(found, definition))
    if client_key is not None and (not isinstance(client_key, str) or not CLIENT_KEY.match(client_key)):
        raise ViewError("The request key is not valid.")
    mine = SavedEvidenceView.objects.select_for_update().filter(owner=user, proceeding=proceeding)
    if client_key:
        retried = mine.filter(client_key=client_key).first()
        if retried is not None:
            if retried.deleted_at is not None:
                raise ViewError("This view was deleted.", 410)
            return retried, False
    if live_views(user, proceeding, name).count() >= MAX_VIEWS:
        raise ViewError(f"A list can have at most {MAX_VIEWS} saved views. Delete some first.")
    _check_unique(user, proceeding, title, definition)
    key = client_key or content_key(f"view:{name}", title, definition)
    if mine.filter(client_key=key).exists():
        key = uuid.uuid4().hex  # the same view was saved and deleted before: this one is new
    view = SavedEvidenceView.objects.create(owner=user, proceeding=proceeding, name=title, definition=definition,
                                            client_key=key)
    _unstar_others(user, proceeding, definition, view.pk)
    return view, True


def _locked(user, proceeding: Proceeding, name: str, view_id: int) -> SavedEvidenceView:
    view = live_views(user, proceeding, name).select_for_update().filter(pk=view_id).first()
    if view is None:
        raise ViewError("This view no longer exists. It may have been deleted on another device.", 404)
    return view


@transaction.atomic
def update_view(user, proceeding: Proceeding, name: str, view_id: int, *, revision, title=None,
                definition=None) -> SavedEvidenceView:
    found = surface(name)
    _serialize(user, proceeding)
    view = _locked(user, proceeding, name, view_id)
    if revision != view.revision:
        raise ViewError("This view changed on another device or tab. Check it and try again.", 409)
    new_title = clean_name(title) if title is not None else view.name
    new_definition = view.definition
    if definition is not None:
        new_definition = _keep_order(found, proceeding, clean_definition(found, definition), view.definition)
    if new_title == view.name and new_definition == view.definition:
        return view
    if new_title != view.name or _comparable(new_definition) != _comparable(view.definition):
        _check_unique(user, proceeding, new_title, new_definition, exclude=view.pk)
    view.name, view.definition, view.revision = new_title, new_definition, view.revision + 1
    view.save(update_fields=["name", "definition", "revision", "updated_at"])
    _unstar_others(user, proceeding, new_definition, view.pk)
    return view


@transaction.atomic
def delete_view(user, proceeding: Proceeding, name: str, view_id: int) -> None:
    """Deleting keeps the row with a tombstone, so sync and later imports never bring it back."""
    surface(name)
    _serialize(user, proceeding)
    view = live_views(user, proceeding, name).select_for_update().filter(pk=view_id).first()
    if view is None:
        return
    view.deleted_at = timezone.now()
    view.revision += 1
    view.save(update_fields=["deleted_at", "revision", "updated_at"])
