"""Court & Trial Dates + External Calendar Sync REST API."""

from __future__ import annotations

import os
from datetime import UTC, date

from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope

from . import ahead, reply
from . import sync as cal_sync
from .connectors.base import CalendarConnectorError, render_ics
from .models import CalendarAccount, CalendarSyncEvent, CourtDate, ProceedingCalendarTarget
from .times import DEFAULT_TZ, CourtTimeError, court_instant, court_zone, occurrence


def _serialize_court_date(cd: CourtDate, shown: reply.Shown | None = None) -> dict:
    shown = shown or reply.Shown(cd.proceeding, [cd])
    zone = cal_sync._tz_or_default(cd.timezone)
    return {
        "id": cd.id,
        "proceeding_code": cd.proceeding.code,
        "kind": cd.kind,
        "kind_label": cd.get_kind_display(),
        "title": shown.title(cd),
        "status": cd.status,
        "status_label": cd.get_status_display(),
        "start_at": cd.start_at.isoformat(),
        "end_at": cd.end_at.isoformat() if cd.end_at else None,
        "start_occurrence": occurrence(cd.start_at, zone) if not cd.all_day else "",
        "end_occurrence": occurrence(cd.end_at, zone) if not cd.all_day else "",
        "all_day": cd.all_day,
        "timezone": cd.timezone,
        "location": cd.location,
        "judicial_officer": cd.judicial_officer,
        "reminder_minutes": cd.reminder_minutes,
        "court_notes": cd.court_notes,
        **shown.payload(cd),
        "created_at": cd.created_at.isoformat(),
        "updated_at": cd.updated_at.isoformat(),
    }


def _serialize_account(acc: CalendarAccount) -> dict:
    env_name = (acc.secret_env_var or "").strip()
    return {
        "id": acc.id,
        "name": acc.name,
        "kind": acc.kind,
        "kind_label": acc.get_kind_display(),
        "caldav_url": acc.caldav_url,
        "username": acc.username,
        "secret_env_var": acc.secret_env_var,
        "secret_configured": bool(env_name and os.environ.get(env_name, "").strip()),
        "shared_mailbox": acc.shared_mailbox,
        "calendar_id": acc.calendar_id,
        "calendar_name": acc.calendar_name,
        "include_court_dates": acc.include_court_dates,
        "include_hearings": acc.include_hearings,
        "include_order_deadlines": acc.include_order_deadlines,
        "is_active": acc.is_active,
        "last_synced_at": acc.last_synced_at.isoformat() if acc.last_synced_at else None,
        "last_error": acc.last_error,
        "synced_count": acc.synced_events.count(),
    }


class ReplyForm(serializers.Serializer):
    """The document to reply to, who must, and where the date comes from (reply.py checks them together)."""

    reply_to = serializers.IntegerField(required=False, allow_null=True)
    reply_party = serializers.IntegerField(required=False, allow_null=True)
    basis = serializers.CharField(max_length=12, required=False, allow_blank=True)
    basis_note = serializers.CharField(max_length=300, required=False, allow_blank=True)
    counted_from = serializers.DateField(required=False, allow_null=True)
    counted_event = serializers.IntegerField(required=False, allow_null=True)


class CourtDateForm(ReplyForm):
    kind = serializers.ChoiceField(choices=CourtDate.Kind.choices, required=False)
    title = serializers.CharField(max_length=240, required=False, allow_blank=True, default="")
    status = serializers.ChoiceField(choices=CourtDate.Status.choices, required=False, default=CourtDate.Status.SCHEDULED)
    start_at = serializers.CharField(max_length=64)
    end_at = serializers.CharField(max_length=64, required=False, allow_blank=True, allow_null=True, default=None)
    all_day = serializers.BooleanField(required=False, default=False)
    timezone = serializers.CharField(max_length=64, required=False, default=DEFAULT_TZ)
    location = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    judicial_officer = serializers.CharField(max_length=160, required=False, allow_blank=True, default="")
    reminder_minutes = serializers.IntegerField(min_value=0, max_value=40320, required=False, allow_null=True, default=60)
    court_notes = serializers.CharField(max_length=4000, required=False, allow_blank=True, default="")
    source_label = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")


