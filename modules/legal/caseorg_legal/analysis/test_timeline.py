"""Timeline lenses.

Small synthetic world built here (no seed data):

- T1, T2: two proceedings. Source ``EV-T1`` is permitted in both; ``EV-RX`` only in T2 (so restricted in T1).
- E1 March 12, 2024 (T1+T2): original account (EV-T1, recorded March 12), corroborating account by Pat Lee
  recorded April 4 (EV-T1), and a later account recorded April 20 that rests on EV-RX (visible only in T2).
- E2 March 18, 2024 14:05 America/Vancouver (T1). E4 May 2024, month precision (T1). E5 undated (T1).
- E6 "between March 1 and March 9, 2024" (T1); recorded relation E6 precedes E1.
- E7 March 20, 2024 (T2 only).
- Claim A1 (T1): E1 core, E6 earlier context, E4 and E5 later context.
- INC-1 (T1): E1 core, E6 contributing, E4 aftermath, E2 context, E5 context. INC-9 belongs to T2.
"""

import json
import re
from datetime import date, time

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.cases.models import ClaimIssue, Party, Proceeding, ProceedingParty
from caseorg_core.chronology.models import ClaimEvent, Event, EventAccount, EventLink, EventRelation, EventRole

from .models import Incident, IncidentEvent
from .test_graph import PASSWORD, _source

GENERIC = {"detail": "No such record in this proceeding."}
DATE_KEYS = ("id", "type", "start", "end", "display", "precision", "range_meaning", "time", "timezone",
             "date_text", "date_label", "uncertain")


def _ev(user, desc, procs, **dates):
    e = Event.objects.create(description=desc, created_by=user, **dates)
    for p in procs:
        EventLink.objects.create(event=e, proceeding=p)
    return e


@pytest.fixture
def t(db):
    user = get_user_model().objects.create_user("timeliner", password=PASSWORD)
    t1, t2 = (
        Proceeding.objects.create(code=f"T{i}", court_file_number=f"S-T{i}", court="Test", title=f"Timeline {i}",
                                  is_synthetic=True)
        for i in (1, 2)
    )
    _, _, shared = _source(user, "EV-T1", [t1, t2])
    _, _, private = _source(user, "EV-RX", [t2])
    lee = Party.objects.create(name="Pat Lee", kind="person")
    ProceedingParty.objects.create(proceeding=t1, party=lee, role="plaintiff", side="ours")

    day = {"precision": "day"}
    e1 = _ev(user, "Stop-work instruction given on site", [t1, t2], date_start=date(2024, 3, 12), **day)
    e2 = _ev(user, "Crane inspection call", [t1], date_start=date(2024, 3, 18), time=time(14, 5),
             timezone="America/Vancouver", **day)
    e4 = _ev(user, "Payment withheld", [t1], precision="month", date_start=date(2024, 5, 1))
    e5 = _ev(user, "Undated site memo", [t1], precision="unknown")
    e6 = _ev(user, "Gate access disrupted", [t1], date_start=date(2024, 3, 1), date_end=date(2024, 3, 9),
             range_meaning="between", **day)
    e7 = _ev(user, "T2-only crane booking", [t2], date_start=date(2024, 3, 20), **day)

    original = EventAccount.objects.create(event=e1, anchor=shared, recorded_on=date(2024, 3, 12),
                                           date_start=date(2024, 3, 12), created_by=user, **day)
    corr = EventAccount.objects.create(event=e1, anchor=shared, relation="corroborating", party=lee,
                                       recorded_on=date(2024, 4, 4), date_start=date(2024, 3, 12),
                                       wording="Lee confirms the instruction", created_by=user, **day)
    hidden = EventAccount.objects.create(event=e1, anchor=private, relation="later_account",
                                         recorded_on=date(2024, 4, 20), date_start=date(2024, 3, 12),
                                         wording="Restricted later account", created_by=user, **day)
    EventRelation.objects.create(from_event=e6, to_event=e1, kind="precedes", created_by=user)
    EventRole.objects.create(event=e1, party=lee, role="actor")
    EventRole.objects.create(event=e2, party=lee, role="witness")

    pp = ProceedingParty.objects.get(proceeding=t1, party=lee)
    claim = ClaimIssue.objects.create(proceeding=t1, local_id="A1", title="Wrongful stop-work", advanced_by=pp)
    for e, role in ((e1, "core"), (e6, "earlier_context"), (e4, "later_context"), (e5, "later_context")):
        ClaimEvent.objects.create(claim=claim, event=e, role=role)
    inc = Incident.objects.create(proceeding=t1, local_id="INC-1", label="Site stoppage", created_by=user)
    for e, role in ((e1, "core"), (e6, "contributing"), (e4, "aftermath"), (e2, "context"), (e5, "context")):
        IncidentEvent.objects.create(incident=inc, event=e, role=role)
    other = Incident.objects.create(proceeding=t2, local_id="INC-9", label="T2 incident", created_by=user)
    IncidentEvent.objects.create(incident=other, event=e1)

    client = APIClient(HTTP_HOST="localhost")
    assert client.login(username="timeliner", password=PASSWORD)
    return {"client": client, "e1": e1, "e2": e2, "e4": e4, "e5": e5, "e6": e6, "e7": e7, "lee": lee,
            "original": original, "corr": corr, "hidden": hidden, "inc": inc}


