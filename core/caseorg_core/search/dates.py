"""``date:``, ``before:`` and ``after:`` in search.

A value is a day, a month or a year (``2025-03-14``, ``2025-03``, ``2025``); ``date:`` also takes a range with ``..``,
open at either end. A month or a year means all of it, and ``before:`` and ``after:`` include the date given (the same
as in the mailbox). Together they describe one period.

Which date is meant is never guessed:

- by itself, the period is compared with the date an event happened, the date a message was sent and the date a
  document bears;
- with ``date:occurrence``, only with the date an event happened;
- with ``date:statement``, only with the date an account of an event was given (accounts shown in this case only).

An event known only to the month or year, or lasting several days, matches when any part of it falls in the period.
Records without the date in question never match.
"""

from __future__ import annotations

import calendar
import re
from datetime import date, timedelta

from django.db.models import Q

from .record_filters import FilterProblem, Picked, item_passages

NAMES = ("date", "before", "after")
DIMENSIONS = ("occurrence", "statement")
PERIOD = re.compile(r"(\d{4})(?:-(\d{1,2})(?:-(\d{1,2}))?)?")
HOW = "Write a day, month or year, for example 2025-03-14, 2025-03 or 2025."


def period(text: str, name: str = "date") -> tuple[date, date]:
    """First and last day of a day, month or year."""
    m = PERIOD.fullmatch(text.strip())
    try:
        if not m:
            raise ValueError
        year, month, day = (int(p) if p else None for p in m.groups())
        first = date(year, 1 if month is None else month, 1 if day is None else day)
        if day is not None:
            return first, first
        last_month = month or 12
        return first, date(year, last_month, calendar.monthrange(year, last_month)[1])
    except ValueError:
        raise FilterProblem(f"{name}:{text} is not a date this search can read. {HOW}") from None


def check(name: str, value: str) -> tuple[date | None, date | None]:
    """The (first, last) day ``name:value`` means; an open end is None. Raises FilterProblem."""
    if name == "before":
        return None, period(value, name)[1]
    if name == "after":
        return period(value, name)[0], None
    if value.lower() in DIMENSIONS:
        return None, None
    if ".." not in value:
        return period(value)
    start, _, end = (part.strip() for part in value.partition(".."))
    if not start and not end:
        raise FilterProblem("date:.. needs a date on at least one side, for example date:2025-03..2025-05.")
    first = period(start)[0] if start else None
    last = period(end)[1] if end else None
    if first and last and first > last:
        raise FilterProblem(f"date:{value} ends before it starts.")
    return first, last


def pick(v, scopes: list[tuple[str, str]]) -> Picked:
    """Everything dated inside the period the given ``date:``, ``before:`` and ``after:`` filters describe."""
    first = last = None
    dimensions = set()
    for name, value in scopes:
        if name not in NAMES:
            continue
        if name == "date" and value.lower() in DIMENSIONS:
            dimensions.add(value.lower())
            continue
        start, end = check(name, value)
        first = max(filter(None, (first, start)), default=None)
        last = min(filter(None, (last, end)), default=None)
    if len(dimensions) > 1:
        raise FilterProblem("Use either date:occurrence or date:statement, not both.")
    if first and last and first > last:
        raise FilterProblem("These dates have no day in common, so nothing can match.")
    if dimensions == {"statement"}:
        return Picked(keys={f"event:{pk}" for pk in _stated(v, first, last)})
    keys = {f"event:{pk}" for pk in _happened(v, first, last)}
    if dimensions:
        return Picked(keys=keys)
    return _sources(v, first, last, keys)


def _between(field: str, first: date | None, last: date | None) -> Q:
    q = Q(**{f"{field}__isnull": False})
    if first:
        q &= Q(**{f"{field}__gte": first})
    return q & Q(**{f"{field}__lte": last}) if last else q


def _happened(v, first, last) -> set[int]:
    from caseorg_core.chronology.models import Precision
    from caseorg_core.chronology.services import visible_events

    out = set()
    rows = visible_events(v.p).exclude(precision=Precision.UNKNOWN).values_list(
        "id", "precision", "date_start", "date_end")
    for pk, precision, start, end in rows:
        end = end or start
        if precision == Precision.YEAR:
            end = date(end.year, 12, 31)
        elif precision == Precision.MONTH:
            end = date(end.year, end.month, calendar.monthrange(end.year, end.month)[1])
        if (first is None or end >= first) and (last is None or start <= last):
            out.add(pk)
    return out


def _stated(v, first, last) -> set[int]:
    from caseorg_core.chronology.models import EventAccount
    from caseorg_core.chronology.services import View

    view = View(v.p)
    accounts = EventAccount.objects.filter(_between("recorded_on", first, last), event__links__proceeding=v.p)
    accounts = accounts.select_related("anchor__version", "evidence_use__anchor__version")
    return {a.event_id for a in accounts if view.account_visible(a)}


def _sources(v, first, last, keys: set[str]) -> Picked:
    """Messages by when they were sent, documents by the date they bear, chat messages one by one."""
    from caseorg_core.chats.models import ChatMessage, ChatSource
    from caseorg_core.correspondence.services import visibility
    from caseorg_core.correspondence.services.ingest import AREA

    items = {i.id for i in v.sc.items.values()
             if i.document_date and (not first or i.document_date >= first) and (not last or i.document_date <= last)}
    sent = visibility.messages(v.p).filter(sent_at__isnull=False)
    if first:
        sent = sent.filter(sent_at__date__gte=first)
    if last:
        sent = sent.filter(sent_at__date__lte=last)
    for pk, item, area in sent.values_list("id", "evidence_item_id", "evidence_item__area"):
        items.add(item)
        if area == AREA:
            keys.add(f"correspondence:{pk}")
    passages = item_passages(v.sc, items)

    # Each chat's own clock correction; the dates are the ones the chat screens show.
    by_offset: dict[int, list[int]] = {}
    for version, offset in ChatSource.objects.filter(version_id__in=v.sc.versions).values_list(
            "version_id", "clock_offset_seconds"):
        by_offset.setdefault(offset or 0, []).append(version)
    for offset, versions in by_offset.items():
        when = Q(sent_at__isnull=False)
        # A correction of several days can take either midnight past the
        # calendar limits. A bound beyond every message either excludes
        # the whole group or imposes no restriction on that side.
        if first:
            try:
                when &= Q(sent_at__gte=_day_start(first) - timedelta(seconds=offset))
            except OverflowError:
                if offset < 0:
                    continue
        if last:
            try:
                when &= Q(sent_at__lt=_day_start(last) + timedelta(days=1, seconds=-offset))
            except OverflowError:
                if offset > 86400:
                    continue
        chat = in_scope_messages(v.sc, ChatMessage.objects.filter(when, run__version_id__in=versions))
        items |= set(chat.order_by().values_list("run__version__evidence_item_id", flat=True).distinct())
        passages |= Q(pk__in=chat.order_by().values("block_id"))
    keys |= {f"item:{i}" for i in items if i in v.sc.items}
    return Picked(keys=keys, passages=passages)


def in_scope_messages(sc, messages):
    """Chat messages of current readings only, without those left out of this case."""
    messages = messages.filter(run_id__in=sc.run_ids)
    return messages if sc.out_of_scope is None else messages.exclude(pk__in=sc.out_of_scope.values("pk"))


def _day_start(day: date):
    from datetime import datetime, time

    from django.utils import timezone

    return timezone.make_aware(datetime.combine(day, time.min))
