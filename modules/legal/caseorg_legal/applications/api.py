"""REST API for applications, relief requests, hearings, determinations, and order terms."""

from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from . import services
from .models import (
    Application,
    ApplicationMaterial,
    ApplicationRequest,
    HearingOccurrence,
    OrderTerm,
)


@api_view(["GET", "POST"])
def application_list(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "POST":
        try:
            app = services.create_application(proceeding, request.user, request.data)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response(services.get_application_detail(proceeding, app.id), status=201)
    return Response(services.list_applications(proceeding))


@api_view(["GET", "PATCH"])
def application_detail(request: Request, code: str, app_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "PATCH":
        app = get_object_or_404(Application, proceeding=proceeding, id=app_id)
        try:
            services.update_application(app, request.data)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
    detail = services.get_application_detail(proceeding, app_id)
    if detail is None:
        return Response({"detail": "Not found."}, status=404)
    return Response(detail)


@api_view(["POST"])
def application_add_request(request: Request, code: str, app_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    app = get_object_or_404(Application, proceeding=proceeding, id=app_id)
    try:
        req = services.add_request(app, request.data)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(services.serialize_request(req), status=201)


@api_view(["PATCH"])
def application_update_request(request: Request, code: str, app_id: int, req_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    req = get_object_or_404(
        ApplicationRequest, application__proceeding=proceeding, application_id=app_id, id=req_id
    )
    try:
        req = services.update_request(req, request.data)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(services.serialize_request(req))


@api_view(["POST"])
def request_upsert_position(request: Request, code: str, app_id: int, req_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    req = get_object_or_404(
        ApplicationRequest, application__proceeding=proceeding, application_id=app_id, id=req_id
    )
    try:
        pos, created = services.upsert_position(req, request.data)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(services.serialize_position(pos), status=201 if created else 200)


@api_view(["POST"])
def application_attach_material(request: Request, code: str, app_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    app = get_object_or_404(Application, proceeding=proceeding, id=app_id)
    try:
        mat = services.attach_material(app, request.data)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(services.serialize_material(mat), status=201)


@api_view(["DELETE"])
def application_remove_material(request: Request, code: str, app_id: int, mat_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    mat = get_object_or_404(
        ApplicationMaterial, application__proceeding=proceeding, application_id=app_id, id=mat_id
    )
    mat.delete()
    return Response(status=204)


@api_view(["POST"])
def application_add_hearing(request: Request, code: str, app_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    app = get_object_or_404(Application, proceeding=proceeding, id=app_id)
    try:
        hearing = services.add_hearing(app, request.data)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(services.serialize_hearing(hearing), status=201)


@api_view(["PATCH"])
def application_update_hearing(
    request: Request, code: str, app_id: int, hearing_id: int
) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    hearing = get_object_or_404(
        HearingOccurrence, application__proceeding=proceeding, application_id=app_id, id=hearing_id
    )
    try:
        hearing = services.update_hearing(hearing, request.data)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(services.serialize_hearing(hearing))


@api_view(["POST"])
def application_add_determination(request: Request, code: str, app_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    app = get_object_or_404(Application, proceeding=proceeding, id=app_id)
    try:
        det = services.record_determination(app, request.user, request.data)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(
        {
            "determination": services.serialize_determination(det),
            "application": services.get_application_detail(proceeding, app.id),
        },
        status=201,
    )


@api_view(["POST"])
def term_create_task(request: Request, code: str, app_id: int, term_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    term = get_object_or_404(
        OrderTerm,
        determination__application__proceeding=proceeding,
        determination__application_id=app_id,
        id=term_id,
    )
    task, term, created = services.create_task_for_term(term, request.user, request.data)
    return Response(
        {
            "task": services._serialize_task(task),
            "term": services.serialize_term(term),
            "created": created,
        },
        status=201 if created else 200,
    )


@api_view(["PATCH"])
def term_update(request: Request, code: str, app_id: int, term_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    term = get_object_or_404(
        OrderTerm,
        determination__application__proceeding=proceeding,
        determination__application_id=app_id,
        id=term_id,
    )
    try:
        term = services.update_term(term, request.data)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(services.serialize_term(term))
