"""Relationship-map API: scoped graph projection and bounded path finding.

Both endpoints build the eligible projection for the requested cases first
(services.projection) and only then traverse it. Unknown proceedings, unknown
compare codes, and records that do not exist or are not visible in the scope
all answer the same generic 404.
"""

from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from caseorg_core.cases.merge_models import kept_id
from caseorg_core.cases.models import Proceeding

from .services import projection
from .services.common import AnalysisError
from .services.paths import MAX_PATH_DEPTH, MAX_PATHS, paths_payload

MODES = ("union", "strict")
REVIEW = ("all", "reviewed")


def _error(exc: AnalysisError) -> Response:
    if exc.status == 404 and str(exc) == projection.NOT_FOUND:
        return _not_found()  # identical body whether missing, foreign or restricted
    return Response({"detail": str(exc), "code": exc.code}, status=exc.status)


def _not_found() -> Response:
    return Response({"detail": projection.NOT_FOUND}, status=404)


def _node_id(value: str) -> str:
    try:
        kind, pk = projection.parse_node_id(value)
    except AnalysisError as exc:
        raise serializers.ValidationError(str(exc)) from exc
    return f"party:{kept_id(pk)}" if kind == "party" else value


class NodeIdField(serializers.CharField):
    def __init__(self, **kwargs):
        super().__init__(max_length=40, **kwargs)

    def to_internal_value(self, data):
        return _node_id(super().to_internal_value(data))


class Filters(serializers.Serializer):
    compare = serializers.ListField(child=serializers.SlugField(max_length=20), required=False, max_length=5)
    mode = serializers.ChoiceField(MODES, required=False)
    review = serializers.ChoiceField(REVIEW, required=False)
    include_rejected = serializers.BooleanField(required=False)


class GraphIn(Filters):
    root = serializers.ListField(child=NodeIdField(), required=False, max_length=20)
    depth = serializers.IntegerField(min_value=1, max_value=projection.MAX_DEPTH, required=False)
    family = serializers.ListField(child=serializers.ChoiceField(projection.FAMILIES), required=False)
    view = serializers.IntegerField(min_value=1, required=False)


class PathsIn(Filters):
    # "from" is a Python keyword: declared below.
    to = NodeIdField()
    families = serializers.ListField(child=serializers.ChoiceField(projection.FAMILIES), required=False)
    max_depth = serializers.IntegerField(min_value=1, required=False)
    max_paths = serializers.IntegerField(min_value=1, required=False)


PathsIn._declared_fields["from"] = NodeIdField()


class _Missing(Exception):
    pass


def _proceedings(code: str, compare: list[str]) -> tuple[Proceeding, list[Proceeding]]:
    wanted = {code, *compare}
    found = {p.code: p for p in Proceeding.objects.filter(code__in=wanted)}
    if wanted - set(found):
        raise _Missing
    primary = found[code]
    seen, out = {code}, []
    for c in compare:
        if c not in seen:  # a compare case equal to the primary (or repeated) is ignored
            seen.add(c)
            out.append(found[c])
    return primary, out


def _view_config(request, proceeding: Proceeding, view_id: int) -> tuple[dict, dict]:
    """A saved view's request (config) and its stored positions. 404 when not this user's view here."""
    from .services import graph_views

    view = graph_views.view_for(request.user, proceeding, view_id)
    positions = {
        p.node_id: {"x": p.x, "y": p.y, "pinned": p.pinned} for p in view.positions.all()
    }
    return (view.config or {}), positions


@api_view(["GET"])
def graph(request, code):
    data = GraphIn(data=request.query_params)
    if not data.is_valid():
        return Response(data.errors, status=400)
    q = data.validated_data
    config: dict = {}
    positions: dict = {}
    if "view" in q:
        primary = Proceeding.objects.filter(code=code).first()
        if primary is None:
            return _not_found()
        try:
            config, positions = _view_config(request, primary, q["view"])
        except AnalysisError as exc:
            return _error(exc)
        # A stored config is a request, not data: validate it like a query.
        stored = GraphIn(data={
            "root": config.get("roots") or [], "compare": config.get("compare") or [],
            "mode": config.get("mode") or "union", "depth": config.get("depth") or 1,
            "family": config.get("families") or [], "review": config.get("review") or "all",
            "include_rejected": bool(config.get("include_rejected")),
        })
        config = stored.validated_data if stored.is_valid() else {}
    roots = q.get("root") or config.get("root") or []
    if not roots:
        return Response({"detail": "Choose at least one record to start from.", "code": "invalid"}, status=400)
    compare = q["compare"] if "compare" in request.query_params else config.get("compare", [])
    try:
        primary, others = _proceedings(code, compare)
    except _Missing:
        return _not_found()

    def pick(key, default):
        return q[key] if key in request.query_params else config.get(key, default)

    try:
        proj = projection.build(
            primary, others, mode=pick("mode", "union"), families=pick("family", None) or None,
            review=pick("review", "all"), include_rejected=pick("include_rejected", False), roots=set(roots),
        )
        return Response(projection.graph(proj, roots, pick("depth", 1), positions))
    except AnalysisError as exc:
        return _error(exc)


@api_view(["POST"])
def paths(request, code):
    data = PathsIn(data=request.data)
    if not data.is_valid():
        return Response(data.errors, status=400)
    q = data.validated_data
    try:
        primary, others = _proceedings(code, q.get("compare", []))
    except _Missing:
        return _not_found()
    start, goal = q["from"], q["to"]
    try:
        proj = projection.build(
            primary, others, mode=q.get("mode", "union"), families=q.get("families") or None,
            review=q.get("review", "all"), include_rejected=q.get("include_rejected", False), roots={start, goal},
        )
        return Response(paths_payload(
            proj, start, goal, max_depth=min(q.get("max_depth", MAX_PATH_DEPTH), MAX_PATH_DEPTH),
            max_paths=min(q.get("max_paths", MAX_PATHS), MAX_PATHS),
        ))
    except AnalysisError as exc:
        return _error(exc)
