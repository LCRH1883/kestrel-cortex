"""Incident workspace: enriched incident detail and the earlier / later / common finders.

Small synthetic world built here (no seed data):

- I1, I2, I3: three proceedings. EV-S (p. 5) is permitted in I1, I2 and I3; EV-X only in I2,
  so an account citing EV-X is never visible in I1.
- INC-1 (I1) has members in every role, dated to the day, to the month, and unknown.
  Its core event carries a visible account (EV-S, by Lee), a later account (EV-S),
  and a hidden account (EV-X, by a person seen nowhere else in I1).
- Non-members in I1 share a party, a source, or a recorded relation with INC-1;
  one shares only through hidden rows and must never be suggested.
- INC-2 (I1), INC-7 (I2) and INC-9 (I3) contain events citing EV-S; INC-8 (I2) cites only EV-X.
"""

import hashlib
from datetime import date, time

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from caseorg_core.cases.models import ClaimIssue, Party, Proceeding, ProceedingParty
from caseorg_core.chronology.models import ClaimEvent, Event, EventAccount, EventLink, EventRelation, EventRole, RelationSource
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import Acquisition, Blob, DocumentVersion, EvidenceItem, UseGrant

from .models import Incident, IncidentEvent

PASSWORD = "a-long-test-password"
GENERIC = {"detail": "No such record in this proceeding."}
DETAIL = "/api/proceedings/{code}/analysis/incidents/{lid}"
FIND = "/api/proceedings/{code}/analysis/incidents/{lid}/find"


def _source(user, label: str, grants: list[Proceeding]) -> Anchor:
    sha = hashlib.sha256(label.encode()).hexdigest()
    blob = Blob.objects.create(sha256=sha, size=10, media_type="application/pdf", relative_path=f"t/{sha}")
    item = EvidenceItem.objects.create(label=label, title=f"Synthetic {label}", is_synthetic=True, created_by=user)
    version = DocumentVersion.objects.create(evidence_item=item, number=1, blob=blob, original_name=f"{label}.pdf",
                                             kind="pdf", created_by=user)
    acq = Acquisition.objects.create(evidence_item=item, blob=blob, original_filename=f"{label}.pdf",
                                     request_id=f"req-{label}", created_by=user)
    for p in grants:
        UseGrant.objects.create(acquisition=acq, proceeding=p, status=UseGrant.Status.APPROVED)
    return Anchor.objects.create(version=version, kind="pages", page_start=5, page_end=5,
                                 quote=f"Passage of {label}", created_by=user)


def _event(user, desc, procs, start=None, precision="day", **extra) -> Event:
    e = Event.objects.create(description=desc, precision=precision, date_start=start, created_by=user, **extra)
    for p in procs:
        EventLink.objects.create(event=e, proceeding=p)
    return e


def _acc(user, event, anchor=None, **fields) -> EventAccount:
    fields.setdefault("precision", event.precision)
    fields.setdefault("date_start", event.date_start)
    return EventAccount.objects.create(event=event, anchor=anchor, created_by=user, **fields)


def _incident(user, proc, lid, members) -> Incident:
    inc = Incident.objects.create(proceeding=proc, local_id=lid, label=f"Incident {lid}", created_by=user)
    for e, role in members:
        IncidentEvent.objects.create(incident=inc, event=e, role=role)
    return inc