class CourtDatePatchForm(ReplyForm):
    kind = serializers.ChoiceField(choices=CourtDate.Kind.choices, required=False)
    title = serializers.CharField(max_length=240, required=False)
    status = serializers.ChoiceField(choices=CourtDate.Status.choices, required=False)
    start_at = serializers.CharField(max_length=64, required=False)
    end_at = serializers.CharField(max_length=64, required=False, allow_blank=True, allow_null=True)
    all_day = serializers.BooleanField(required=False)
    timezone = serializers.CharField(max_length=64, required=False)
    location = serializers.CharField(max_length=200, required=False, allow_blank=True)
    judicial_officer = serializers.CharField(max_length=160, required=False, allow_blank=True)
    reminder_minutes = serializers.IntegerField(min_value=0, max_value=40320, required=False, allow_null=True)
    court_notes = serializers.CharField(max_length=4000, required=False, allow_blank=True)


class CalendarAccountForm(serializers.Serializer):
    name = serializers.CharField(max_length=160)
    kind = serializers.ChoiceField(choices=CalendarAccount.Kind.choices)
    caldav_url = serializers.CharField(max_length=400, required=False, allow_blank=True, default="")
    username = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    secret_env_var = serializers.CharField(max_length=120)
    shared_mailbox = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    calendar_id = serializers.CharField(max_length=400, required=False, allow_blank=True, default="")
    calendar_name = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    include_court_dates = serializers.BooleanField(required=False, default=True)
    include_hearings = serializers.BooleanField(required=False, default=True)
    include_order_deadlines = serializers.BooleanField(required=False, default=True)
    is_active = serializers.BooleanField(required=False, default=True)


class CalendarAccountPatchForm(serializers.Serializer):
    name = serializers.CharField(max_length=160, required=False)
    caldav_url = serializers.CharField(max_length=400, required=False, allow_blank=True)
    username = serializers.CharField(max_length=200, required=False, allow_blank=True)
    secret_env_var = serializers.CharField(max_length=120, required=False)
    shared_mailbox = serializers.CharField(max_length=200, required=False, allow_blank=True)
    calendar_id = serializers.CharField(max_length=400, required=False, allow_blank=True)
    calendar_name = serializers.CharField(max_length=200, required=False, allow_blank=True)
    include_court_dates = serializers.BooleanField(required=False)
    include_hearings = serializers.BooleanField(required=False)
    include_order_deadlines = serializers.BooleanField(required=False)
    is_active = serializers.BooleanField(required=False)


class ProceedingTargetForm(serializers.Serializer):
    account_id = serializers.IntegerField(min_value=1)
    calendar_id = serializers.CharField(max_length=400, required=False, allow_blank=True, default="")
    calendar_name = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    enabled = serializers.BooleanField(required=False, default=True)

    def validate(self, attrs):
        if attrs.get("enabled", True) and not (attrs.get("calendar_id") or "").strip():
            raise serializers.ValidationError({"calendar_id": ["This field is required when sync is enabled."]})
        return attrs


class SyncRequestForm(serializers.Serializer):
    account_id = serializers.IntegerField(min_value=1)
    calendar_id = serializers.CharField(max_length=400, required=False, allow_blank=True, default="")
    dry_run = serializers.BooleanField(required=False, default=False)


# --- Calendar accounts ---


@api_view(["GET", "POST"])
def calendar_accounts(request: Request) -> Response:
    if request.method == "GET":
        rows = CalendarAccount.objects.all().order_by("name", "id")
        return Response({"accounts": [_serialize_account(a) for a in rows]})

    form = CalendarAccountForm(data=request.data)
    if not form.is_valid():
        return Response({"errors": form.errors}, status=400)
    d = form.validated_data
    if d["kind"] == CalendarAccount.Kind.CALDAV and not d["caldav_url"].strip():
        return Response({"detail": "CalDAV accounts require a caldav_url."}, status=400)

    acc = CalendarAccount.objects.create(
        name=d["name"].strip(),
        kind=d["kind"],
        caldav_url=d["caldav_url"].strip(),
        username=d["username"].strip(),
        secret_env_var=d["secret_env_var"].strip(),
        shared_mailbox=d["shared_mailbox"].strip(),
        calendar_id=d["calendar_id"].strip(),
        calendar_name=d["calendar_name"].strip(),
        include_court_dates=d["include_court_dates"],
        include_hearings=d["include_hearings"],
        include_order_deadlines=d["include_order_deadlines"],
        is_active=d["is_active"],
        created_by=request.user,
    )
    return Response(_serialize_account(acc), status=201)