def tl(client, code="T1", query="", status=200):
    resp = client.get(f"/api/proceedings/{code}/analysis/timeline?{query}")
    assert resp.status_code == status, resp.content
    return resp.json()


def by_id(rows):
    return {r["id"]: r for r in rows}


def everything(out):
    c = out["context"]
    return by_id(out["items"] + c["earlier"] + c["later"] + c["undated"])


# ------------------------------------------------------------------ March event with an April corroborating account


def test_march_event_with_april_corroboration_is_a_linked_later_account(t):
    out = tl(t["client"])
    assert out["lens"] == "case" and out["dimension"] == "occurrence" and out["mode"] == "union"
    assert out["cases"] == ["T1"] and out["truncated"] is False
    items = by_id(out["items"])
    e1 = items[f"event:{t['e1'].id}"]
    assert (e1["start"], e1["end"], e1["display"], e1["date_label"]) == ("2024-03-12", None, "point", "March 12, 2024")
    assert e1["uncertain"] is False and e1["group"] == "incident:INC-1"
    assert e1["incidents"] == [{"local_id": "INC-1", "label": "Site stoppage", "role": "core", "role_label": "Core"}]
    acc = items[f"account:{t['corr'].id}"]
    assert acc["type"] == "account" and acc["event_id"] == t["e1"].id and acc["account_id"] == t["corr"].id
    assert (acc["start"], acc["display"], acc["date_label"]) == ("2024-04-04", "point", "April 4, 2024")
    assert acc["group"] == "later_accounts" and acc["describes"] == {"event_id": t["e1"].id,
                                                                    "date_label": "March 12, 2024"}
    assert acc["party"]["name"] == "Pat Lee" and acc["source"]["label"] == "EV-T1"
    link = {"from": f"event:{t['e1'].id}", "to": f"account:{t['corr'].id}", "kind": "later_account",
            "relation": "corroborating", "label": "Corroboration (April 4, 2024)"}
    assert link in out["links"]
    # The original record (same day) is not a later account.
    assert f"account:{t['original'].id}" not in items
    assert out["groups"] == [{"id": "incident:INC-1", "label": "INC-1 · Site stoppage", "order": 1},
                             {"id": "later_accounts", "label": "Later accounts", "order": 2}]
    # T2's own incident never groups T1's view; T2-only events are "Not in an incident".
    union = tl(t["client"], query="compare=T2")
    assert [g["id"] for g in union["groups"]] == ["incident:INC-1", "none", "later_accounts"]
    assert everything(union)[f"event:{t['e7'].id}"]["group"] == "none"


def test_restricted_account_is_not_an_item_link_or_count(t):
    out = tl(t["client"])
    every = everything(out)
    hid = f"account:{t['hidden'].id}"
    assert hid not in every and all(hid not in (lk["from"], lk["to"]) for lk in out["links"])
    assert every[f"event:{t['e1'].id}"]["account_count"] == 2
    raw = json.dumps(out)
    assert "EV-RX" not in raw and "Restricted later account" not in raw
    # T2 may see it.
    t2 = everything(tl(t["client"], "T2"))
    assert t2[hid]["date_label"] == "April 20, 2024" and t2[hid]["cases"] == ["T2"]


def test_month_precision_spans_the_month_without_a_day(t):
    e4 = everything(tl(t["client"]))[f"event:{t['e4'].id}"]
    assert (e4["start"], e4["end"], e4["display"]) == ("2024-05-01", "2024-06-01", "range")
    assert e4["uncertain"] is True and e4["precision"] == "month"
    assert e4["date_label"] == "May 2024" and not re.search(r"\b1\b|\d+,", e4["date_label"])


