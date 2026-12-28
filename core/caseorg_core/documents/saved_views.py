"""Saved evidence views: validate, save, read and import a person's named evidence searches for one case.

A view is a request, never data or permission (``view_models.SavedEvidenceView``). Reading a view resolves its
group item through ``scope`` every time, so an item that was sealed, revoked or trashed since the view was saved
is never named back: the view says its group is unavailable instead. Opening a view then runs the ordinary,
scoped evidence list.

Only list filters are kept: which evidence set, search text, kind, review flag, processing state, "has related
evidence", the group around one item and the order, which may be the person's own (``view_order``).
The open item, its tab, the page and checked rows are not.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from urllib.parse import parse_qsl

from django.db import connection, transaction
from django.utils import timezone

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.cases.models import Proceeding

from . import numbering, scope, view_order
from .view_models import SavedEvidenceView

SIDES = ("court", "privileged", "all")
NAME_MAX = 80
QUERY_MAX = 200
MAX_VIEWS = 200  # per person and case
MAX_IMPORT = 100
CODE = re.compile(r"^[a-z0-9_]{1,40}(,[a-z0-9_]{1,40}){0,4}$")
LABEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,29}$")
CLIENT_KEY = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
FIELDS = ("side", "q", "kind", "flag", "processing", "linked", "related", "tag", "relevance", "sort",
          "reading", "undated", "upload", "order")
TAG_MAX = 60
# Relevance values match review.ReviewDecision.Relevance; "label" (the default order) is never stored.
RELEVANCE = ("unreviewed", "relevant", "potentially_relevant", "not_relevant")
SORTS = ("received", "added", "title", view_order.CUSTOM)
# Evidence › Files view tabs (review.list_views): reading state, no document date, one upload.
READING = ("unreviewed", "part_read")


class ViewError(Exception):
    """A request that cannot be saved; ``status`` is the HTTP answer, the message is plain language."""

    def __init__(self, message: str, status: int = 400, view: SavedEvidenceView | None = None):
        super().__init__(message)
        self.status = status
        self.view = view


# --------------------------------------------------------------------------- definitions


def clean_definition(raw) -> dict:
    """The canonical definition: known keys only, empty values dropped, ``side`` always present."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ViewError("The view's filters must be an object.")
    unknown = sorted(set(raw) - set(FIELDS))
    if unknown:
        raise ViewError(f"Unknown view settings: {', '.join(unknown)}.")
    side = raw.get("side") or "court"
    if side not in SIDES:
        raise ViewError("Choose which evidence the view shows: court, privileged or all.")
    out: dict = {"side": side}
    q = raw.get("q")
    if q is not None:
        if not isinstance(q, str) or len(q.strip()) > QUERY_MAX:
            raise ViewError(f"The search text must be at most {QUERY_MAX} characters.")
        if q.strip():
            out["q"] = q.strip()
    for name in ("kind", "flag", "processing"):
        value = raw.get(name)
        if value in (None, ""):
            continue
        if not isinstance(value, str) or not CODE.match(value):
            raise ViewError(f"The {name} filter is not valid.")
        out[name] = value
    linked = raw.get("linked", False)
    if linked not in (True, False, "1", "", None):
        raise ViewError("'linked' must be true or false.")
    if linked in (True, "1"):
        out["linked"] = True
    related = raw.get("related")
    if related not in (None, ""):
        if not isinstance(related, str) or not LABEL.match(related.strip()):
            raise ViewError("The group must name an evidence label.")
        out["related"] = related.strip()
    tag = raw.get("tag")
    if tag not in (None, ""):
        if not isinstance(tag, str) or not tag.strip() or len(tag.strip()) > TAG_MAX:
            raise ViewError(f"The tag must be a name of at most {TAG_MAX} characters.")
        out["tag"] = tag.strip()
    undated = raw.get("undated", False)
    if undated not in (True, False, "1", "", None):
        raise ViewError("'undated' must be true or false.")
    if undated in (True, "1"):
        out["undated"] = True
    upload = raw.get("upload")
    if upload not in (None, ""):
        if isinstance(upload, bool) or not str(upload).isdigit() or not 0 < int(upload) < 2**63:
            raise ViewError("The upload must be a number.")
        out["upload"] = int(upload)
    for name, allowed in (("relevance", RELEVANCE), ("sort", SORTS), ("reading", READING)):
        value = raw.get(name)
        if value in (None, "") or (name == "sort" and value == "label"):
            continue
        if value not in allowed:
            raise ViewError(f"The {name} setting is not valid.")
        out[name] = value
    if out.get("sort") == view_order.CUSTOM:
        try:
            out["order"] = view_order.clean(raw.get("order"))
        except view_order.OrderError as exc:
            raise ViewError(str(exc)) from exc
    return out