@api_view(["GET", "PATCH", "DELETE"])
def calendar_account_detail(request: Request, account_id: int) -> Response:
    acc = get_object_or_404(CalendarAccount, pk=account_id)
    if request.method == "GET":
        return Response(_serialize_account(acc))
    if request.method == "DELETE":
        acc.delete()
        return Response(status=204)

    form = CalendarAccountPatchForm(data=request.data)
    if not form.is_valid():
        return Response({"errors": form.errors}, status=400)
    d = form.validated_data
    for field in (
        "name",
        "caldav_url",
        "username",
        "secret_env_var",
        "shared_mailbox",
        "calendar_id",
        "calendar_name",
    ):
        if field in d:
            setattr(acc, field, d[field].strip())
    for field in ("include_court_dates", "include_hearings", "include_order_deadlines", "is_active"):
        if field in d:
            setattr(acc, field, d[field])
    acc.save()
    return Response(_serialize_account(acc))


@api_view(["GET"])
def calendar_account_calendars(request: Request, account_id: int) -> Response:
    acc = get_object_or_404(CalendarAccount, pk=account_id)
    shared_mailbox = request.query_params.get("shared_mailbox")
    try:
        cals = cal_sync.list_account_calendars(acc, shared_mailbox=shared_mailbox)
    except CalendarConnectorError as exc:
        return Response({"detail": str(exc)}, status=exc.status_code)
    return Response(
        {
            "account_id": acc.id,
            "shared_mailbox": (shared_mailbox if shared_mailbox is not None else acc.shared_mailbox),
            "calendars": [c.to_dict() for c in cals],
        }
    )


@api_view(["POST"])
def calendar_account_test(request: Request, account_id: int) -> Response:
    acc = get_object_or_404(CalendarAccount, pk=account_id)
    shared_mailbox = request.data.get("shared_mailbox") if isinstance(request.data, dict) else None
    try:
        result = cal_sync.test_calendar_account(acc, shared_mailbox=shared_mailbox)
    except CalendarConnectorError as exc:
        return Response({"detail": str(exc)}, status=exc.status_code)
    return Response(result)


@api_view(["POST"])
def calendar_account_sync_all(request: Request, account_id: int) -> Response:
    acc = get_object_or_404(CalendarAccount, pk=account_id)
    dry_run = bool(request.data.get("dry_run", False)) if isinstance(request.data, dict) else False
    try:
        result = cal_sync.sync_all_proceedings_calendar(acc, dry_run=dry_run)
    except CalendarConnectorError as exc:
        return Response({"detail": str(exc)}, status=exc.status_code)
    return Response(result)


# --- Court & trial dates per proceeding ---


def _local_day(cd: CourtDate) -> date:
    return cd.start_at.astimezone(cal_sync._tz_or_default(cd.timezone)).date()