def test_undated_event_only_in_undated_context(t):
    out = tl(t["client"])
    eid = f"event:{t['e5'].id}"
    assert eid not in by_id(out["items"])
    und = by_id(out["context"]["undated"])[eid]
    assert und["start"] is None and und["end"] is None and und["display"] is None
    assert und["date_label"] == "Date unknown"
    # Still there with a window set, for every lens that includes it.
    for q in ("from=2024-03-01&to=2024-03-31", "lens=claim&claim=A1&from=2024-03-01&to=2024-03-31",
              "lens=incident&incident=INC-1&from=2024-04-01"):
        out = tl(t["client"], query=q)
        assert eid in by_id(out["context"]["undated"]) and eid not in by_id(out["items"])


def test_between_range_is_uncertain_and_time_zone_shown_as_recorded(t):
    every = everything(tl(t["client"]))
    e6 = every[f"event:{t['e6'].id}"]
    assert (e6["start"], e6["end"], e6["display"]) == ("2024-03-01", "2024-03-10", "range")
    assert e6["uncertain"] is True and e6["range_meaning"] == "between"
    assert e6["date_label"] == "Between March 1, 2024 and March 9, 2024"
    e2 = every[f"event:{t['e2'].id}"]
    assert (e2["start"], e2["display"], e2["time"], e2["timezone"]) == (
        "2024-03-18T14:05", "point", "14:05", "America/Vancouver")
    assert e2["date_label"] == "March 18, 2024, 14:05 (America/Vancouver)" and e2["uncertain"] is False
    # No time recorded: none shown.
    e1 = every[f"event:{t['e1'].id}"]
    assert e1["time"] is None and "T" not in e1["start"] and ":" not in e1["date_label"]


def test_window_moves_linked_items_to_context(t):
    c = t["client"]
    e1, e2, e4, e6 = (f"event:{t[k].id}" for k in ("e1", "e2", "e4", "e6"))
    corr = f"account:{t['corr'].id}"
    out = tl(c, query="lens=claim&claim=A1&from=2024-03-10&to=2024-03-31")
    assert out["window"] == {"from": "2024-03-10", "to": "2024-03-31"}
    assert set(by_id(out["items"])) == {e1}
    assert set(by_id(out["context"]["earlier"])) == {e6}
    assert set(by_id(out["context"]["later"])) == {e4, corr}
    assert any(lk["to"] == corr for lk in out["links"])
    # Case lens: unlinked out-of-window events are left out; a relation to an in-window event keeps E6.
    out = tl(c, query="from=2024-03-10&to=2024-03-15")
    assert set(by_id(out["items"])) == {e1}
    assert set(by_id(out["context"]["earlier"])) == {e6}
    assert set(by_id(out["context"]["later"])) == {corr}
    assert e2 not in everything(out) and e4 not in everything(out)
    rel = next(lk for lk in out["links"] if lk["kind"] == "relation")
    assert (rel["from"], rel["to"], rel["relation_kind"], rel["label"]) == (e6, e1, "precedes", "Precedes")
    # A window containing only the later account keeps its event as earlier context.
    out = tl(c, query="from=2024-04-01&to=2024-04-30")
    assert set(by_id(out["items"])) == {corr} and e1 in by_id(out["context"]["earlier"])
    assert tl(c, query="from=2024-04-30&to=2024-04-01", status=400)["code"] == "invalid"


def test_strict_vs_union(t):
    c = t["client"]
    union = everything(tl(c, query="compare=T2"))
    e7, hid = f"event:{t['e7'].id}", f"account:{t['hidden'].id}"
    assert union[e7]["cases"] == ["T2"] and union[f"event:{t['e1'].id}"]["cases"] == ["T1", "T2"]
    assert union[hid]["cases"] == ["T2"] and union[f"event:{t['e1'].id}"]["account_count"] == 3
    strict = tl(c, query="compare=T2&mode=strict")
    assert strict["mode"] == "strict" and strict["cases"] == ["T1", "T2"]
    s = everything(strict)
    assert e7 not in s and hid not in s
    assert s[f"event:{t['e1'].id}"]["cases"] == ["T1", "T2"] and s[f"event:{t['e1'].id}"]["account_count"] == 2
    assert "EV-RX" not in json.dumps(strict)