def definition_from_query(filters: str) -> dict:
    """A definition from the query string a browser kept before views moved into the database."""
    if not isinstance(filters, str) or len(filters) > 1000:
        raise ViewError("The saved filters are not valid.")
    params = dict(parse_qsl(filters, keep_blank_values=False))
    raw = {"side": params.get("view") or "court"}
    for name in ("q", "kind", "flag", "processing", "related", "tag", "relevance", "sort"):
        if params.get(name):
            raw[name] = params[name]
    raw["linked"] = params.get("linked") == "1"
    return clean_definition(raw)


def _canonical(definition: dict) -> str:
    return json.dumps(definition, sort_keys=True, separators=(",", ":"))


def content_key(kind: str, name: str, definition: dict) -> str:
    """The same name and filters give the same key on every copy, so sync merges them into one view."""
    text = "\0".join((kind, name.strip().lower(), _canonical(definition)))
    return hashlib.sha256(text.encode()).hexdigest()


def clean_name(raw) -> str:
    name = raw.strip() if isinstance(raw, str) else ""
    if not name:
        raise ViewError("Name the view.")
    if len(name) > NAME_MAX:
        raise ViewError(f"A view name can be at most {NAME_MAX} characters.")
    return name


# --------------------------------------------------------------------------- reading


def live_views(user, proceeding: Proceeding):
    # Views of other lists share the table and carry a surface (``platform.saved_views``); they are not evidence views.
    return SavedEvidenceView.objects.filter(owner=user, proceeding=proceeding, deleted_at__isnull=True).exclude(
        definition__has_key="surface")


def _visible_groups(proceeding: Proceeding, labels: set[str]) -> dict[str, str]:
    """{saved label: current label} for group items this case may see now (old labels follow the item)."""
    if not labels:
        return {}
    visible = scope.visible_items(proceeding).filter(area=numbering.EVIDENCE_AREA, trashed_at__isnull=True)
    found = dict(visible.filter(label__in=labels).values_list("label", "label"))
    missing = labels - set(found)
    if missing:
        for alias, label in visible.filter(label_aliases__label__in=missing).values_list(
                "label_aliases__label", "label"):
            found.setdefault(alias, label)
    return found


def payloads(user, proceeding: Proceeding, views=None) -> list[dict]:
    """The person's views for the case, each re-checked against what the case may see right now."""
    views = list(live_views(user, proceeding) if views is None else views)
    orders = [value for v in views for value in v.definition.get("order") or ()]
    named = view_order.resolve(view_order.EVIDENCE, proceeding, dict.fromkeys(orders)) if orders else {}
    groups = _visible_groups(proceeding, {v.definition.get("related") for v in views if v.definition.get("related")})
    out = []
    for view in views:
        definition = dict(view.definition or {})
        unavailable = []
        if "order" in definition:
            definition["order"] = [named[value] for value in definition["order"] if value in named]
        related = definition.get("related")
        if related:
            if related in groups:
                definition["related"] = groups[related]
            else:
                # Never name an item the case may no longer see.
                definition.pop("related")
                unavailable.append("related")
        out.append({
            "id": view.pk,
            "name": view.name,
            "definition": definition,
            "unavailable": unavailable,
            "revision": view.revision,
            "updated_at": view.updated_at,
        })
    out.sort(key=lambda p: (p["name"].lower(), p["id"]))
    return out


