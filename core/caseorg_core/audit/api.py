"""Settings → Activity log: a read-only list of activity-log rows, staff only.

GET /api/settings/activity?case=<code>&action=<code or area>&person=<username>&from=<date>&to=<date>&page=<n>
GET /api/settings/activity/filters   the choices for the filters (areas, actions, people, cases)

There is no write, edit or delete endpoint: rows are kept forever.
"""

from __future__ import annotations

import datetime as dt

from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.response import Response

from . import actions
from .models import AuditEvent

PAGE_SIZE = 50
MAX_PAGE_SIZE = 200


class IsStaff(BasePermission):
    message = "Only staff can see the activity log."

    def has_permission(self, request, view) -> bool:
        user = request.user
        return bool(user and user.is_authenticated and (user.is_staff or user.is_superuser))


def _date(raw: str | None) -> dt.date | None:
    try:
        return dt.date.fromisoformat(raw) if raw else None
    except ValueError:
        return None


def _day_start(day: dt.date) -> dt.datetime:
    return timezone.make_aware(dt.datetime.combine(day, dt.time.min))


def _int(raw, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(raw)))
    except (TypeError, ValueError):
        return default


def filtered(params) -> tuple:
    qs = AuditEvent.objects.all()
    errors = {}
    if case := params.get("case"):
        qs = qs.filter(proceeding_code=case)
    if action := params.get("action"):
        qs = qs.filter(action=action) if "." in action else qs.filter(action__startswith=f"{action}.")
    if person := params.get("person"):
        qs = qs.filter(actor_label=person)
    for key in ("from", "to"):
        raw = params.get(key)
        if raw and _date(raw) is None:
            errors[key] = "Use a date like 2026-12-31."
    if start := _date(params.get("from")):
        qs = qs.filter(at__gte=_day_start(start))
    if end := _date(params.get("to")):
        qs = qs.filter(at__lt=_day_start(end + dt.timedelta(days=1)))
    return qs, errors


def row(e: AuditEvent) -> dict:
    return {
        "id": e.id,
        "at": e.at,
        "action": e.action,
        "action_label": actions.label(e.action),
        "person": e.actor_label or None,
        "case": e.proceeding_code or None,
        "target_type": e.target_type or None,
        "target_id": e.target_id or None,
        "target_label": e.target_label or None,
        "detail": e.detail,
        "ip": e.ip,
        "user_agent": e.user_agent or None,
    }


@api_view(["GET"])
@permission_classes([IsStaff])
def activity(request: Request) -> Response:
    qs, errors = filtered(request.query_params)
    if errors:
        return Response(errors, status=400)
    size = _int(request.query_params.get("page_size"), PAGE_SIZE, 1, MAX_PAGE_SIZE)
    total = qs.count()
    pages = max(1, -(-total // size))
    page = _int(request.query_params.get("page"), 1, 1, pages)
    start = (page - 1) * size
    return Response({
        "count": total,
        "page": page,
        "pages": pages,
        "page_size": size,
        "results": [row(e) for e in qs.order_by("-at", "-id")[start:start + size]],
    })


@api_view(["GET"])
@permission_classes([IsStaff])
def activity_filters(request: Request) -> Response:
    codes = sorted(_distinct("action") | set(actions.LABELS))
    return Response({
        "areas": [{"value": k, "label": v} for k, v in actions.AREAS.items()],
        "actions": [{"value": c, "label": actions.label(c)} for c in codes],
        "people": sorted(_distinct("actor_label") - {""}),
        "cases": sorted(_distinct("proceeding_code") - {""}),
    })


def _distinct(field: str) -> set[str]:
    return set(AuditEvent.objects.order_by().values_list(field, flat=True).distinct())
