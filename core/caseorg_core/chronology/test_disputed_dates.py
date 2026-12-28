"""When an event reads "Disputed": a competing version, or a date or time that cannot fit another one recorded for it.
Made-up events; every screen takes this from ``date_compare.conflicting``."""

import pytest
from django.contrib.auth import get_user_model

from caseorg_core.cases.models import Proceeding

from . import grid
from .date_compare import conflicting
from .models import Event, EventAccount, EventLink
from .services import View, _events_qs, event_payload
from .test_date_compare import MARCH, VAN, d

LATER = EventAccount.Relation.LATER_ACCOUNT


@pytest.mark.parametrize(("event", "accounts", "expected"), [
    (MARCH, [d("2024-03-12")], set()),
    (d("2024-03-12"), [MARCH], set()),
    (d("2024-03-12"), [d("2024-06-01", qualifier="about")], set()),
    (d("2024-03-12"), [d(None, "unknown")], set()),
    (d("2024-03-12"), [d("2024-03-13")], {1}),
    (d("2024-03-12", at="09:00", zone=VAN), [d("2024-03-12", at="09:30", zone=VAN)], {1}),
    # Two accounts that cannot both be right, though each fits the event's own month.
    (MARCH, [d("2024-03-05"), d("2024-03-12"), MARCH], {1, 2}),
    (d(None, "unknown"), [d("2024-03-05"), d("2024-03-12")], {1, 2}),
    (d("2024-03-12"), [d("2024-03-12"), d("2024-03-12")], set()),
    (d("2024-03-12"), [], set()),
])
def test_which_accounts_conflict(event, accounts, expected):
    rows = [{**a, "id": n} for n, a in enumerate(accounts, 1)]
    assert conflicting(event, rows) == expected


@pytest.mark.django_db
@pytest.mark.parametrize(("precision", "start", "qualifier", "mark", "disputed"), [
    ("month", "2024-03-01", "on", "less_exact", False),
    ("day", "2024-05-20", "about", "approximate", False),
    ("day", "2024-03-12", "on", "same_date", False),
    ("day", "2024-03-13", "on", "different_date", True),
])
def test_less_exact_is_not_disputed_and_one_day_apart_is(precision, start, qualifier, mark, disputed):
    user = get_user_model().objects.create_user("made-up")
    c1 = Proceeding.objects.create(code="C1", court_file_number="S-1", court="Test", title="Made up", is_synthetic=True)
    event = Event.objects.create(description="Made-up inspection", precision="day", date_start="2024-03-12",
                                 created_by=user)
    EventLink.objects.create(event=event, proceeding=c1)
    EventAccount.objects.create(event=event, relation=LATER, precision=precision, date_start=start,
                                date_qualifier=qualifier, source_text="Made-up letter", created_by=user)
    row = event_payload(_events_qs().get(id=event.id), [View(c1)])
    (account,) = row["accounts"]
    assert account["date_mark"]["mark"] == mark
    assert (row["disputed"], account["differs_from_event"]) == (disputed, disputed)
    assert grid.values(row, "status", "C1") == ["disputed" if disputed else "not_disputed"]