@pytest.fixture
def w(db):
    user = get_user_model().objects.create_user("incidents", password=PASSWORD)
    i1, i2, i3 = (
        Proceeding.objects.create(code=f"I{n}", court_file_number=f"S-{n}", court="Test", title=f"Case {n}",
                                  is_synthetic=True)
        for n in (1, 2, 3)
    )
    shared = _source(user, "EV-S", [i1, i2, i3])
    hidden = _source(user, "EV-X", [i2])
    lee = Party.objects.create(name="Pat Lee", short_name="Lee", kind="person")
    north = Party.objects.create(name="Northgate Construction Ltd", short_name="Northgate", kind="organization")
    secret = Party.objects.create(name="Hidden Witness", kind="person")

    # ---- INC-1 members (I1)
    core1 = _event(user, "Stop-work instruction given on site", [i1, i2], date(2024, 3, 12), time=time(14, 5),
                   timezone="America/Vancouver")
    core2 = _event(user, "Crane hire suspended", [i1], date(2024, 4, 1), precision="month")
    contrib = _event(user, "Approval request still pending", [i1], date(2024, 3, 1))
    ctx_before = _event(user, "Site meeting about membrane", [i1], date(2024, 2, 10))
    ctx_during = _event(user, "Contractor emailed the owner", [i1], date(2024, 3, 20))
    ctx_after = _event(user, "Owner wrote to council", [i1], date(2024, 5, 15))
    aftermath = _event(user, "Contractor invoiced standby time", [i1], date(2024, 6, 1))
    competing = _event(user, "Contractor paused work on its own initiative", [i1], date(2024, 3, 13))
    undated = _event(user, "Neighbour heard work would restart", [i1], None, precision="unknown")
    _acc(user, core1, shared, party=lee, recorded_on=date(2024, 3, 12))
    later_acc = _acc(user, core1, shared, party=lee, relation="later_account", recorded_on=date(2024, 4, 4),
                     wording="Lee's later description of the instruction.")
    _acc(user, core1, hidden, party=secret, relation="later_account", recorded_on=date(2024, 5, 1),
         wording="Hidden-source account.")
    EventRole.objects.create(event=core1, party=north, role="actor")
    EventRole.objects.create(event=core1, party=lee, role="recipient")
    lee_pp = ProceedingParty.objects.create(proceeding=i1, party=lee, role="plaintiff", side="ours")
    lee_pp2 = ProceedingParty.objects.create(proceeding=i2, party=lee, role="plaintiff", side="ours")
    a1 = ClaimIssue.objects.create(proceeding=i1, local_id="A1", title="Wrongful stop-work", advanced_by=lee_pp)
    b1 = ClaimIssue.objects.create(proceeding=i2, local_id="B1", title="Other case's claim", advanced_by=lee_pp2)
    ClaimEvent.objects.create(claim=a1, event=core1, role="core")
    ClaimEvent.objects.create(claim=a1, event=contrib, role="earlier_context")
    ClaimEvent.objects.create(claim=b1, event=core1, role="core")
    EventRelation.objects.create(from_event=contrib, to_event=core1, kind="precedes", created_by=user)
    inc1 = _incident(user, i1, "INC-1", [
        (core1, "core"), (core2, "core"), (contrib, "contributing"), (ctx_before, "context"),
        (ctx_during, "context"), (ctx_after, "context"), (aftermath, "aftermath"), (competing, "competing"),
        (undated, "context"),
    ])

    # ---- non-members in I1
    by_party = _event(user, "Lee called the site office", [i1], date(2024, 1, 5))
    EventRole.objects.create(event=by_party, party=lee, role="actor")
    by_source = _event(user, "Supplier quote issued", [i1], date(2024, 2, 1))
    _acc(user, by_source, shared)
    by_rel = _event(user, "Inspection report delivered", [i1], date(2024, 1, 20))
    EventRelation.objects.create(from_event=by_rel, to_event=core1, kind="contributed_to", created_by=user)
    only_hidden = _event(user, "Hidden-only earlier event", [i1], date(2024, 2, 2))
    _acc(user, only_hidden, hidden, party=lee)  # Lee via a hidden account, hidden source: no reason in I1
    _acc(user, only_hidden, hidden, party=secret)
    later_party = _event(user, "Lee asked for an update", [i1], date(2024, 7, 1))
    EventRole.objects.create(event=later_party, party=lee, role="author")
    later_rel = _event(user, "Standby costs claimed", [i1], date(2024, 8, 1))
    EventRelation.objects.create(from_event=core1, to_event=later_rel, kind="resulted_in", created_by=user)
    later_hidden_rel = _event(user, "Hidden-relation later event", [i1], date(2024, 9, 1))
    hrel = EventRelation.objects.create(from_event=core1, to_event=later_hidden_rel, kind="causes", created_by=user)
    RelationSource.objects.create(relation=hrel, anchor=hidden, created_by=user)
    other_case_only = _event(user, "Other case's earlier event", [i2], date(2024, 1, 1))
    _acc(user, other_case_only, shared)

    # ---- other incidents for "common"
    _incident(user, i1, "INC-2", [(by_source, "core")])
    e7 = _event(user, "Crane dispute in case 2", [i2], date(2024, 3, 14))
    _acc(user, e7, shared)
    inc7 = _incident(user, i2, "INC-7", [(e7, "core")])
    e8 = _event(user, "Case 2 event citing the restricted passage", [i2], date(2024, 3, 15))
    _acc(user, e8, hidden)
    _incident(user, i2, "INC-8", [(e8, "core")])
    e9 = _event(user, "Case 3 event", [i3], date(2024, 3, 16))
    _acc(user, e9, shared)
    _incident(user, i3, "INC-9", [(e9, "core")])

    client = APIClient(HTTP_HOST="localhost")
    assert client.login(username="incidents", password=PASSWORD)
    return {
        "user": user, "client": client, "i1": i1, "i2": i2, "i3": i3, "shared": shared, "hidden": hidden,
        "lee": lee, "north": north, "secret": secret, "inc1": inc1, "inc7": inc7, "later_acc": later_acc,
        **{k: v for k, v in locals().items() if isinstance(v, Event)},
    }


