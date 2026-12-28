"""``GET proceedings/<code>/evidence/<label>/overview``: every place in this case that uses one item.

``?v=2`` answers ``{groups, total, incomplete}``. Without it the body is the older plain list, kept for one release.
"""

from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from . import item_uses, scope


@api_view(["GET"])
def evidence_overview(request: Request, code: str, label: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    item = scope.item_or_404(proceeding, label)
    if request.query_params.get("v") != "2":
        # The older list has nowhere to say "could not be checked", so a failure stays an error there.
        found = item_uses.shown(request.user, proceeding, [item], strict=True)
        return Response(item_uses.older_groups(found.uses.get(item.pk, [])))
    found = item_uses.shown(request.user, proceeding, [item])
    uses = found.uses.get(item.pk, [])
    return Response({"groups": item_uses.groups(uses), "total": len(uses), "incomplete": found.incomplete})
