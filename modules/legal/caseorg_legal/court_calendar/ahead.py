"""What is next in a case: the next court date and, apart from it, the next deadline.

Court dates are the trials, conferences and appearances in the court calendar and the hearings set on applications.
Deadlines are the calendar's deadlines and the terms of orders that have a date. Nothing is worked out here: each date
is one a person recorded. A date stays ahead until its own day ends, in its own time zone.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta

from django.db.models import Q
from django.utils import timezone

from caseorg_core.cases.models import Proceeding
from caseorg_legal.applications.models import HearingOccurrence
from caseorg_legal.applications.requirements import live_terms

from . import reply
from .models import CourtDate
from .sync import DEFAULT_TZ, INACTIVE_COURT_DATE_STATUSES, INACTIVE_HEARING_STATUSES, _tz_or_default

DATE_NOT_AHEAD = INACTIVE_COURT_DATE_STATUSES | {CourtDate.Status.COMPLETED, CourtDate.Status.ADJOURNED}
# An adjourned hearing keeps the date it was moved from; the new date is a hearing of its own.
HEARING_NOT_AHEAD = INACTIVE_HEARING_STATUSES | {
    HearingOccurrence.Status.HEARD,
    HearingOccurrence.Status.DECISION_RESERVED,
    HearingOccurrence.Status.ADJOURNED_DATE,
    HearingOccurrence.Status.ADJOURNED_GENERALLY,
}


def _still_ahead(until: datetime, tz_name: str, now: datetime) -> bool:
    zone = _tz_or_default(tz_name)
    return until.astimezone(zone).date() >= now.astimezone(zone).date()


def _item(source: str, row, *, title: str, kind_label: str, start_at: datetime, all_day: bool, tz: str,
          location: str = "", application_id: int | None = None, basis: str = "", reply_to: dict | None = None) -> dict:
    return {
        "source": source,
        "id": row.id,
        "title": title,
        "kind_label": kind_label,
        "start_at": start_at.isoformat(),
        "all_day": all_day,
        "timezone": tz,
        "status": row.status,
        "status_label": row.get_status_display(),
        "location": location,
        "application_id": application_id,
        # Where the date comes from (due.py); empty when nobody has said.
        "basis": basis,
        "reply_to": reply_to,
    }


def _court_date(row: CourtDate | None, shown: reply.Shown) -> dict | None:
    return row and _item(
        "court_date", row, title=shown.title(row), kind_label=row.get_kind_display(), start_at=row.start_at,
        all_day=row.all_day, tz=row.timezone or DEFAULT_TZ, location=row.location, basis=row.basis, reply_to=shown.document(row),
    )


def _hearing(row: HearingOccurrence | None) -> dict | None:
    return row and _item(
        "hearing", row, title=row.application.title, kind_label="Application hearing", start_at=row.scheduled_for,
        all_day=False, tz=DEFAULT_TZ, location=row.location, application_id=row.application_id,
    )


def _order_term(row) -> dict | None:
    if row is None:
        return None
    lines = (row.exact_text or "").strip().splitlines()
    return _item(
        # Nine in the morning, as the outside calendar has it: the day is the same whichever clock rules read it.
        "order_term", row, title=lines[0][:120] if lines else "", kind_label=f"Order term {row.term_number}",
        start_at=datetime.combine(row.due_date, time(9), tzinfo=_tz_or_default(DEFAULT_TZ)),
        all_day=True, tz=DEFAULT_TZ, application_id=row.determination.application_id, basis=row.due_basis,
    )


def _soonest(*items: dict | None) -> dict | None:
    return min((i for i in items if i), key=lambda i: datetime.fromisoformat(i["start_at"]), default=None)


def court_ahead(proceeding: Proceeding) -> dict:
    now = timezone.now()
    # Far enough back for every time zone; the exact day is checked in the date's own zone below.
    recent = now - timedelta(days=2)
    dates = [
        d for d in CourtDate.objects.filter(proceeding=proceeding).select_related("reply_to")
        .filter(Q(start_at__gte=recent) | Q(end_at__gte=recent))
        .exclude(status__in=DATE_NOT_AHEAD)
        .order_by("start_at", "id")
        if _still_ahead(d.end_at or d.start_at, d.timezone, now)
    ]
    hearings = (
        HearingOccurrence.objects.filter(application__proceeding=proceeding, scheduled_for__gte=recent)
        .exclude(status__in=HEARING_NOT_AHEAD)
        .select_related("application")
        .order_by("scheduled_for", "id")
    )
    hearing = next((h for h in hearings if _still_ahead(h.scheduled_for, DEFAULT_TZ, now)), None)
    today = now.astimezone(_tz_or_default(DEFAULT_TZ)).date()
    term = live_terms(proceeding).filter(due_date__gte=today).order_by("due_date", "id").first()

    def first(deadline: bool) -> CourtDate | None:
        return next((d for d in dates if (d.kind == CourtDate.Kind.DEADLINE) == deadline), None)

    court, deadline = first(False), first(True)
    shown = reply.Shown(proceeding, [d for d in (court, deadline) if d])
    return {
        "next_court": _soonest(_court_date(court, shown), _hearing(hearing)),
        "next_deadline": _soonest(_court_date(deadline, shown), _order_term(term)),
    }
