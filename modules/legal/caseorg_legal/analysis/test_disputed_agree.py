"""Every screen says the same about the same dates: chronology, timeline, key events, reports and the AI's view.

World of ``test_timeline``; made-up accounts of E1 (March 12, 2024) and E4 (May 2024)."""

from datetime import date, time

import pytest

from caseorg_core.chronology.models import EventAccount
from caseorg_core.chronology.services import View, _events_qs, event_payload

from . import ai_tools
from .services import metrics, snapshots
from .test_timeline import everything, t, tl  # noqa: F401  (t is the fixture)


def said_by_each_screen(t, event):  # noqa: F811
    from caseorg_core.cases.models import Proceeding

    case = Proceeding.objects.get(code="T1")
    (listed,) = [e for e in t["client"].get("/api/proceedings/T1/chronology").json()["events"] if e["id"] == event.id]
    key = next(r for r in metrics.key_events(case, None, mode="strict")["rows"] if r["event"]["id"] == event.id)
    data, _ = snapshots.build(case, event.created_by,
                              {"kind": "chronology", "audience": "private", "scope": {"kind": "case"}})
    row = next(r for r in data["chronology"]["rows"] if r["description"] == event.description)
    payload = event_payload(_events_qs().get(id=event.id), [View(case)])

    class Everything:
        def prime(self, ids): ...

        def anchor_ok(self, anchor_id):
            return True

    return {
        "chronology": listed["disputed"],
        "timeline": everything(tl(t["client"]))[f"event:{event.id}"]["disputed"],
        "key events": key["metrics"]["dispute"]["disputed"],
        "export": bool(row["dispute"]),
        "AI": ai_tools._filter_event(payload, Everything())["disputed"],
    }


@pytest.mark.parametrize(("which", "accounts", "disputed"), [
    ("e1", [{"precision": "month", "date_start": date(2024, 3, 1)}], False),
    ("e1", [{"precision": "year", "date_start": date(2024, 1, 1)}], False),
    ("e1", [{"date_start": date(2024, 6, 1), "date_qualifier": "about"}], False),
    ("e1", [{"date_start": date(2024, 3, 10), "date_end": date(2024, 3, 20), "range_meaning": "between"}], False),
    ("e1", [{"precision": "unknown"}], False),
    ("e1", [{"date_start": date(2024, 3, 13)}], True),
    ("e1", [{"date_start": date(2024, 3, 1), "precision": "month", "date_qualifier": "before"}], True),
    ("e2", [{"date_start": date(2024, 3, 18), "time": time(17, 5), "timezone": "America/Toronto"}], False),
    ("e2", [{"date_start": date(2024, 3, 18), "time": time(14, 5), "timezone": "America/Toronto"}], True),
    # Two accounts that each fit "May 2024" and cannot both be right.
    ("e4", [{"date_start": date(2024, 5, 6)}, {"date_start": date(2024, 5, 7)}], True),
    ("e4", [{"date_start": date(2024, 5, 6)}, {"date_start": date(2024, 5, 6)}], False),
])
def test_every_screen_agrees(t, which, accounts, disputed):  # noqa: F811
    event = t[which]
    t["hidden"].delete()  # an export leaves out an event with an account this case may not see
    for fields in accounts:
        EventAccount.objects.create(event=event, relation="later_account", source_text="Made-up letter",
                                    created_by=event.created_by, **{"precision": "day", **fields})
    assert said_by_each_screen(t, event) == dict.fromkeys(
        ("chronology", "timeline", "key events", "export", "AI"), disputed)
