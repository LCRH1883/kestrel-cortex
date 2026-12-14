"""Settings → Numbering: the prefix of each numbered kind (evidence, court documents, correspondence…)."""

from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from . import numbering


@api_view(["GET", "PATCH"])
def numbering_settings(request: Request) -> Response:
    """GET: [{area, name, prefix, default_prefix, next_label}]. PATCH {prefixes: {area: prefix}}: change them
    (new numbers only)."""
    if request.method == "GET":
        return Response({"kinds": numbering.prefixes()})
    data = request.data if isinstance(request.data, dict) else {}
    changes = data.get("prefixes")
    if not isinstance(changes, dict) or not all(isinstance(v, str) for v in changes.values()):
        return Response({"detail": "Send {prefixes: {kind: prefix}}."}, status=400)
    try:
        return Response({"kinds": numbering.set_prefixes(changes)})
    except numbering.PrefixError as exc:
        return Response({"detail": str(exc)}, status=400)