# --------------------------------------------------------------------------- writing


def _serialize(user, proceeding: Proceeding) -> None:
    """One write at a time per person and case (two tabs, or an import racing a save, even with no rows yet)."""
    if connection.vendor == "postgresql":
        with connection.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [f"evidence-views:{user.pk}:{proceeding.pk}"])


def _check_unique(user, proceeding, name: str, definition: dict, exclude: int | None = None) -> None:
    others = live_views(user, proceeding)
    if exclude is not None:
        others = others.exclude(pk=exclude)
    same_name = others.filter(name__iexact=name).first()
    if same_name is not None:
        raise ViewError("You already have a view with this name. Choose a different name.", 409, same_name)
    for other in others.only("pk", "name", "definition"):
        if other.definition == definition:
            raise ViewError(f"These filters are already saved as “{other.name}”.", 409, other)


def _check_group(proceeding: Proceeding, definition: dict) -> dict:
    """A new or changed group must be an item this case may see; it is stored under its current label."""
    related = definition.get("related")
    if not related:
        return definition
    current = _visible_groups(proceeding, {related}).get(related)
    if current is None:
        raise ViewError("The group's evidence item is not available in this case.")
    return {**definition, "related": current}


def _keep_order(proceeding: Proceeding, definition: dict, before: dict | None = None) -> dict:
    """The person's own order as portable ids, which mean the same items on every copy."""
    if "order" not in definition:
        return definition
    order = view_order.store(view_order.EVIDENCE, proceeding, definition["order"], (before or {}).get("order") or ())
    if not order:
        raise ViewError("None of the items in this order are in this case.")
    return {**definition, "order": order}


def _logged(definition: dict) -> dict:
    """The activity log keeps how many items an own order holds, not the list."""
    return {**definition, "order": len(definition["order"])} if "order" in definition else definition


@transaction.atomic
def create_view(user, proceeding: Proceeding, *, name, definition, client_key=None) -> tuple[SavedEvidenceView, bool]:
    """(view, created). A retry with the same ``client_key`` returns the view it already made."""
    _serialize(user, proceeding)
    name = clean_name(name)
    definition = _keep_order(proceeding, _check_group(proceeding, clean_definition(definition)))
    if client_key is not None and (not isinstance(client_key, str) or not CLIENT_KEY.match(client_key)):
        raise ViewError("The request key is not valid.")
    mine = SavedEvidenceView.objects.select_for_update().filter(owner=user, proceeding=proceeding)
    if client_key:
        retried = mine.filter(client_key=client_key).first()
        if retried is not None:
            if retried.deleted_at is not None:
                raise ViewError("This view was deleted.", 410)
            return retried, False
    if live_views(user, proceeding).count() >= MAX_VIEWS:
        raise ViewError(f"A case can have at most {MAX_VIEWS} saved views. Delete some first.")
    _check_unique(user, proceeding, name, definition)
    key = client_key or content_key("view", name, definition)
    if mine.filter(client_key=key).exists():
        key = uuid.uuid4().hex  # the same view was saved and deleted before: this one is new
    view = SavedEvidenceView.objects.create(owner=user, proceeding=proceeding, name=name, definition=definition,
                                            client_key=key)
    audit.record(user, actions.EVIDENCE_VIEW_SAVED, target=("evidence_view", view.pk, name), proceeding=proceeding,
                 detail={"definition": _logged(definition)})
    return view, True


def _locked(user, proceeding: Proceeding, view_id: int) -> SavedEvidenceView:
    view = live_views(user, proceeding).select_for_update().filter(pk=view_id).first()
    if view is None:
        raise ViewError("This view no longer exists. It may have been deleted on another device.", 404)
    return view


