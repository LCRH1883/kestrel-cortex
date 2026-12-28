"""The private inbox: columns, folders, and reading a message or letter before it is sorted to a case."""

from django.db import transaction
from django.db.models import F
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_GET
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.documents.files import blob_response
from caseorg_core.documents.models import Acquisition, FamilyLink
from caseorg_core.review import policy

from .models import EmailMessage, InboxColumnPreferences, MimePart
from .services import inbox_folders, ingest, render
from .api_shared import PATH_RE, _secure, _text_blocks


class InboxColumnWidthForm(serializers.Serializer):
    column = serializers.ChoiceField([
        "from", "subject", "sent", "label", "kind", "status", "proceedings", "suggested", "flags", "added"])
    width = serializers.IntegerField(min_value=56, max_value=1200)


@api_view(["GET", "PATCH"])
def correspondence_inbox_columns(request: Request) -> Response:
    if request.method == "GET":
        widths = InboxColumnPreferences.objects.filter(user=request.user).values_list("widths", flat=True).first()
        return Response({"widths": widths or {}})
    form = InboxColumnWidthForm(data=request.data)
    form.is_valid(raise_exception=True)
    with transaction.atomic():
        prefs, _ = InboxColumnPreferences.objects.select_for_update().get_or_create(user=request.user)
        prefs.widths[form.validated_data["column"]] = form.validated_data["width"]
        prefs.save(update_fields=["widths"])
    return Response({"widths": prefs.widths})


@api_view(["GET"])
def outlook_inbox_folders(request: Request) -> Response:
    return Response({"results": inbox_folders.inbox_folders(
        request.user,
        proceeding=request.query_params.get("proceeding", "").strip(),
        unassigned=request.query_params.get("no_case") == "1",
    )})


def _private_inbox_message(user, acquisition_id: int) -> EmailMessage:
    acq = get_object_or_404(
        Acquisition.objects.select_related("evidence_item__correspondence__email__native_version"),
        pk=acquisition_id, evidence_item__area=ingest.AREA, evidence_item__trashed_at__isnull=True,
        evidence_item__correspondence__email__native_version__blob_id=F("blob_id"),
    )
    msg = acq.evidence_item.correspondence.email
    if not policy.decide(user, None, acquisition=acq, version=msg.native_version, destination=policy.REVIEW).allowed:
        raise Http404
    return msg


def _inbox_attachment_links(msg: EmailMessage):
    return FamilyLink.objects.filter(
        parent_version=msg.native_version, child_item__trashed_at__isnull=True,
        child_version__evidence_item=F("child_item"),
        role__in=[FamilyLink.Role.ATTACHMENT, FamilyLink.Role.EMBEDDED_MESSAGE],
    ).select_related("child_item", "child_version__blob", "child_acquisition")


def _can_read_inbox_attachment(user, link: FamilyLink) -> bool:
    acq = link.child_acquisition
    if acq and (acq.evidence_item_id != link.child_item_id or acq.blob_id != link.child_version.blob_id):
        return False
    return policy.decide(user, None, item=link.child_item, version=link.child_version,
                         acquisition=acq, destination=policy.REVIEW).allowed


def _attachment_preview_type(media_type: str) -> str | None:
    if media_type == "application/pdf":
        return "pdf"
    if media_type in {"image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp"}:
        return "image"
    if media_type == "text/plain":
        return "text"
    return None


@api_view(["GET"])
def correspondence_inbox_message(request: Request, acquisition_id: int) -> Response:
    """Read an acquired email and its stored attachments in private inbox review."""
    msg = _private_inbox_message(request.user, acquisition_id)
    corr = msg.correspondence
    blocks = _text_blocks(msg)
    response = Response({
        "subject": corr.subject,
        "sent_at": corr.sent_at,
        "participants": list(corr.participants.filter(role__in=["from", "sender", "to", "cc"]).values(
            "role", "display_name", "address",
        )),
        "headers": "\n".join(b.text for b in blocks if b.geometry.get("segment") == "header"),
        "body": "\n".join(b.text for b in blocks if b.geometry.get("segment") not in {"header", "page"}),
        "has_html": msg.parts.filter(role=MimePart.Role.BODY_HTML).exists(),
        "parse_message": msg.parse_message,
        "attachments": [
            {"path": link.locator, "filename": link.filename or link.child_version.original_name,
             "size": link.child_version.blob.size, "preview": _attachment_preview_type(link.child_version.blob.media_type)}
            for link in _inbox_attachment_links(msg) if _can_read_inbox_attachment(request.user, link)
        ],
    })
    response["Cache-Control"] = "private, no-store"
    return response


@require_GET
@xframe_options_sameorigin
def correspondence_inbox_html(request, acquisition_id: int) -> HttpResponse:
    from .parsers.eml import _decode_payload

    if not request.user.is_authenticated:
        return HttpResponse(status=403)
    msg = _private_inbox_message(request.user, acquisition_id)
    html = msg.parse_status in {EmailMessage.ParseStatus.PARSED, EmailMessage.ParseStatus.PARTIAL}
    part = next((p for p in ingest.parse_stored(msg).parts if p.role == MimePart.Role.BODY_HTML and p.payload), None) if html else None
    page = (render.document(render.sanitize(_decode_payload(part), lambda cid: None)) if part
            else render.plain_document(msg.parse_message or "No formatted message body."))
    return _secure(HttpResponse(page, content_type="text/html; charset=utf-8"))


@api_view(["GET"])
@xframe_options_sameorigin
def correspondence_inbox_part(request: Request, acquisition_id: int, path: str) -> HttpResponse:
    if not PATH_RE.fullmatch(path):
        raise Http404
    msg = _private_inbox_message(request.user, acquisition_id)
    link = get_object_or_404(_inbox_attachment_links(msg), locator=path)
    if not _can_read_inbox_attachment(request.user, link):
        raise Http404
    blob = link.child_version.blob
    inline = request.query_params.get("download") != "1" and _attachment_preview_type(blob.media_type) is not None
    return blob_response(request, blob, link.filename or link.child_version.original_name, inline=inline)


@api_view(["GET"])
@xframe_options_sameorigin
def correspondence_inbox_file(request: Request, acquisition_id: int) -> HttpResponse:
    """The stored file of a letter (or any other correspondence that is not an email) in private inbox review, so it
    can be read before it is sorted to a case. ?download=1 saves it instead."""
    acq = get_object_or_404(
        Acquisition.objects.select_related("evidence_item", "blob"),
        pk=acquisition_id, evidence_item__area=ingest.AREA, evidence_item__trashed_at__isnull=True,
    )
    version = acq.evidence_item.versions.filter(blob_id=acq.blob_id).order_by("-number").first()
    if version is None or not policy.decide(request.user, None, acquisition=acq, version=version,
                                            destination=policy.REVIEW).allowed:
        raise Http404
    inline = request.query_params.get("download") != "1" and _attachment_preview_type(acq.blob.media_type) is not None
    return blob_response(request, acq.blob, acq.original_filename or version.original_name, inline=inline)
