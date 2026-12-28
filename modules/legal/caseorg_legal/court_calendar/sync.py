"""Court & trial date collector and one-way external calendar sync orchestration.

Strictly collects court & trial dates only:
  - CourtDate (trials, pre-trial/TMC, CPC, JCC, settlement conferences, mentions, deadlines)
  - applications.HearingOccurrence (scheduled application hearings)
  - applications.OrderTerm (due dates still to be met, in orders this case may read)

Never collects factual chronology (core.chronology.Event), evidence items,
correspondence, or privileged notes.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone

from caseorg_core.cases.models import Proceeding
from caseorg_legal.applications import pinpoints
from caseorg_legal.applications.models import HearingOccurrence
from caseorg_legal.applications.requirements import live_terms

from . import reply
from .connectors import caldav as caldav_conn
from .connectors import graph as graph_conn
from .connectors.base import CalendarConnectorError, CalendarEventPayload, ExternalCalendar
from .models import CalendarAccount, CalendarSyncEvent, CourtDate, ProceedingCalendarTarget

DEFAULT_TZ = getattr(settings, "TIME_ZONE", "America/Vancouver") or "America/Vancouver"

# Hearing statuses that represent a removed/withdrawn hearing (should be removed from calendar)
INACTIVE_HEARING_STATUSES = {
    HearingOccurrence.Status.REMOVED,
    HearingOccurrence.Status.CONSENT_RESOLVED,
}

INACTIVE_COURT_DATE_STATUSES = {
    CourtDate.Status.CANCELLED,
}


def _court_header_lines(proceeding: Proceeding) -> list[str]:
    lines = [f"Case: {proceeding.display_label} ({proceeding.code})"]
    if proceeding.court:
        lines.append(f"Court: {proceeding.court}")
    if proceeding.registry:
        lines.append(f"Registry: {proceeding.registry}")
    if proceeding.court_file_number:
        lines.append(f"Court File No.: {proceeding.court_file_number}")
    return lines


def _tz_or_default(tz_name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo((tz_name or "").strip() or DEFAULT_TZ)
    except Exception:  # noqa: BLE001
        return ZoneInfo("UTC")


def collect_court_events(
    proceeding: Proceeding,
    *,
    include_court_dates: bool = True,
    include_hearings: bool = True,
    include_order_deadlines: bool = True,
) -> list[CalendarEventPayload]:
    """Collect all active, court-safe calendar events for a proceeding."""
    events: list[CalendarEventPayload] = []
    header = _court_header_lines(proceeding)

    if include_court_dates:
        dates = list(CourtDate.objects.filter(proceeding=proceeding).exclude(status__in=INACTIVE_COURT_DATE_STATUSES)
                     .select_related("reply_party__party"))
        shown = reply.Shown(proceeding, dates)
        for cd in dates:
            start_at = cd.start_at
            if cd.end_at and cd.end_at > start_at:
                end_at = cd.end_at
            elif cd.all_day:
                # A calendar day can be 23 or 25 hours. Keep the exclusive
                # end on the following local date even for a late start.
                zone = _tz_or_default(cd.timezone)
                tomorrow = start_at.astimezone(zone).date() + timedelta(days=1)
                end_at = start_at + timedelta(days=1)
                if end_at.astimezone(zone).date() != tomorrow:
                    end_at = datetime.combine(tomorrow, time.min, tzinfo=zone).astimezone(start_at.tzinfo)
            else:
                end_at = start_at + timedelta(hours=1)
            prefix = f"[{proceeding.code}] {cd.get_kind_display()}: {shown.title(cd)}"
            if cd.status == CourtDate.Status.ADJOURNED:
                prefix = f"[ADJOURNED] {prefix}"
            elif cd.status == CourtDate.Status.TENTATIVE:
                prefix = f"[TENTATIVE] {prefix}"
            desc_lines = list(header)
            desc_lines.append(f"Type: {cd.get_kind_display()} ({cd.get_status_display()})")
            if cd.judicial_officer:
                desc_lines.append(f"Judicial Officer: {cd.judicial_officer}")
            if cd.court_notes:
                desc_lines.append("")
                desc_lines.append(cd.court_notes.strip())
            events.append(
                CalendarEventPayload(
                    source_kind=CalendarSyncEvent.SourceKind.COURT_DATE,
                    source_id=cd.id,
                    uid=f"caseorg-court-date-{cd.id}@kestrel-cortex",
                    proceeding_code=proceeding.code,
                    summary=prefix,
                    start_at=start_at,
                    end_at=end_at,
                    all_day=cd.all_day,
                    timezone=cd.timezone or DEFAULT_TZ,
                    location=cd.location or proceeding.court or "",
                    description="\n".join(desc_lines),
                    status="TENTATIVE" if cd.status == CourtDate.Status.TENTATIVE else "CONFIRMED",
                    categories=["Court Date", cd.get_kind_display(), proceeding.code],
                    reminder_minutes=cd.reminder_minutes,
                )
            )

    if include_hearings:
        hearings = (
            HearingOccurrence.objects.filter(
                application__proceeding=proceeding,
                scheduled_for__isnull=False,
            )
            .exclude(status__in=INACTIVE_HEARING_STATUSES)
            .select_related("application")
            .order_by("scheduled_for", "id")
        )
        for h in hearings:
            start_at = h.scheduled_for
            dur = h.duration_minutes or 60
            end_at = start_at + timedelta(minutes=dur)
            prefix = f"[{proceeding.code}] Hearing: {h.application.title}"
            if h.status in (HearingOccurrence.Status.PROPOSED, HearingOccurrence.Status.RESERVED):
                prefix = f"[{h.get_status_display().upper()}] {prefix}"
            elif h.status in (HearingOccurrence.Status.ADJOURNED_DATE, HearingOccurrence.Status.ADJOURNED_GENERALLY):
                prefix = f"[ADJOURNED] {prefix}"
            desc_lines = list(header)
            desc_lines.append(f"Application: {h.application.title} ({h.application.get_route_display()})")
            desc_lines.append(f"Hearing #{h.sequence_number} — Status: {h.get_status_display()}")
            if h.judicial_officer:
                desc_lines.append(f"Judicial Officer: {h.judicial_officer}")
            events.append(
                CalendarEventPayload(
                    source_kind=CalendarSyncEvent.SourceKind.HEARING,
                    source_id=h.id,
                    uid=f"caseorg-hearing-{h.id}@kestrel-cortex",
                    proceeding_code=proceeding.code,
                    summary=prefix,
                    start_at=start_at,
                    end_at=end_at,
                    all_day=False,
                    timezone=DEFAULT_TZ,
                    location=h.location or proceeding.court or "",
                    description="\n".join(desc_lines),
                    status=(
                        "TENTATIVE"
                        if h.status in (HearingOccurrence.Status.PROPOSED, HearingOccurrence.Status.RESERVED)
                        else "CONFIRMED"
                    ),
                    categories=["Court Hearing", proceeding.code],
                    reminder_minutes=60,
                )
            )

    if include_order_deadlines:
        tz = _tz_or_default(DEFAULT_TZ)
        # What is done, on hold, changed by a later order or read from a hidden order is not sent, and is taken back.
        for term in live_terms(proceeding).filter(due_date__isnull=False):
            start_dt = datetime.combine(term.due_date, time(9, 0), tzinfo=tz)
            end_dt = start_dt + timedelta(days=1)
            short_text = (term.exact_text or "").strip().splitlines()[0][:120]
            desc_lines = list(header)
            desc_lines.append(f"Order Term #{term.term_number} ({term.get_kind_display()})")
            kind = "Application" if term.determination.application_id else "Order"
            desc_lines.append(f"{kind}: {pinpoints.belongs_to(term)}")
            if short_text:
                desc_lines.append(f"Term: {short_text}")
            events.append(
                CalendarEventPayload(
                    source_kind=CalendarSyncEvent.SourceKind.ORDER_DEADLINE,
                    source_id=term.id,
                    uid=f"caseorg-order-term-{term.id}@kestrel-cortex",
                    proceeding_code=proceeding.code,
                    summary=f"[{proceeding.code}] Order Deadline: Term #{term.term_number}",
                    start_at=start_dt,
                    end_at=end_dt,
                    all_day=True,
                    timezone=DEFAULT_TZ,
                    location=proceeding.court or "",
                    description="\n".join(desc_lines),
                    status="CONFIRMED",
                    categories=["Court Deadline", proceeding.code],
                    reminder_minutes=1440,
                )
            )

    events.sort(key=lambda e: (e.start_at, e.uid))
    return events


def list_account_calendars(
    account: CalendarAccount,
    *,
    shared_mailbox: str | None = None,
) -> list[ExternalCalendar]:
    if account.kind == CalendarAccount.Kind.MICROSOFT_GRAPH:
        return graph_conn.list_calendars(account, shared_mailbox=shared_mailbox)
    if account.kind == CalendarAccount.Kind.CALDAV:
        return caldav_conn.list_calendars(account)
    raise CalendarConnectorError(f"Unsupported calendar account kind: {account.kind}", status_code=400)


def resolve_target_calendar(
    account: CalendarAccount,
    proceeding: Proceeding,
    *,
    override_calendar_id: str | None = None,
) -> tuple[str, str, bool]:
    """Return (calendar_id, calendar_name, is_proceeding_override)."""
    if override_calendar_id and override_calendar_id.strip():
        return override_calendar_id.strip(), "", True
    target = ProceedingCalendarTarget.objects.filter(
        proceeding=proceeding, account=account, enabled=True
    ).first()
    if target and target.calendar_id.strip():
        return target.calendar_id.strip(), target.calendar_name, True
    return (account.calendar_id or "").strip(), account.calendar_name, False


def _upsert_remote(
    account: CalendarAccount,
    calendar_id: str,
    payload: CalendarEventPayload,
    *,
    external_event_id: str = "",
) -> tuple[str, str]:
    if account.kind == CalendarAccount.Kind.MICROSOFT_GRAPH:
        return graph_conn.upsert_event(
            account, calendar_id, payload, external_event_id=external_event_id
        )
    if account.kind == CalendarAccount.Kind.CALDAV:
        return caldav_conn.upsert_event(
            account, calendar_id, payload, external_event_id=external_event_id
        )
    raise CalendarConnectorError(f"Unsupported calendar account kind: {account.kind}", status_code=400)


def _delete_remote(account: CalendarAccount, calendar_id: str, external_event_id: str) -> None:
    if account.kind == CalendarAccount.Kind.MICROSOFT_GRAPH:
        graph_conn.delete_event(account, calendar_id, external_event_id)
    elif account.kind == CalendarAccount.Kind.CALDAV:
        caldav_conn.delete_event(account, calendar_id, external_event_id)


def sync_proceeding_calendar(
    account: CalendarAccount,
    proceeding: Proceeding,
    *,
    calendar_id: str | None = None,
    dry_run: bool = False,
) -> dict:
    """One-way push of court & trial dates for a proceeding to the chosen calendar."""
    target_cal_id, target_cal_name, is_override = resolve_target_calendar(
        account, proceeding, override_calendar_id=calendar_id
    )
    if not target_cal_id:
        raise CalendarConnectorError(
            "No target calendar is selected. Load calendars and choose a calendar to sync to.",
            status_code=400,
        )

    events = collect_court_events(
        proceeding,
        include_court_dates=account.include_court_dates,
        include_hearings=account.include_hearings,
        include_order_deadlines=account.include_order_deadlines,
    )

    existing_rows = {
        (row.source_kind, row.source_id): row
        for row in CalendarSyncEvent.objects.filter(account=account, proceeding=proceeding)
    }
    active_keys = {(ev.source_kind, ev.source_id) for ev in events}

    created: list[dict] = []
    updated: list[dict] = []
    unchanged: list[dict] = []
    removed: list[dict] = []
    errors: list[dict] = []

    try:
        for ev in events:
            key = (ev.source_kind, ev.source_id)
            # The changed representation of a repeated hour must also update
            # a previously synced event on the next authorised sync.
            wire = graph_conn.for_graph(ev) if account.kind == CalendarAccount.Kind.MICROSOFT_GRAPH else ev
            p_hash = wire.payload_hash()
            row = existing_rows.get(key)

            if row and row.calendar_id == target_cal_id and row.payload_hash == p_hash:
                unchanged.append({"source_kind": ev.source_kind, "source_id": ev.source_id, "summary": ev.summary})
                continue

            if dry_run:
                bucket = updated if row else created
                bucket.append({"source_kind": ev.source_kind, "source_id": ev.source_id, "summary": ev.summary})
                continue

            try:
                # If the user switched this case to a different target calendar, remove from the old calendar first.
                old_ext_id = ""
                if row and row.calendar_id != target_cal_id:
                    _delete_remote(account, row.calendar_id, row.external_event_id)
                elif row:
                    old_ext_id = row.external_event_id

                ext_id, etag = _upsert_remote(account, target_cal_id, wire, external_event_id=old_ext_id)
                CalendarSyncEvent.objects.update_or_create(
                    account=account,
                    source_kind=ev.source_kind,
                    source_id=ev.source_id,
                    defaults={
                        "proceeding": proceeding,
                        "calendar_id": target_cal_id,
                        "external_event_id": ext_id,
                        "external_etag": etag,
                        "payload_hash": p_hash,
                    },
                )
                entry = {
                    "source_kind": ev.source_kind,
                    "source_id": ev.source_id,
                    "summary": ev.summary,
                    "external_event_id": ext_id,
                }
                if row:
                    updated.append(entry)
                else:
                    created.append(entry)
            except CalendarConnectorError as exc:
                errors.append(
                    {"source_kind": ev.source_kind, "source_id": ev.source_id, "summary": ev.summary, "error": str(exc)}
                )

        # Remove previously synced app-owned events whose source court date was cancelled/deleted.
        for key, row in existing_rows.items():
            if key in active_keys:
                continue
            if dry_run:
                removed.append({"source_kind": row.source_kind, "source_id": row.source_id})
                continue
            try:
                _delete_remote(account, row.calendar_id, row.external_event_id)
                row.delete()
                removed.append({"source_kind": row.source_kind, "source_id": row.source_id})
            except CalendarConnectorError as exc:
                errors.append(
                    {"source_kind": row.source_kind, "source_id": row.source_id, "error": str(exc)}
                )

        if not dry_run:
            account.last_synced_at = timezone.now()
            account.last_error = errors[0]["error"] if errors else ""
            account.save(update_fields=["last_synced_at", "last_error", "updated_at"])
    except CalendarConnectorError as exc:
        if not dry_run:
            account.last_error = str(exc)
            account.save(update_fields=["last_error", "updated_at"])
        raise

    return {
        "account_id": account.id,
        "proceeding_code": proceeding.code,
        "calendar_id": target_cal_id,
        "calendar_name": target_cal_name,
        "is_proceeding_override": is_override,
        "dry_run": dry_run,
        "created": created,
        "updated": updated,
        "unchanged": unchanged,
        "removed": removed,
        "errors": errors,
    }


def test_calendar_account(
    account: CalendarAccount,
    *,
    shared_mailbox: str | None = None,
) -> dict:
    """Verify calendar account secret & connectivity and report discovered calendars."""
    cals = list_account_calendars(account, shared_mailbox=shared_mailbox)
    editable = [c for c in cals if c.can_edit]
    return {
        "ok": True,
        "account_id": account.id,
        "kind": account.kind,
        "calendar_count": len(cals),
        "editable_count": len(editable),
        "calendars": [c.to_dict() for c in cals],
    }


def sync_all_proceedings_calendar(
    account: CalendarAccount,
    *,
    dry_run: bool = False,
) -> dict:
    """One-way push of court & trial dates across all active proceedings.

    Uses each proceeding's ProceedingCalendarTarget override when present, falling back
    to the account's default calendar_id. Skips proceedings with an explicit disabled
    target or no resolvable target calendar.
    """
    proceedings = Proceeding.objects.filter(status=Proceeding.Status.ACTIVE).order_by("code")
    disabled_ids = set(
        ProceedingCalendarTarget.objects.filter(account=account, enabled=False).values_list(
            "proceeding_id", flat=True
        )
    )

    results: list[dict] = []
    totals = {"created": 0, "updated": 0, "unchanged": 0, "removed": 0, "errors": 0}
    skipped_cases: list[str] = []

    for proc in proceedings:
        if proc.id in disabled_ids:
            skipped_cases.append(proc.code)
            continue
        cal_id, _cal_name, _is_ovr = resolve_target_calendar(account, proc)
        if not cal_id:
            skipped_cases.append(proc.code)
            continue
        res = sync_proceeding_calendar(account, proc, dry_run=dry_run)
        totals["created"] += len(res["created"])
        totals["updated"] += len(res["updated"])
        totals["unchanged"] += len(res["unchanged"])
        totals["removed"] += len(res["removed"])
        totals["errors"] += len(res["errors"])
        results.append(
            {
                "proceeding_code": proc.code,
                "calendar_id": res["calendar_id"],
                "calendar_name": res["calendar_name"],
                "created": len(res["created"]),
                "updated": len(res["updated"]),
                "unchanged": len(res["unchanged"]),
                "removed": len(res["removed"]),
                "errors": res["errors"],
            }
        )

    return {
        "account_id": account.id,
        "dry_run": dry_run,
        "cases_synced": len(results),
        "cases_skipped": skipped_cases,
        **totals,
        "results": results,
    }
