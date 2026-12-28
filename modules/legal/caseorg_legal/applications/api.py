"""REST API for applications, relief requests, hearings, determinations, and order terms."""

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_legal.analysis.services import suggestion_runs
from caseorg_legal.analysis.services.common import AnalysisError
from caseorg_legal.court_calendar.times import CourtTimeError

from . import pinpoints, requirements, services, term_finder, terms
from .models import (
    Application,
    ApplicationMaterial,
    ApplicationRequest,
    HearingOccurrence,
)


@api_view(["GET"])
def order_documents(request: Request, code: str) -> Response:
    """Orders and reasons in this case's court documents that a ruling can be pinned to."""
    return Response(pinpoints.order_documents(get_object_or_404(Proceeding, code=code)))


@api_view(["GET", "POST"])
def order_requirements(request: Request, code: str) -> Response:
    """GET: what this case's orders tell someone to do. POST: add what an order made without an application requires."""
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "POST":
        try:
            term = terms.add_without_application(proceeding, request.user, request.data)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response(terms.term_payload(proceeding, term), status=201)
    return Response({**requirements.case_requirements(proceeding), "find_with": term_finder.offered()})


@api_view(["POST"])
def order_find(request: Request, code: str) -> Response:
    """Ask AI to look for what one order requires. Body: ``version_id`` and nothing else. 202 with the run; what it finds
    waits as suggestions."""
    proceeding = get_object_or_404(Proceeding, code=code)
    data = request.data if isinstance(request.data, dict) else {}
    try:
        with transaction.atomic():
            run = term_finder.start(proceeding, request.user, version_id=data.get("version_id"),
                                    other=sorted(set(data) - {"version_id"}))
    except AnalysisError as exc:
        return Response({"detail": str(exc), "code": exc.code}, status=exc.status)
    return Response(suggestion_runs.run_payload(run), status=202)


def _term_or_404(proceeding: Proceeding, term_id: int, app_id: int | None):
    """A term this case may read; under an application's address, one of that application."""
    rows = pinpoints.readable_terms(proceeding)
    return get_object_or_404(rows if app_id is None else rows.filter(determination__application_id=app_id), id=term_id)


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
    except CourtTimeError as exc:
        return Response(exc.payload, status=400)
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
    except CourtTimeError as exc:
        return Response(exc.payload, status=400)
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
            "determination": services.serialize_determination(det, pinpoints.hidden_families(proceeding)),
            "application": services.get_application_detail(proceeding, app.id),
        },
        status=201,
    )


@api_view(["POST"])
def term_create_task(request: Request, code: str, term_id: int, app_id: int | None = None) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    term = _term_or_404(proceeding, term_id, app_id)
    task, term, created = terms.create_task_for_term(term, request.user, request.data)
    return Response(
        {
            "task": terms.serialize_task(task),
            "term": terms.term_payload(proceeding, term),
            "created": created,
        },
        status=201 if created else 200,
    )


@api_view(["POST"])
def term_add(request: Request, code: str, det_id: int, app_id: int | None = None) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    # Without an application in the address: only an order made without one.
    det = get_object_or_404(pinpoints.readable_results(proceeding), application_id=app_id, id=det_id)
    try:
        term = terms.add(det, request.user, request.data)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(terms.term_payload(proceeding, term), status=201)


@api_view(["PATCH", "DELETE"])
def term_update(request: Request, code: str, term_id: int, app_id: int | None = None) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    term = _term_or_404(proceeding, term_id, app_id)
    try:
        if request.method == "DELETE":
            terms.remove(term)
            return Response(status=204)
        term = terms.update_term(term, request.data)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(terms.term_payload(proceeding, term))
