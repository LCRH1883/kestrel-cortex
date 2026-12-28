"""Read a permitted attachment in place without importing another evidence item."""

from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import media_type

from .api_evidence_emails import _rows

PREVIEW_TYPES = {"application/pdf", "image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp"}


@api_view(["GET"])
def preview_attachment(request, code, label, version):
    case = get_object_or_404(Proceeding, code=code)
    rows = _rows(case, label, include_parsed=True)
    if not rows or rows[0]["version"] != version:
        raise Http404
    row = rows[0]
    path = request.query_params.get("part")
    # A permitted parent alone is insufficient. Recheck the detail's filtered
    # attachment list so revoked children and hidden ancestors stay inaccessible.
    if not path or not any(file["path"] == path for file in row["attachments"]):
        raise Http404
    parsed = row["_parsed"]
    if parsed.status not in {"parsed", "partial"}:
        raise Http404
    part = next((part for part in parsed.parts if part.path == path and part.role == "attachment"), None)
    if not part or not part.payload:
        raise Http404
    try:
        mime = media_type.from_bytes(part.payload)
    except media_type.DetectionError as exc:
        raise Http404 from exc
    if mime not in PREVIEW_TYPES:
        raise Http404
    response = HttpResponse(part.payload, content_type=mime)
    response["Content-Disposition"] = "attachment"
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return response
