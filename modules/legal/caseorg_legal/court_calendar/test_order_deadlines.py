"""Which terms of orders reach an outside calendar. No calendar is ever contacted: the connector is replaced."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone

from caseorg_core.review.models import Restriction
from caseorg_legal.analysis.test_proof import w  # noqa: F401  (a fixture)
from caseorg_legal.applications.models import CourtDetermination
from caseorg_legal.applications.test_requirements import hide, r  # noqa: F401  (r is the fixture)

from . import sync
from .connectors.base import CalendarConnectorError
from .models import CalendarAccount, CalendarSyncEvent

pytestmark = pytest.mark.django_db


def sent(r):  # noqa: F811
    return {e.source_id for e in sync.collect_court_events(r["x1"]) if e.source_kind == "order_deadline"}


@pytest.fixture
def due(r):  # noqa: F811
    return lambda **kw: r["term"](due_date=timezone.localdate() + timedelta(days=9), **kw)


def test_only_dates_still_to_be_met_are_sent(r, due):  # noqa: F811
    kept = {due(status=s).id for s in ("active", "appealed", "breach_alleged", "extended", "varied")}
    for status in ("complied", "satisfied", "stayed", "replaced", "set_aside"):
        due(status=status)
    due(status="extended", changed_by_id=min(kept))
    r["term"]()  # no date
    assert sent(r) == kept


def test_a_date_of_a_hidden_order_is_not_sent(r, due):  # noqa: F811
    result = CourtDetermination.objects.create(application=r["app"], order_family=r["secret"].family, created_by=r["user"])
    gone = {due(source_version=r["secret"], source_page=1).id, due(determination=result).id}
    kept = due(source_version=r["order"], source_page=1).id
    assert sent(r) == gone | {kept}
    hide(r)
    assert sent(r) == {kept}
    export = r["client"].get("/api/proceedings/X1/calendar/export.ics").content.decode()
    assert export.count("BEGIN:VEVENT") == 1


def test_a_date_already_sent_is_taken_back_and_returns_with_the_order(r, due):  # noqa: F811
    account = CalendarAccount.objects.create(name="Made up", kind="microsoft_graph", calendar_id="cal", created_by=r["user"])
    term = due(source_version=r["secret"], source_page=1)
    calls = []

    def upsert(_account, _calendar, payload, **_kw):
        calls.append(("put", payload.source_id))
        return f"ev-{payload.source_id}", "tag"

    def delete(_account, _calendar, event_id):
        calls.append(("delete", event_id))

    def run():
        calls.clear()
        with patch.object(sync.graph_conn, "upsert_event", upsert), patch.object(sync.graph_conn, "delete_event", delete):
            sync.sync_proceeding_calendar(account, r["x1"])
        return list(calls)

    assert run() == [("put", term.id)]
    hide(r)
    with patch.object(sync.graph_conn, "delete_event", side_effect=CalendarConnectorError("offline")):
        assert sync.sync_proceeding_calendar(account, r["x1"])["errors"]
    assert CalendarSyncEvent.objects.count() == 1  # still known, so the next run takes it back
    assert run() == [("delete", f"ev-{term.id}")]
    assert not CalendarSyncEvent.objects.exists()
    Restriction.objects.all().delete()
    assert run() == [("put", term.id)]
