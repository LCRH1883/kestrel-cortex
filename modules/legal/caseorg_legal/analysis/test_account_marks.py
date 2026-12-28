"""Marks between people's accounts of the same event (chronology ``?marks=``). Made-up people and dates only."""

from datetime import date

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from caseorg_core.cases.models import Party, ProceedingParty

from .test_incidents import _acc, _event, get, w  # noqa: F401 - pytest fixture

URL = "/api/proceedings/I1/chronology"


def _marks(w, *people):
    body = get(w["client"], f"{URL}?marks=" + ",".join(str(p.pk) for p in people))
    return {(m["event"], m["party"], m["right"]): m for m in body["account_marks"]}


@pytest.fixture
def people(w):
    kim = Party.objects.create(name="Kim Park", kind="person")
    sam = Party.objects.create(name="Sam Roy", kind="person")
    for p in (kim, sam):
        ProceedingParty.objects.create(proceeding=w["i1"], party=p, role="witness", side="neutral")
    return kim, sam


def test_each_account_is_marked_against_the_first_person(w, people):
    kim, sam = people
    user, event = w["user"], _event(w["user"], "Membrane inspected", [w["i1"]], date(2024, 3, 12))
    _acc(user, event, w["shared"], party=w["lee"])
    _acc(user, event, w["shared"], party=w["lee"], date_start=date(2024, 3, 20), relation="later_account")
    fits = _acc(user, event, w["shared"], party=kim, date_start=date(2024, 3, 20))
    far = _acc(user, event, None, party=kim, date_start=date(2024, 3, 26), relation="later_account")
    month = _acc(user, event, None, party=sam, precision="month", date_start=date(2024, 3, 1))
    marks = _marks(w, w["lee"], kim, sam)
    # Different only when it fits none of the first person's accounts, and then from the nearest one.
    assert marks[event.pk, kim.pk, fits.pk]["date"] == "same_date"
    assert marks[event.pk, kim.pk, fits.pk]["page"] == "shared_passage"
    assert (marks[event.pk, kim.pk, far.pk]["date"], marks[event.pk, kim.pk, far.pk]["days_apart"]) == ("different_date", 6)
    assert marks[event.pk, sam.pk, month.pk]["date"] == "less_exact"
    assert marks[w["core1"].pk, kim.pk, None]["only"] == "left"


def test_a_hidden_account_reads_as_nothing_recorded(w, people):
    kim = people[0]
    _acc(w["user"], w["core1"], w["hidden"], party=kim, date_start=date(2024, 5, 1))
    mark = _marks(w, w["lee"], kim)[w["core1"].pk, kim.pk, None]
    assert mark == {"event": w["core1"].pk, "party": kim.pk, "left": None, "right": None, "date": None,
                    "days_apart": None, "hint": None, "file": None, "page": None, "only": "left"}


def test_marks_need_two_to_four_people(w):
    for bad in ("1", "1,x", "1,2,3,4,5", "²,3"):
        assert get(w["client"], f"{URL}?marks={bad}", 400)
    assert "account_marks" not in get(w["client"], URL)


def test_marks_ask_the_database_nothing_more(w, people):
    def count(query):
        with CaptureQueriesContext(connection) as queries:
            get(w["client"], URL + query)
        return len(queries)

    count("")
    assert count(f"?marks={w['lee'].pk},{people[0].pk}") == count("")


def test_an_account_says_how_its_date_compares_with_the_event(w):
    event = _event(w["user"], "Report received", [w["i1"]], date(2024, 3, 18))
    _acc(w["user"], event, w["shared"], precision="month", date_start=date(2024, 3, 1))
    row = next(e for e in get(w["client"], URL)["events"] if e["id"] == event.pk)
    assert row["accounts"][0]["date_mark"] == {"mark": "less_exact", "days_apart": None, "hint": None}