def get(client, url, status=200):
    resp = client.get(url)
    assert resp.status_code == status, resp.content
    return resp.json()


def detail(w):
    return get(w["client"], DETAIL.format(code="I1", lid="INC-1"))


def find(w, kind, extra="", code="I1", lid="INC-1", status=200):
    return get(w["client"], FIND.format(code=code, lid=lid) + f"?kind={kind}{extra}", status)


def section_ids(out, key):
    return [row["event"]["id"] for row in out["sections"][key]]


# ------------------------------------------------------------------ detail


def test_detail_keeps_existing_keys(w):
    out = detail(w)
    for key in ("id", "local_id", "label", "summary", "parent", "member_count", "revision", "members", "children"):
        assert key in out
    assert out["member_count"] == 9 and len(out["members"]) == 9
    assert set(out["members"][0]) == {"id", "role", "role_label", "note", "event"}


def test_sections_and_span_with_day_month_and_unknown_members(w):
    out = detail(w)
    # Before: contributing and context dated before the first core date (Mar 12), chronological.
    assert section_ids(out, "before") == [w["ctx_before"].id, w["contrib"].id]
    # During: core (day, then the month-only event sorted by its period start), context inside the span.
    assert section_ids(out, "during") == [w["core1"].id, w["ctx_during"].id, w["core2"].id]
    # After: context after the end of April (the month-only core's period), and aftermath.
    assert section_ids(out, "after") == [w["ctx_after"].id, w["aftermath"].id]
    assert section_ids(out, "competing") == [w["competing"].id]
    assert section_ids(out, "undated") == [w["undated"].id]
    span = out["span"]
    assert span["date_label"] == "March 12, 2024 – April 2024"
    assert span["start"] == "2024-03-12" and span["end"] == "2024-04-30" and span["uncertain"] is True
    month_row = next(r for r in out["sections"]["during"] if r["event"]["id"] == w["core2"].id)
    assert month_row["event"]["date_label"] == "April 2024" and month_row["event"]["precision"] == "month"
    assert month_row["event"]["uncertain"] is True
    day_row = out["sections"]["during"][0]
    assert day_row["role"] == "core" and day_row["role_label"] == "Core" and day_row["membership_id"]
    ev = day_row["event"]
    assert ev["time"] == "14:05" and ev["timezone"] == "America/Vancouver"
    assert ev["date_label"] == "March 12, 2024, 14:05 (America/Vancouver)"
    assert ev["cases"] == ["I1"] and ev["account_count"] == 2  # the hidden account is not counted
    assert set(ev) >= {"id", "description", "date_label", "precision", "range_meaning", "time", "timezone",
                       "date_text", "cases", "disputed", "account_count"}
    assert out["sections"]["undated"][0]["event"]["date_label"] == "Date unknown"


