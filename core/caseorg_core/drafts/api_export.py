"""The current revision of a note or draft as an offline PDF."""

from django.http import HttpResponse
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core import audit
from caseorg_core.audit import actions

from . import pdf_export, policy
from .api_shared import (
    DOWNLOAD_DESTINATIONS, _blocked, _ctx, _document, _link_payloads, _proceeding, _revision, _safe_title,
)


@api_view(["GET"])
def export_pdf(request: Request, code: str, draft_id: int):
    """Export the current revision of a note or draft as an offline PDF."""
    proceeding = _proceeding(code)
    doc = _document(proceeding, draft_id)
    head = _revision(doc, doc.head.number)
    destination = request.query_params.get("destination") or policy.EXPORT_PRIVATE
    if destination not in DOWNLOAD_DESTINATIONS:
        return Response({"detail": "destination must be export_private or export_shared"}, status=400)
    visible, ev = _ctx(request, proceeding)
    ui_decision = ev.evaluate(head, policy.UI)
    if not ui_decision.allowed:
        return _blocked(ui_decision, "it cannot be exported to PDF")
    dest_decision = ev.evaluate(head, destination)
    if not dest_decision.allowed:
        return _blocked(dest_decision, "its PDF cannot be exported for that purpose")

    src_links = _link_payloads(head, visible)
    b_links = [
        {
            "target_kind": bl.target_kind,
            "target_ref": bl.target_ref,
            "target_label": bl.target_label,
        }
        for bl in doc.block_links.all()
    ]
    pdf_bytes = pdf_export.export_draft_pdf(
        doc,
        head,
        title=_safe_title(doc.title, dest_decision),
        source_links=src_links,
        block_links=b_links,
    )
    filename = pdf_export.export_filename(doc, head)
    audit.record(request.user, actions.EXPORT_DRAFT_PDF, target=("draft", doc.id, doc.title), proceeding=proceeding,
                 detail={"revision": head.number, "destination": destination, "filename": filename})
    resp = HttpResponse(pdf_bytes, content_type="application/pdf")
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    return resp
