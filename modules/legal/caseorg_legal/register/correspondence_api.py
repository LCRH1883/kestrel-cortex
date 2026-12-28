"""REST API for Case Correspondence, Draft/Signed versions, and downloadable Letter Templates."""

from django.db.models import ProtectedError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence.services.search import list_filters, list_query

from . import correspondence_services as svc

DOCX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _docx_response(filename: str, data: bytes) -> HttpResponse:
    safe_name = filename.replace('"', "")
    resp = HttpResponse(data, content_type=DOCX_CONTENT_TYPE)
    resp["Content-Disposition"] = f'attachment; filename="{safe_name}"'
    resp["X-Content-Type-Options"] = "nosniff"
    return resp


@api_view(["GET"])
def correspondence_recipients(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    return Response(svc.list_recipient_options(proceeding))


@api_view(["GET", "POST"])
def letter_templates_list(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "POST":
        try:
            created = svc.create_letter_template(proceeding, request.user, request.data)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response(created, status=201)
    return Response(
        svc.list_letter_templates(
            proceeding,
            audience=request.query_params.get("audience", ""),
            q=request.query_params.get("q", ""),
        )
    )


@api_view(["GET", "PATCH", "DELETE"])
def letter_template_detail(request: Request, code: str, template_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "DELETE":
        try:
            svc.delete_letter_template(proceeding, template_id)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response(status=204)
    if request.method == "PATCH":
        try:
            updated = svc.update_letter_template(proceeding, template_id, request.data)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response(updated)
    items = svc.list_letter_templates(proceeding)
    found = next((t for t in items if t["id"] == template_id), None)
    if found is None:
        return Response({"detail": "Letter template not found."}, status=404)
    return Response(found)


@api_view(["GET", "POST"])
def letter_template_download(request: Request, code: str, template_id: int) -> HttpResponse:
    proceeding = get_object_or_404(Proceeding, code=code)
    payload = request.data if request.method == "POST" and isinstance(request.data, dict) else {}
    try:
        fname, data = svc.download_template_docx(proceeding, template_id, payload)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    return _docx_response(fname, data)


@api_view(["GET", "POST"])
def case_correspondence_list(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "POST":
        try:
            created = svc.create_correspondence_entry(proceeding, request.user, request.data)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response(created, status=201)

    def _int_param(name: str) -> int | None:
        raw = request.query_params.get(name, "").strip()
        return int(raw) if raw.isdigit() else None

    written = request.query_params.get("written") == "1"
    return Response(
        svc.list_correspondence_entries(
            proceeding,
            view=request.query_params.get("view", "all"),
            classification=request.query_params.get("classification", ""),
            party_id=_int_param("party"),
            party_group_id=_int_param("party_group"),
            person_id=_int_param("person"),
            written=list_query(proceeding, **list_filters(request.query_params)) if written else None,
            q=request.query_params.get("q", ""),
        )
    )


@api_view(["GET", "PATCH", "DELETE"])
def case_correspondence_detail(request: Request, code: str, entry_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "DELETE":
        try:
            svc.delete_correspondence_entry(proceeding, entry_id)
        except ProtectedError:
            return Response({"detail": "This entry is retained by request tracking."}, status=409)
        return Response(status=204)
    if request.method == "PATCH":
        try:
            updated = svc.update_correspondence_entry(proceeding, entry_id, request.data)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response(updated)
    return Response(svc.get_correspondence_entry(proceeding, entry_id))


@api_view(["POST"])
def case_correspondence_add_version(request: Request, code: str, entry_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        updated = svc.add_correspondence_version(proceeding, entry_id, request.user, request.data)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(updated, status=201)


@api_view(["POST", "GET"])
def case_correspondence_download(request: Request, code: str, entry_id: int) -> HttpResponse:
    proceeding = get_object_or_404(Proceeding, code=code)
    fname, data = svc.download_entry_docx(proceeding, entry_id)
    return _docx_response(fname, data)


@api_view(["GET"])
def case_correspondence_version_download(request: Request, code: str, entry_id: int, version_id: int) -> HttpResponse:
    proceeding = get_object_or_404(Proceeding, code=code)
    fname, data = svc.download_entry_docx(proceeding, entry_id, version_id=version_id)
    return _docx_response(fname, data)


@api_view(["POST"])
def case_correspondence_from_email(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        created = svc.create_correspondence_from_email(proceeding, request.user, request.data)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(created, status=201)


@api_view(["POST"])
def case_correspondence_promote_evidence(request: Request, code: str, entry_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        updated = svc.promote_correspondence_to_evidence(proceeding, entry_id, request.user)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(updated)


@api_view(["POST"])
@parser_classes([MultiPartParser])
def case_correspondence_upload_version(request: Request, code: str, entry_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    upload = request.FILES.get("file")
    if upload is None:
        return Response({"detail": "Upload a file in the 'file' field."}, status=400)
    try:
        updated = svc.upload_correspondence_version_file(
            proceeding,
            entry_id,
            request.user,
            stream=upload,
            filename=upload.name or "correspondence-file",
            stage=(request.data.get("stage") or "signed").strip(),
            dated_on_raw=request.data.get("dated_on"),
            summary=(request.data.get("summary") or "").strip(),
            idempotency_key=request.data.get("idempotency_key"),
        )
    except svc.UploadConflict as exc:
        return Response({"detail": str(exc)}, status=409)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(updated, status=201)