def test_span_without_dated_core(w):
    inc = _incident(w["user"], w["i1"], "INC-5", [(w["undated"], "core"), (w["ctx_before"], "context")])
    out = get(w["client"], DETAIL.format(code="I1", lid=inc.local_id))
    assert out["span"]["start"] is None and out["span"]["date_label"] == "No dated core event"
    assert section_ids(out, "undated") == [w["undated"].id]
    assert section_ids(out, "during") == [w["ctx_before"].id]


def test_participants_issues_sources_relations_only_visible_rows(w):
    out = detail(w)
    names = {p["party"]["name"]: p for p in out["participants"]}
    assert set(names) == {"Pat Lee", "Northgate Construction Ltd"}  # never the hidden account's person
    assert names["Pat Lee"]["roles"] == ["Recipient", "Gave an account"]
    assert names["Pat Lee"]["events"] == [w["core1"].id]
    assert names["Northgate Construction Ltd"]["roles"] == ["Actor"]
    assert [i["claim"] for i in out["issues"]] == ["A1"]  # never the other case's claim B1
    a1 = out["issues"][0]
    assert a1["title"] == "Wrongful stop-work" and sorted(a1["events"]) == sorted([w["core1"].id, w["contrib"].id])
    assert set(a1["role_label"].split(", ")) == {"Core", "Earlier context"}
    assert [s["label"] for s in out["sources"]] == ["EV-S"]  # restricted EV-X absent
    src = out["sources"][0]
    assert src["anchor_id"] == w["shared"].id and src["accounts"] == 2 and src["events"] == [w["core1"].id]
    assert src["page_start"] == 5 and src["version"] == 1 and src["quote"] == "Passage of EV-S"
    rels = {(r["from_event"]["id"], r["to_event"]["id"]): r for r in out["relations"]}
    # Hidden-source relation to later_hidden_rel is absent; member↔member and member→outside are present.
    assert set(rels) == {(w["contrib"].id, w["core1"].id), (w["by_rel"].id, w["core1"].id),
                         (w["core1"].id, w["later_rel"].id)}
    assert rels[(w["contrib"].id, w["core1"].id)]["between_members"] is True
    assert rels[(w["core1"].id, w["later_rel"].id)]["to_event"]["member"] is False
    assert "EV-X" not in str(out) and "Hidden" not in str(out)


def test_detail_from_other_proceeding_is_404(w):
    get(w["client"], DETAIL.format(code="I2", lid="INC-1"), 404)


# ------------------------------------------------------------------ find


def test_find_earlier(w):
    out = find(w, "earlier")
    assert out["kind"] == "earlier" and out["truncated"] is False
    rows = {r["event"]["id"]: r for r in out["results"]}
    # Nearest first; never members, never the hidden-only event, never another case's event.
    assert [r["event"]["id"] for r in out["results"]] == [w["by_source"].id, w["by_rel"].id, w["by_party"].id]
    assert rows[w["by_source"].id]["why"] == ["Shares source EV-S p. 5"]
    assert rows[w["by_party"].id]["why"] == ["Lee took part"]
    assert rows[w["by_rel"].id]["suggested_role"] == "contributing"
    assert rows[w["by_source"].id]["suggested_role"] == "context"
    text = str(out)
    assert "EV-X" not in text and "Hidden" not in text and "caus" not in text.lower()


def test_find_later(w):
    out = find(w, "later")
    accounts = [r for r in out["results"] if r["type"] == "account"]
    events = [r for r in out["results"] if r["type"] == "event"]
    assert [a["account"]["id"] for a in accounts] == [w["later_acc"].id]  # hidden later account absent
    acc = accounts[0]
    assert acc["account"]["recorded_on"] == "2024-04-04" and acc["account"]["party"]["name"] == "Pat Lee"
    assert acc["account"]["source"]["label"] == "EV-S" and acc["event"]["id"] == w["core1"].id
    assert "Cites EV-S p. 5" in acc["why"]
    assert [e["event"]["id"] for e in events] == [w["later_party"].id, w["later_rel"].id]
    by_id = {e["event"]["id"]: e for e in events}
    assert by_id[w["later_party"].id]["why"] == ["Lee took part"]
    assert by_id[w["later_party"].id]["suggested_role"] == "context"
    assert by_id[w["later_rel"].id]["suggested_role"] == "aftermath"
    text = str(out)
    assert "EV-X" not in text and "Hidden" not in text and "caus" not in text.lower()