@transaction.atomic
def update_view(user, proceeding: Proceeding, view_id: int, *, revision, name=None, definition=None) -> SavedEvidenceView:
    _serialize(user, proceeding)
    view = _locked(user, proceeding, view_id)
    if revision != view.revision:
        raise ViewError("This view changed on another device or tab. Check it and try again.", 409, view)
    new_name = clean_name(name) if name is not None else view.name
    new_definition = view.definition
    if definition is not None:
        new_definition = clean_definition(definition)
        if new_definition.get("related") != view.definition.get("related"):
            new_definition = _check_group(proceeding, new_definition)
        new_definition = _keep_order(proceeding, new_definition, view.definition)
    if new_name == view.name and new_definition == view.definition:
        return view
    _check_unique(user, proceeding, new_name, new_definition, exclude=view.pk)
    before = {"name": view.name, "definition": _logged(view.definition)}
    view.name, view.definition, view.revision = new_name, new_definition, view.revision + 1
    view.save(update_fields=["name", "definition", "revision", "updated_at"])
    audit.record(user, actions.EVIDENCE_VIEW_CHANGED, target=("evidence_view", view.pk, view.name),
                 proceeding=proceeding, detail={"before": before, "name": view.name,
                                               "definition": _logged(view.definition)})
    return view


@transaction.atomic
def delete_view(user, proceeding: Proceeding, view_id: int) -> None:
    """Deleting keeps the row with a tombstone, so sync and later imports never bring it back."""
    _serialize(user, proceeding)
    view = live_views(user, proceeding).select_for_update().filter(pk=view_id).first()
    if view is None:
        return  # already deleted, here or on another device
    view.deleted_at = timezone.now()
    view.revision += 1
    view.save(update_fields=["deleted_at", "revision", "updated_at"])
    audit.record(user, actions.EVIDENCE_VIEW_DELETED, target=("evidence_view", view.pk, view.name),
                 proceeding=proceeding)


@transaction.atomic
def import_views(user, proceeding: Proceeding, entries) -> dict:
    """Move views a browser kept for this case into the database. Safe to repeat, from any browser.

    Each entry is ``{"name", "filters"}`` as the browser stored it. An entry already imported, or whose filters
    match any view the person has had in the case (even one deleted since), is skipped: nothing deleted comes back. A name taken by a different view gets a number.
    The group item is not checked here: the browser saved it, and reading the view hides it if it is unavailable.
    """
    if not isinstance(entries, list) or len(entries) > MAX_IMPORT:
        raise ViewError(f"Send a list of at most {MAX_IMPORT} views.")
    _serialize(user, proceeding)
    mine = SavedEvidenceView.objects.select_for_update().filter(owner=user, proceeding=proceeding)
    known = set(mine.values_list("client_key", flat=True))
    imported, skipped, invalid = [], 0, 0
    for entry in entries:
        try:
            name = clean_name(entry.get("name") if isinstance(entry, dict) else None)
            definition = definition_from_query(entry.get("filters"))
        except ViewError:
            invalid += 1
            continue
        key = content_key("import", name, definition)
        if key in known:
            skipped += 1
            continue
        known.add(key)
        if mine.filter(definition=definition).exists():
            skipped += 1  # the same filters are saved (or were deleted), under any name
            continue
        live = live_views(user, proceeding)
        if live.count() >= MAX_VIEWS:
            invalid += 1
            continue
        unique, n = name, 2
        while live.filter(name__iexact=unique).exists():
            suffix = f" ({n})"
            unique, n = name[:NAME_MAX - len(suffix)] + suffix, n + 1
        view = SavedEvidenceView.objects.create(owner=user, proceeding=proceeding, name=unique,
                                                definition=definition, client_key=key)
        imported.append(view.name)
    if imported:
        audit.record(user, actions.EVIDENCE_VIEWS_IMPORTED, target=("proceeding", proceeding.pk, proceeding.code),
                     proceeding=proceeding, detail={"names": imported})
    return {"imported": len(imported), "skipped": skipped, "invalid": invalid}
