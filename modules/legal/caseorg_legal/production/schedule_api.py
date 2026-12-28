"""Privilege list API (draft Form 22 Part 4), mounted with the productions routes.

Every route takes the case code from the URL; a schedule or row of another case is a 404. Responses carry only
what the list shows: number, date, description, grounds, listing date, state; plus the evidence label for the
user's own screen. ``private_rationale`` and restriction details are never returned.
"""

from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from . import schedule as svc
from .models import PrivilegeSchedule, PrivilegeScheduleRow
from .schedule_export import export


def _proceeding(code: str) -> Proceeding:
    return get_object_or_404(Proceeding, code=code)


def _schedule(proceeding, schedule_id: int) -> PrivilegeSchedule:
    return get_object_or_404(PrivilegeSchedule.objects.select_related("approved_by"), pk=schedule_id,
                             proceeding=proceeding)


def _row(schedule, row_id: int) -> PrivilegeScheduleRow:
    return get_object_or_404(PrivilegeScheduleRow.objects.select_related("item", "version", "assessment",
                                                                         "schedule__proceeding"),
                             pk=row_id, schedule=schedule)


def _error(exc: svc.ScheduleError) -> Response:
    body = {"detail": str(exc)}
    if isinstance(exc, svc.ApprovalBlocked):
        body["problems"] = exc.problems
    return Response(body, status=400)


def summary_dict(s: PrivilegeSchedule) -> dict:
    return {
        "id": s.id, "number": s.number, "status": s.status, "status_label": s.get_status_display(),
        "approved": s.is_approved, "approved_at": s.approved_at,
        "approved_by": s.approved_by.get_username() if s.approved_by else None,
        "snapshot_sha256": s.snapshot_sha256, "row_count": s.rows.count(), "created_at": s.created_at,
    }


def assessment_dict(row: PrivilegeScheduleRow) -> dict:
    """The claim behind the row, as the right panel shows it. Never the private reasons."""
    a = row.assessment
    return {
        "state_label": a.get_state_display(),
        "grounds": svc.grounds_text(a),
        "applies_to": (f"Version {a.version.number}" if a.version else "Every version")
                      + (" in this case" if a.proceeding_id else " in every case"),
        "description": a.approved_public_description,
        "reviewed_at": a.reviewed_at,
        "reviewer": a.reviewer.get_username(),
    }


def row_dict(row: PrivilegeScheduleRow, current: set[int]) -> dict:
    return {
        "id": row.id, "doc_number": row.doc_number, "doc_date": row.doc_date,
        "date_editable": row.item.document_date is None, "description": row.description,
        "grounds": row.grounds_text, "listed_on": row.listed_on,
        "state": svc.row_state(row, current),
        "label": row.item.label, "version": row.version.number if row.version else None,
        "assessment": assessment_dict(row),
    }


def detail_dict(s: PrivilegeSchedule) -> dict:
    current = svc.current_claim_ids(s)
    rows = s.rows.select_related("item", "version", "assessment__version", "assessment__reviewer")
    return {**summary_dict(s), "rows": [row_dict(r, current) for r in rows.order_by("doc_number")],
            "problems": [] if s.is_approved else svc.problems(s)}


@api_view(["GET", "POST"])
def schedules(request: Request, code: str) -> Response:
    """GET: the versions. POST {}: start version 1, or the next version from the last approved one."""
    proceeding = _proceeding(code)
    if request.method == "POST":
        try:
            s = svc.start(proceeding, request.user)
        except svc.ScheduleError as exc:
            return _error(exc)
        return Response(detail_dict(s), status=201)
    return Response([summary_dict(s) for s in proceeding.privilege_schedules.select_related("approved_by")
                     .order_by("number")])


@api_view(["GET"])
def schedule_detail(request: Request, code: str, schedule_id: int) -> Response:
    """A draft is brought in line with the current claims each time it is read."""
    s = _schedule(_proceeding(code), schedule_id)
    if not s.is_approved:
        s = svc.refresh(s)
    return Response(detail_dict(s))


class ApproveForm(serializers.Serializer):
    checked = serializers.BooleanField()


@api_view(["POST"])
def schedule_approve(request: Request, code: str, schedule_id: int) -> Response:
    s = _schedule(_proceeding(code), schedule_id)
    form = ApproveForm(data=request.data)
    form.is_valid(raise_exception=True)
    try:
        s = svc.approve(s, request.user, checked=form.validated_data["checked"])
    except svc.ScheduleError as exc:
        return _error(exc)
    return Response(detail_dict(s))


class RowForm(serializers.Serializer):
    doc_date = serializers.DateField(allow_null=True)


@api_view(["PATCH", "DELETE"])
def schedule_row(request: Request, code: str, schedule_id: int, row_id: int) -> Response:
    """PATCH {doc_date}: the date, when the document has none in its details. DELETE: remove a row whose claim
    was withdrawn."""
    s = _schedule(_proceeding(code), schedule_id)
    row = _row(s, row_id)
    try:
        if request.method == "DELETE":
            svc.remove_row(row)
            return Response(status=204)
        form = RowForm(data=request.data)
        form.is_valid(raise_exception=True)
        svc.set_row_date(row, form.validated_data["doc_date"])
    except svc.ScheduleError as exc:
        return _error(exc)
    return Response(row_dict(_row(s, row_id), svc.current_claim_ids(s)))


class DescriptionForm(serializers.Serializer):
    description = serializers.CharField(allow_blank=True, max_length=2000)


@api_view(["POST"])
def schedule_row_description(request: Request, code: str, schedule_id: int, row_id: int) -> Response:
    """A new approved description: appended as a new privilege assessment (the old one stays in the history)."""
    s = _schedule(_proceeding(code), schedule_id)
    form = DescriptionForm(data=request.data)
    form.is_valid(raise_exception=True)
    try:
        row = svc.set_description(_row(s, row_id), request.user, form.validated_data["description"])
    except svc.ScheduleError as exc:
        return _error(exc)
    return Response(row_dict(_row(s, row.id), svc.current_claim_ids(s)), status=201)


@api_view(["POST"])
def schedule_export(request: Request, code: str, schedule_id: int, fmt: str):
    """The approved version as Word ("docx") or PDF ("pdf"), marked DRAFT — not filed or served."""
    s = _schedule(_proceeding(code), schedule_id)
    if fmt not in ("docx", "pdf"):
        return Response({"detail": "Choose Word or PDF."}, status=404)
    try:
        out = export(s, request.user, fmt)
    except svc.ScheduleError as exc:
        return _error(exc)
    response = HttpResponse(out.content, content_type=out.media_type)
    response["Content-Disposition"] = f'attachment; filename="{out.filename}"'
    response["X-Schedule-Sha256"] = s.snapshot_sha256
    response["X-Pdf-Verified"] = "true" if out.verified else "false"
    return response