def test_find_common_own_proceeding_only_without_compare(w):
    out = find(w, "common")
    assert [r["incident"]["local_id"] for r in out["results"]] == ["INC-2"]
    row = out["results"][0]
    assert row["incident"]["case"] == "I1"
    assert row["shared"][0]["label"] == "EV-S" and row["shared"][0]["pages"] == "p. 5"
    assert row["map_href"] == f"/c/I1/analysis/map?root=incident:{w['inc1'].id}&root=incident:{row['incident']['id']}"


def test_find_common_with_compare_gives_map_href(w):
    out = find(w, "common", "&compare=I2")
    got = [(r["incident"]["case"], r["incident"]["local_id"]) for r in out["results"]]
    # INC-8 cites only EV-X (not visible in I1): never a shared anchor. INC-9 is in an uncompared case.
    assert got == [("I1", "INC-2"), ("I2", "INC-7")]
    row = out["results"][1]
    assert row["incident"]["id"] == w["inc7"].id
    assert row["map_href"] == f"/c/I1/analysis/map?root=incident:{w['inc1'].id}&root=incident:{w['inc7'].id}&compare=I2"
    assert row["why"] == ["Shares source EV-S p. 5"]
    assert out["cases"] == ["I1", "I2"]
    strict = find(w, "common", "&compare=I2&mode=strict")
    assert [r["incident"]["local_id"] for r in strict["results"]] == ["INC-2"]


def test_find_restricted_source_never_supplies_reason(w):
    # Make a member's only shared passage the restricted one: nothing common, nothing earlier via EV-X.
    inc = _incident(w["user"], w["i1"], "INC-6", [(w["only_hidden"], "core")])
    for kind in ("earlier", "later", "common"):
        out = find(w, kind, lid=inc.local_id)
        assert "EV-X" not in str(out) and "Hidden Witness" not in str(out)
    assert find(w, "common", "&compare=I2", lid=inc.local_id)["results"] == []
    assert get(w["client"], DETAIL.format(code="I1", lid=inc.local_id))["sources"] == []


def test_find_errors_are_generic(w):
    assert find(w, "earlier", code="I1", lid="INC-7", status=404) == GENERIC  # another proceeding's incident
    assert find(w, "earlier", code="I1", lid="INC-404", status=404) == GENERIC
    assert find(w, "common", "&compare=NOPE", status=404) == GENERIC
    assert find(w, "earlier", code="ZZ", status=404) == GENERIC
    find(w, "sideways", status=400)


def _count(client, url) -> int:
    with CaptureQueriesContext(connection) as ctx:
        assert client.get(url).status_code == 200
    return len(ctx.captured_queries)


def test_bounded_query_counts(w):
    client = w["client"]
    urls = [DETAIL.format(code="I1", lid="INC-1")] + [
        FIND.format(code="I1", lid="INC-1") + f"?kind={k}&compare=I2" for k in ("earlier", "later", "common")
    ]
    before = [_count(client, u) for u in urls]
    # Twenty more members, each with a role, an account and a shared passage, and more candidates.
    for n in range(20):
        e = _event(w["user"], f"Extra member {n}", [w["i1"]], date(2024, 3, 12 + n % 5))
        EventRole.objects.create(event=e, party=w["lee"], role="witness")
        _acc(w["user"], e, w["shared"], party=w["lee"], recorded_on=date(2024, 12, 1))
        IncidentEvent.objects.create(incident=w["inc1"], event=e, role="core")
        c = _event(w["user"], f"Extra candidate {n}", [w["i1"]], date(2023, 1, 1 + n))
        _acc(w["user"], c, w["shared"])
    after = [_count(client, u) for u in urls]
    assert after == before, (before, after)
    assert max(after) <= 40
