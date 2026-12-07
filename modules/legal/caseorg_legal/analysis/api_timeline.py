"""Timeline lenses and incident context finders. Stubs until implemented."""

from rest_framework.decorators import api_view
from rest_framework.response import Response


@api_view(["GET"])
def timeline(request, code):
    """Read-only timeline lens; see services.timeline. Unknown records: generic 404."""
    from rest_framework import serializers

    from .services import timeline as tl
    from .services.common import AnalysisError

    class TimelineIn(serializers.Serializer):
        lens = serializers.ChoiceField(tl.LENSES, required=False)
        dimension = serializers.ChoiceField(tl.DIMENSIONS, required=False)
        mode = serializers.ChoiceField(tl.MODES, required=False)
        compare = serializers.ListField(child=serializers.SlugField(max_length=20), required=False, max_length=5)
        claim = serializers.CharField(max_length=20, required=False)
        incident = serializers.CharField(max_length=20, required=False)
        party = serializers.IntegerField(min_value=1, required=False)
        to = serializers.DateField(required=False)

    TimelineIn._declared_fields["from"] = serializers.DateField(required=False)

    data = TimelineIn(data=request.query_params)
    if not data.is_valid():
        if "party" in data.errors and set(data.errors) == {"party"}:
            return Response({"detail": tl.NOT_FOUND}, status=404)  # a malformed id is just an unknown one
        return Response(data.errors, status=400)
    q = data.validated_data
    if q.get("from") and q.get("to") and q["from"] > q["to"]:
        return Response({"detail": "The window starts after it ends.", "code": "invalid"}, status=400)
    try:
        primary, others = tl.resolve_proceedings(code, q.get("compare", []))
        return Response(tl.build(
            primary, others, lens=q.get("lens", "case"), mode=q.get("mode", "union"),
            dimension=q.get("dimension", "occurrence"), claim=q.get("claim"), incident=q.get("incident"),
            party=q.get("party"), date_from=q.get("from"), date_to=q.get("to"),
        ))
    except AnalysisError as exc:
        if exc.status == 404:
            return Response({"detail": tl.NOT_FOUND}, status=404)
        return Response({"detail": str(exc), "code": exc.code}, status=exc.status)


@api_view(["GET"])
def incident_find(request, code, local_id):
    """Read-only incident context finders; see services.incident_find.

    ?kind=earlier|later|common, plus for common: compare (repeatable) and mode=union|strict.
    Unknown proceeding, incident or compare case: the same generic 404."""
    from rest_framework import serializers

    from caseorg_core.cases.models import Proceeding

    from .services import incident_find as finder
    from .services.common import AnalysisError

    class FindIn(serializers.Serializer):
        kind = serializers.ChoiceField(finder.KINDS)
        compare = serializers.ListField(child=serializers.SlugField(max_length=20), required=False, max_length=5)
        mode = serializers.ChoiceField(("union", "strict"), required=False)

    data = FindIn(data=request.query_params)
    if not data.is_valid():
        if "compare" in data.errors and set(data.errors) == {"compare"}:
            return Response({"detail": finder.NOT_FOUND}, status=404)  # a malformed code is just an unknown one
        return Response(data.errors, status=400)
    q = data.validated_data
    compare = q.get("compare", [])
    wanted = {code, *compare}
    found = {p.code: p for p in Proceeding.objects.filter(code__in=wanted)}
    if wanted - set(found):
        return Response({"detail": finder.NOT_FOUND}, status=404)
    others = [found[c] for c in dict.fromkeys(compare) if c != code]
    try:
        return Response(finder.find(found[code], local_id, q["kind"], compare=others, mode=q.get("mode", "union")))
    except AnalysisError as exc:
        if exc.status == 404:
            return Response({"detail": finder.NOT_FOUND}, status=404)
        return Response({"detail": str(exc), "code": exc.code}, status=exc.status)
