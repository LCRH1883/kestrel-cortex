"""Saved map views (relationship maps and proof maps): a private, stored request plus where the user put the nodes.

A view stores roots, compared cases and filters,
never data and never permission: opening it re-runs the projection under the
scope in force at that moment. Positions are presentation only. A view is
private to its owner and to the proceeding it was saved in; anyone else's view
answers 404 exactly like a missing one.

``kind`` is ``relationship`` (the default) or ``proof``. A proof view
stores ``{"scope": {"kind", "id"}, "challenges", "depth", "direction"}``; the
proof endpoint returns its positions only for nodes in the response. The kind
is fixed when the view is created (inferred from a config with ``scope`` when
not given).
"""

from __future__ import annotations

import math
import re

from django.db import transaction

from caseorg_core.cases.models import Proceeding

from ..models import GraphLayoutPosition, GraphView
from .common import AnalysisError, bump, check_revision

NODE_ID = re.compile(r"^(claim|element|prop|event|incident|use|anchor|party|pin):\d+$")
PROOF_NODE_ID = re.compile(r"^(use|anchor|prop|inference|element|claim|argument|challenge|pin|relief|ruling):\d+$")
KINDS = (GraphView.Kind.RELATIONSHIP, GraphView.Kind.PROOF)
PROOF_SCOPES = ("argument", "claim", "element", "inference")
PROOF_MAX_DEPTH = 6
FAMILIES = ("issue", "provenance", "support", "participation", "timeline", "causal", "membership")
MAX_ROOTS = 50
MAX_POSITIONS = 500
DISPLAY_FILTERS = frozenset({"party", "side", "element", "dateFrom", "dateTo", "evidenceType", "sourceStatus", "group"})
DEFAULTS = {
    "roots": [],
    "compare": [],
    "mode": "union",
    "depth": 1,
    "families": list(FAMILIES),
    "review": "all",
    "include_rejected": False,
}
PROOF_DEFAULTS = {
    "scope": None,
    "challenges": True,
    "depth": 3,
    "direction": "DOWN",
}


