"""Record successful investigation actions without copying sensitive payloads, URLs or search terms."""
from django.views.decorators.cache import never_cache
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .api import _investigation
from .analyst_models import AuditEntry


def record(user, investigation_id, action, **references):
    AuditEntry.objects.create(owner_id=user.pk, investigation_id=investigation_id,
                              action=action, references=references)


class AuditMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        match = request.resolver_match
        if not match or not 200 <= response.status_code < 300 or request.method in ("HEAD", "OPTIONS"):
            return response
        if getattr(request, "action_recorded", False) or not request.user.is_authenticated:
            return response
        download = response.get("Content-Disposition", "").lower().startswith("attachment")
        if not download and request.method not in ("POST", "PUT", "PATCH", "DELETE"):
            return response
        route = match.route
        if not route.startswith(("api/investigations", "api/trash/")):
            return response
        keys = match.kwargs
        inv = keys.get("investigation_id")
        data = getattr(response, "data", None)
        result = data if isinstance(data, dict) else {}
        if route == "api/investigations":
            inv = result.get("id")
        if route.startswith("api/trash/"):
            inv = inv or result.get("investigation")
        if not inv:
            return response
        # Only server-defined route names and integer keys. Never store path parameters as text.
        parts = [p for p in route.split("/")[2:] if p and "<" not in p]
        if route.startswith("api/trash/"):
            parts = [keys["kind"], "restore" if request.method == "POST" else "permanent deletion"]
        refs = {k: v for k, v in keys.items() if type(v) is int and k != "investigation_id"}
        if type(result.get("id")) is int:
            refs["record"] = result["id"]
        verb = "Download" if download else {
            "POST": "Create" if response.status_code == 201 else "Submit",
            "PATCH": "Update", "PUT": "Update", "DELETE": "Remove",
        }[request.method]
        if route.endswith("/matches") and result.get("decision") in ("accept", "reject"):
            verb = result["decision"].capitalize()
        if route.endswith("/suggestions"):
            verb = "Approve"
        if route.endswith("/originals") and result.get("saved") is False:
            verb = "Skip duplicate"
        if request.method == "PATCH" and route.endswith("originals/<int:source_id>"):
            verb = "Change access"
            if result.get("read_allowed") is False:
                verb = "Withdraw access"
            elif "report_allowed" in result:
                verb = "Allow report sharing" if result["report_allowed"] else "Read only"
        label = " / ".join(parts).replace("-", " ") or "investigation"
        action = getattr(request, "audit_action", f"{verb} · {label}")
        record(request.user, inv, action[:120], **refs)
        return response


@never_cache
@api_view(["GET"])
def history(request, investigation_id=None):
    rows = AuditEntry.objects.filter(owner_id=request.user.pk)
    if investigation_id:
        _investigation(request.user, investigation_id)
        rows = rows.filter(investigation_id=investigation_id)
    before = request.query_params.get("before", "")
    # Both audit views use zero for the latest page.
    if before != "0" and before.isascii() and before.isdigit() and len(before) <= 18:
        rows = rows.filter(pk__lt=int(before))
    items = list(rows.order_by("-pk").values("id", "investigation_id", "action", "references", "recorded_at")[:51])
    return Response({"items": items[:50], "more": len(items) > 50})
