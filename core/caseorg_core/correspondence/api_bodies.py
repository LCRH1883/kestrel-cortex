"""The safe HTML body and part bytes of one visible message."""

import re

from django.contrib.auth import get_user_model
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_GET

from caseorg_core.documents.files import blob_response

from .models import EmailMessage, MimePart
from .services import ingest, render, visibility
from .api_shared import PATH_RE, _child_versions, _message_or_404, _proceeding, _secure, _text_blocks


@require_GET
@xframe_options_sameorigin
def correspondence_html(request, code: str, label: str) -> HttpResponse:
    """Sanitized HTML body (or escaped plain text) as a standalone sandboxed document."""
    if not request.user.is_authenticated:
        return HttpResponse(status=403)
    proceeding = _proceeding(code)
    msg = _message_or_404(proceeding, label)
    if msg.parse_status not in {EmailMessage.ParseStatus.PARSED, EmailMessage.ParseStatus.PARTIAL}:
        page = render.plain_document(msg.parse_message or "This message has no readable content.")
        return _secure(HttpResponse(page, content_type="text/html; charset=utf-8"))

    parsed = ingest.parse_stored(msg)
    parts = visibility.parts(proceeding, msg)
    visible_paths = {p.path for p in parts}
    children = _child_versions(proceeding, msg, parts)
    by_cid = {}
    for p in parts:
        if p.content_id and p.path in children and children[p.path]["media_type"].startswith("image/"):
            by_cid[p.content_id.strip().strip("<>").strip()] = p.path

    def resolve(cid: str):
        path = by_cid.get(cid.strip("<>").strip())
        if not path:
            return None
        token = render.part_token(request.user.id, code, label, path)
        return render.part_url(code, label, path, token)

    html_part = next((p for p in parsed.parts if p.role == "body_html" and p.path in visible_paths), None)
    if html_part is not None:
        from .parsers.eml import _decode_payload

        page = render.document(render.sanitize(_decode_payload(html_part), resolve))
    else:
        text = "\n".join(b.text for b in _text_blocks(msg) if b.geometry.get("segment") != "header")
        page = render.plain_document(text or "(no body text)")
    return _secure(HttpResponse(page, content_type="text/html; charset=utf-8"))


@require_GET
def correspondence_part(request, code: str, label: str, path: str) -> HttpResponse:
    """Decoded bytes of one visible MIME part. Session sign-in, or a short-lived token bound to this part
    (images inside the sandboxed viewer have an opaque origin and carry no session cookie)."""
    if not PATH_RE.match(path):
        raise Http404
    if not request.user.is_authenticated:
        user_id = render.check_part_token(request.GET.get("t", ""), code, label, path)
        if user_id is None or not get_user_model().objects.filter(pk=user_id, is_active=True).exists():
            return HttpResponse(status=403)
    proceeding = _proceeding(code)
    msg = _message_or_404(proceeding, label)
    part = next((p for p in visibility.parts(proceeding, msg) if p.path == path), None)
    if part is None:
        raise Http404("No such part")
    if part.child_item_id:
        link = get_object_or_404(visibility.child_links(proceeding).select_related("child_version__blob"),
                                 parent_version=msg.native_version, child_item_id=part.child_item_id, locator=path)
        return blob_response(request, link.child_version.blob, part.filename or f"part-{path}",
                             inline=request.GET.get("download") != "1")
    if part.role not in {MimePart.Role.BODY_TEXT, MimePart.Role.BODY_HTML}:
        raise Http404("No such part")
    parsed = ingest.parse_stored(msg)
    found = next((p for p in parsed.parts if p.path == path), None)
    if found is None or found.payload is None:
        raise Http404("No such part")
    # Never serve a body as live HTML: plain text, downloaded.
    resp = HttpResponse(found.payload, content_type=f"text/plain; charset={found.charset or 'utf-8'}")
    resp["Content-Disposition"] = f'attachment; filename="{item_safe(label)}-part-{path}.txt"'
    return _secure(resp)


def item_safe(label: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "", label)[:40] or "message"