def _str_list(value, name: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise AnalysisError(f"'{name}' must be a list of strings.")
    return list(dict.fromkeys(v.strip() for v in value))


def clean_proof_config(config) -> dict:
    """Validate a proof-map view request. Shape only: the scope is resolved (and permission checked) on read."""
    if config is None:
        config = {}
    if not isinstance(config, dict):
        raise AnalysisError("The view settings must be an object.")
    unknown = sorted(set(config) - set(PROOF_DEFAULTS))
    if unknown:
        raise AnalysisError(f"Unknown view settings: {', '.join(unknown)}.")
    out = dict(PROOF_DEFAULTS)
    scope = config.get("scope")
    if not isinstance(scope, dict) or set(scope) - {"kind", "id"} or scope.get("kind") not in PROOF_SCOPES:
        raise AnalysisError("A proof view needs a scope: {kind: argument|claim|element|inference, id}.")
    sid = scope.get("id")
    if scope["kind"] in ("argument", "element"):
        if isinstance(sid, str) and sid.isdigit():
            sid = int(sid)
        if isinstance(sid, bool) or not isinstance(sid, int) or sid < 1:
            raise AnalysisError("The scope id must be a record number.")
    else:
        if not isinstance(sid, str) or not sid.strip() or len(sid.strip()) > 20:
            raise AnalysisError("The scope id must be a local id such as 'A12' or 'I1'.")
        sid = sid.strip()
    out["scope"] = {"kind": scope["kind"], "id": sid}
    if "challenges" in config:
        if not isinstance(config["challenges"], bool):
            raise AnalysisError("'challenges' must be true or false.")
        out["challenges"] = config["challenges"]
    if "depth" in config:
        depth = config["depth"]
        if isinstance(depth, bool) or not isinstance(depth, int) or not 0 <= depth <= PROOF_MAX_DEPTH:
            raise AnalysisError(f"Depth must be a whole number from 0 to {PROOF_MAX_DEPTH}.")
        out["depth"] = depth
    if "direction" in config:
        if config["direction"] not in ("DOWN", "RIGHT"):
            raise AnalysisError("Direction must be 'DOWN' or 'RIGHT'.")
        out["direction"] = config["direction"]
    return out


def _kind(value) -> str:
    if value not in KINDS:
        raise AnalysisError("Kind must be 'relationship' or 'proof'.")
    return str(value)


def clean_config(proceeding: Proceeding, config, kind: str = GraphView.Kind.RELATIONSHIP) -> dict:
    """Validate a saved-view request and return it complete (defaults filled in).

    Allowed keys only; it describes what to ask for, so nothing here is data.
    """
    if kind == GraphView.Kind.PROOF:
        return clean_proof_config(config)
    if config is None:
        config = {}
    if not isinstance(config, dict):
        raise AnalysisError("The view settings must be an object.")
    unknown = sorted(set(config) - set(DEFAULTS) - {"display"})
    if unknown:
        raise AnalysisError(f"Unknown view settings: {', '.join(unknown)}.")
    out = {k: (list(v) if isinstance(v, list) else v) for k, v in DEFAULTS.items()}

    if "roots" in config:
        roots = _str_list(config["roots"], "roots")
        if len(roots) > MAX_ROOTS:
            raise AnalysisError(f"A view can start from at most {MAX_ROOTS} records.")
        bad = [r for r in roots if not NODE_ID.match(r)]
        if bad:
            raise AnalysisError("Each starting record must look like 'event:12'.")
        out["roots"] = roots
    if "compare" in config:
        codes = [c for c in _str_list(config["compare"], "compare") if c != proceeding.code]
        known = set(Proceeding.objects.filter(code__in=codes).values_list("code", flat=True))
        if len(known) != len(codes):
            raise AnalysisError("One of the compared proceedings does not exist.")
        out["compare"] = codes
    if "mode" in config:
        if config["mode"] not in ("union", "strict"):
            raise AnalysisError("Mode must be 'union' or 'strict'.")
        out["mode"] = config["mode"]
    if "depth" in config:
        depth = config["depth"]
        if isinstance(depth, bool) or not isinstance(depth, int) or not 1 <= depth <= 3:
            raise AnalysisError("Depth must be 1, 2 or 3.")
        out["depth"] = depth
    if "families" in config:
        families = _str_list(config["families"], "families")
        if any(f not in FAMILIES for f in families):
            raise AnalysisError(f"Families must be among: {', '.join(FAMILIES)}.")
        out["families"] = families
    if "review" in config:
        if config["review"] not in ("all", "reviewed"):
            raise AnalysisError("Review must be 'all' or 'reviewed'.")
        out["review"] = config["review"]
    if "include_rejected" in config:
        if not isinstance(config["include_rejected"], bool):
            raise AnalysisError("'include_rejected' must be true or false.")
        out["include_rejected"] = config["include_rejected"]
    if "display" in config:
        display = config["display"]
        if not isinstance(display, dict) or set(display) - DISPLAY_FILTERS or any(
            not isinstance(value, str) or len(value) > 120 for value in display.values()
        ):
            raise AnalysisError("Invalid display filters.")
        out["display"] = display
    return out


def _name(value) -> str:
    name = (value or "").strip() if isinstance(value, str) else ""
    if not name:
        raise AnalysisError("Name the view.")
    if len(name) > 200:
        raise AnalysisError("Keep the view name under 200 characters.")
    return name


# ------------------------------------------------------------------ reads


def view_for(user, proceeding: Proceeding, view_id) -> GraphView:
    """The user's own view in this proceeding; anything else looks missing."""
    try:
        view_id = int(view_id)
    except (TypeError, ValueError):
        view_id = None
    view = (
        GraphView.objects.filter(id=view_id, owner_id=getattr(user, "id", None), proceeding=proceeding).first()
        if view_id else None
    )
    if view is None:
        raise AnalysisError("No such view in this proceeding.", 404, "not_found")
    return view


def positions_of(view: GraphView) -> dict:
    return {p.node_id: {"x": p.x, "y": p.y, "pinned": p.pinned} for p in view.positions.all()}


def view_payload(view: GraphView, *, positions: bool = True) -> dict:
    out = {
        "id": view.id,
        "name": view.name,
        "kind": view.kind,
        "config": view.config,
        "revision": view.revision,
        "created_at": view.created_at,
        "updated_at": view.updated_at,
    }
    if positions:
        out["positions"] = positions_of(view)
    return out


def list_views(user, proceeding: Proceeding, kind: str | None = None) -> list[dict]:
    """The user's views here; ``kind`` (relationship | proof) filters, anything else is refused."""
    qs = GraphView.objects.filter(owner_id=user.id, proceeding=proceeding)
    if kind:
        qs = qs.filter(kind=_kind(kind))
    return [view_payload(v, positions=False) for v in qs.order_by("name", "id")]


# ------------------------------------------------------------------ writes


def create_view(*, user, proceeding: Proceeding, data: dict) -> GraphView:
    name = _name(data.get("name"))
    raw = data.get("config")
    if data.get("kind"):
        kind = _kind(data["kind"])
    else:  # a config naming a scope is a proof view; anything else stays a relationship view
        kind = GraphView.Kind.PROOF if isinstance(raw, dict) and "scope" in raw else GraphView.Kind.RELATIONSHIP
    config = clean_config(proceeding, raw, kind)
    with transaction.atomic():
        return GraphView.objects.create(owner=user, proceeding=proceeding, name=name, kind=kind, config=config)


def update_view(*, view: GraphView, data: dict) -> GraphView:
    with transaction.atomic():
        v = GraphView.objects.select_for_update().get(id=view.id)
        check_revision(v, data.get("revision"))
        if "name" in data:
            v.name = _name(data["name"])
        if "config" in data:
            if data.get("kind") and data["kind"] != v.kind:
                raise AnalysisError("A view's kind cannot change; save a new view instead.")
            v.config = clean_config(v.proceeding, data["config"], v.kind)
        bump(v)
        v.save()
    return v


def delete_view(view: GraphView) -> None:
    with transaction.atomic():
        view.delete()


def replace_positions(*, view: GraphView, positions) -> GraphView:
    """Replace every saved position. Presentation only: no revision needed or changed."""
    if not isinstance(positions, list):
        raise AnalysisError("Send 'positions' as a list.")
    if len(positions) > MAX_POSITIONS:
        raise AnalysisError(f"A view can keep at most {MAX_POSITIONS} positions.")
    pattern = PROOF_NODE_ID if view.kind == GraphView.Kind.PROOF else NODE_ID
    rows: dict[str, GraphLayoutPosition] = {}
    for p in positions:
        if not isinstance(p, dict):
            raise AnalysisError("Each position needs node_id, x and y.")
        node_id, x, y, pinned = p.get("node_id"), p.get("x"), p.get("y"), p.get("pinned", True)
        if not isinstance(node_id, str) or not pattern.match(node_id):
            raise AnalysisError("Each position's node_id must look like 'event:12'.")
        coords = []
        for c in (x, y):
            if isinstance(c, bool) or not isinstance(c, (int, float)) or not math.isfinite(c):
                raise AnalysisError("Positions need finite numeric x and y.")
            coords.append(float(c))
        if not isinstance(pinned, bool):
            raise AnalysisError("'pinned' must be true or false.")
        rows[node_id] = GraphLayoutPosition(view=view, node_id=node_id, x=coords[0], y=coords[1], pinned=pinned)
    with transaction.atomic():
        GraphView.objects.select_for_update().filter(id=view.id).first()
        GraphLayoutPosition.objects.filter(view=view).delete()
        GraphLayoutPosition.objects.bulk_create(rows.values())
    return view