def test_claim_case_and_incident_lenses_agree_on_event_identity(t):
    c = t["client"]
    lenses = [tl(c), tl(c, query="lens=claim&claim=A1"), tl(c, query="lens=incident&incident=INC-1")]
    for key in ("e1", "e4", "e5", "e6"):
        eid = f"event:{t[key].id}"
        rows = [{k: everything(out)[eid][k] for k in DATE_KEYS} for out in lenses]
        assert rows[0] == rows[1] == rows[2], key
    for out in lenses:  # later accounts stay visible in every lens
        assert f"account:{t['corr'].id}" in everything(out)
        assert f"event:{t['e5'].id}" in by_id(out["context"]["undated"])
    claim = lenses[1]
    assert claim["subject"] == {"type": "claim", "local_id": "A1", "title": "Wrongful stop-work"}
    assert [g["id"] for g in claim["groups"]] == ["core", "earlier_context", "later_context", "later_accounts"]
    cl = everything(claim)
    assert cl[f"event:{t['e1'].id}"]["group"] == "core" and cl[f"event:{t['e6'].id}"]["group"] == "earlier_context"
    assert f"event:{t['e2'].id}" not in cl
    inc = everything(lenses[2])
    assert [g["id"] for g in lenses[2]["groups"]][:4] == ["before", "core", "after", "competing"]
    groups = {k: inc[f"event:{t[k].id}"]["group"] for k in ("e1", "e2", "e4", "e6")}
    assert groups == {"e1": "core", "e2": "after", "e4": "after", "e6": "before"}
    assert inc[f"event:{t['e6'].id}"]["role_label"] == "Contributing condition"


def test_cross_and_party_lenses(t):
    c = t["client"]
    cross = tl(c, query="lens=cross&compare=T2")
    every = everything(cross)
    assert every[f"event:{t['e1'].id}"]["group"] == "shared" and every[f"event:{t['e7'].id}"]["group"] == "case:T2"
    assert every[f"event:{t['e2'].id}"]["group"] == "case:T1"
    assert tl(c, query="lens=cross", status=400)["detail"]
    party = tl(c, query=f"lens=party&party={t['lee'].id}")
    assert party["subject"] == {"type": "party", "id": t["lee"].id, "name": "Pat Lee"}
    assert [g["id"] for g in party["groups"]] == ["role:actor", "role:witness", "later_accounts"]
    every = everything(party)
    assert every[f"event:{t['e1'].id}"]["group"] == "role:actor"
    assert every[f"event:{t['e2'].id}"]["group"] == "role:witness"
    assert f"event:{t['e4'].id}" not in every and f"event:{t['e6'].id}" not in every


def test_statement_dimension_places_accounts_by_when_made(t):
    out = tl(t["client"], query="dimension=statement")
    items = by_id(out["items"])
    assert all(i["type"] == "account" for i in items.values())
    corr = items[f"account:{t['corr'].id}"]
    assert corr["start"] == "2024-04-04" and corr["describes"]["date_label"] == "March 12, 2024"
    assert items[f"account:{t['original'].id}"]["start"] == "2024-03-12"
    assert f"account:{t['hidden'].id}" not in items


def test_unknown_records_are_a_generic_404(t):
    c = t["client"]
    for q in ("lens=claim&claim=ZZ9", "lens=incident&incident=INC-404", "lens=incident&incident=INC-9",
              "lens=party&party=999999", "lens=party&party=abc", "compare=NOPE"):
        assert tl(c, query=q, status=404) == GENERIC, q
    assert tl(c, "NOPE", status=404) == GENERIC
    # T2's incident is visible from T2 only.
    assert tl(c, "T2", "lens=incident&incident=INC-9")["subject"]["local_id"] == "INC-9"
    # A party with no visible involvement and no part in the proceeding is unknown here.
    stranger = Party.objects.create(name="Stranger", kind="person")
    assert tl(c, query=f"lens=party&party={stranger.id}", status=404) == GENERIC
    assert tl(c, query="lens=claim", status=400)["detail"]


def test_queries_are_bounded(t, django_assert_max_num_queries):
    user = get_user_model().objects.get(username="timeliner")
    t1 = Proceeding.objects.get(code="T1")
    extra = Event.objects.bulk_create(
        [Event(description=f"Filler {i}", precision="day", date_start=date(2024, 6, 1 + i % 28), created_by=user)
         for i in range(60)]
    )
    EventLink.objects.bulk_create([EventLink(event=e, proceeding=t1) for e in extra])
    with django_assert_max_num_queries(30):
        out = tl(t["client"], query="compare=T2")
    assert len(out["items"]) > 60