@api_view(["GET", "POST"])
def court_dates(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "GET":
        rows = list(reply.with_reply(CourtDate.objects.filter(proceeding=proceeding)).order_by("start_at", "id"))
        shown = reply.Shown(proceeding, rows)
        return Response({"court_dates": [_serialize_court_date(cd, shown) for cd in rows]})

    form = CourtDateForm(data=request.data)
    if not form.is_valid():
        return Response({"errors": form.errors}, status=400)
    d = form.validated_data
    try:
        zone = court_zone(d["timezone"])
        start_at = court_instant(d["start_at"], zone, "start_at")
        end_at = court_instant(d.get("end_at"), zone, "end_at")
    except CourtTimeError as exc:
        return Response(exc.payload, status=400)
    if not start_at:
        return Response({"detail": "start_at is required."}, status=400)
    if end_at and end_at.astimezone(UTC) < start_at.astimezone(UTC):
        return Response({"detail": "end_at cannot be earlier than start_at."}, status=400)
    source_label = d["source_label"].strip()
    if source_label:
        scope.item_or_404(proceeding, source_label)  # only an item this case can see

    replying = bool(d.get("reply_to"))
    if not replying and not d["title"].strip():
        return Response({"errors": {"title": ["Give the date a title."]}}, status=400)
    cd = CourtDate(
        proceeding=proceeding,
        kind=d.get("kind") or (CourtDate.Kind.DEADLINE if replying else CourtDate.Kind.TRIAL),
        title=d["title"].strip(),
        status=d["status"],
        start_at=start_at,
        end_at=end_at,
        all_day=d["all_day"],
        timezone=d["timezone"].strip() or DEFAULT_TZ,
        location=d["location"].strip(),
        judicial_officer=d["judicial_officer"].strip(),
        reminder_minutes=d["reminder_minutes"],
        court_notes=d["court_notes"].strip(),
        source_label=source_label,
        created_by=request.user,
    )
    try:
        reply.apply(cd, d, _local_day(cd))
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    cd.save()
    return Response(_serialize_court_date(cd), status=201)


@api_view(["GET"])
def court_ahead(request: Request, code: str) -> Response:
    """The next court date (application hearings included) and the next deadline; null when none is ahead."""
    return Response(ahead.court_ahead(get_object_or_404(Proceeding, code=code)))


@api_view(["PATCH", "DELETE"])
def court_date_detail(request: Request, code: str, date_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    cd = get_object_or_404(reply.with_reply(CourtDate.objects.all()), pk=date_id, proceeding=proceeding)
    if request.method == "DELETE":
        cd.delete()
        return Response(status=204)

    form = CourtDatePatchForm(data=request.data)
    if not form.is_valid():
        return Response({"errors": form.errors}, status=400)
    d = form.validated_data
    if {"start_at", "end_at", "timezone"} & d.keys():
        try:
            zone = court_zone(d.get("timezone", cd.timezone) or DEFAULT_TZ)
            if "start_at" in d:
                cd.start_at = court_instant(d["start_at"], zone, "start_at")
            if "end_at" in d:
                cd.end_at = court_instant(d["end_at"], zone, "end_at")
        except CourtTimeError as exc:
            return Response(exc.payload, status=400)
    if cd.end_at and cd.end_at.astimezone(UTC) < cd.start_at.astimezone(UTC):
        return Response({"detail": "end_at cannot be earlier than start_at."}, status=400)
    for field in ("kind", "status", "all_day", "reminder_minutes"):
        if field in d:
            setattr(cd, field, d[field])
    for field in ("title", "timezone", "location", "judicial_officer", "court_notes"):
        if field in d:
            setattr(cd, field, d[field].strip())
    if set(d) & {*reply.FIELDS, "kind", "status", "title", "start_at"}:
        try:
            reply.apply(cd, d, _local_day(cd))
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
    cd.save()
    return Response(_serialize_court_date(cd))


# --- Per-case target calendar override, preview, sync & .ics export ---


@api_view(["GET", "PUT", "DELETE"])
def proceeding_calendar_target(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "GET":
        targets = ProceedingCalendarTarget.objects.filter(proceeding=proceeding).select_related("account")
        return Response(
            {
                "targets": [
                    {
                        "id": t.id,
                        "account_id": t.account_id,
                        "account_name": t.account.name,
                        "calendar_id": t.calendar_id,
                        "calendar_name": t.calendar_name,
                        "enabled": t.enabled,
                    }
                    for t in targets
                ]
            }
        )
    if request.method == "DELETE":
        account_id = request.query_params.get("account_id")
        qs = ProceedingCalendarTarget.objects.filter(proceeding=proceeding)
        if account_id and account_id.isdigit():
            qs = qs.filter(account_id=int(account_id))
        qs.delete()
        return Response(status=204)

    form = ProceedingTargetForm(data=request.data)
    if not form.is_valid():
        return Response({"errors": form.errors}, status=400)
    d = form.validated_data
    acc = get_object_or_404(CalendarAccount, pk=d["account_id"])
    target, _created = ProceedingCalendarTarget.objects.update_or_create(
        proceeding=proceeding,
        account=acc,
        defaults={
            "calendar_id": d["calendar_id"].strip(),
            "calendar_name": d["calendar_name"].strip(),
            "enabled": d["enabled"],
        },
    )
    return Response(
        {
            "id": target.id,
            "account_id": target.account_id,
            "account_name": acc.name,
            "calendar_id": target.calendar_id,
            "calendar_name": target.calendar_name,
            "enabled": target.enabled,
        }
    )


@api_view(["GET"])
def proceeding_calendar_preview(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    account_id = request.query_params.get("account_id")
    include_court_dates = True
    include_hearings = True
    include_order_deadlines = True
    synced_map: dict[tuple[str, int], CalendarSyncEvent] = {}
    resolved_cal_id = ""
    resolved_cal_name = ""
    is_override = False

    if account_id and account_id.isdigit():
        acc = get_object_or_404(CalendarAccount, pk=int(account_id))
        include_court_dates = acc.include_court_dates
        include_hearings = acc.include_hearings
        include_order_deadlines = acc.include_order_deadlines
        resolved_cal_id, resolved_cal_name, is_override = cal_sync.resolve_target_calendar(acc, proceeding)
        synced_map = {
            (row.source_kind, row.source_id): row
            for row in CalendarSyncEvent.objects.filter(account=acc, proceeding=proceeding)
        }

    events = cal_sync.collect_court_events(
        proceeding,
        include_court_dates=include_court_dates,
        include_hearings=include_hearings,
        include_order_deadlines=include_order_deadlines,
    )
    rows = []
    for ev in events:
        row = ev.to_preview_dict()
        synced = synced_map.get((ev.source_kind, ev.source_id))
        if synced and synced.calendar_id == resolved_cal_id and synced.payload_hash == ev.payload_hash():
            row["sync_state"] = "synced"
        elif synced:
            row["sync_state"] = "needs_update"
        else:
            row["sync_state"] = "new"
        rows.append(row)

    return Response(
        {
            "proceeding_code": proceeding.code,
            "calendar_id": resolved_cal_id,
            "calendar_name": resolved_cal_name,
            "is_proceeding_override": is_override,
            "events": rows,
        }
    )


@api_view(["POST"])
def proceeding_calendar_sync(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    form = SyncRequestForm(data=request.data)
    if not form.is_valid():
        return Response({"errors": form.errors}, status=400)
    d = form.validated_data
    acc = get_object_or_404(CalendarAccount, pk=d["account_id"])
    try:
        result = cal_sync.sync_proceeding_calendar(
            acc,
            proceeding,
            calendar_id=d["calendar_id"] or None,
            dry_run=d["dry_run"],
        )
    except CalendarConnectorError as exc:
        return Response({"detail": str(exc)}, status=exc.status_code)
    return Response(result)


@api_view(["GET"])
def proceeding_calendar_ics(request: Request, code: str) -> HttpResponse:
    proceeding = get_object_or_404(Proceeding, code=code)
    events = cal_sync.collect_court_events(proceeding)
    cal_name = f"{proceeding.code} Court & Trial Dates"
    ics_text = render_ics(events, cal_name=cal_name)
    resp = HttpResponse(ics_text, content_type="text/calendar; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="{proceeding.code}-court-dates.ics"'
    return resp


@api_view(["GET"])
def all_proceedings_calendar_ics(request: Request) -> HttpResponse:
    """Export court & trial dates across all active proceedings into a single .ics file."""
    events = []
    for proceeding in Proceeding.objects.filter(status=Proceeding.Status.ACTIVE).order_by("code"):
        events.extend(cal_sync.collect_court_events(proceeding))
    events.sort(key=lambda e: (e.start_at, e.uid))
    ics_text = render_ics(events, cal_name="All Active Cases — Court & Trial Dates")
    resp = HttpResponse(ics_text, content_type="text/calendar; charset=utf-8")
    resp["Content-Disposition"] = 'attachment; filename="all-court-dates.ics"'
    return resp
