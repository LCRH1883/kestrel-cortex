import json
from datetime import date

import pytest
from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext

from caseorg_legal.arguments.legal_fixtures import world  # noqa: F401 - pytest fixture
from caseorg_core.cases.models import Party, PartyGroup, PartyGroupMember, Proceeding, ProceedingParty
from caseorg_core.documents.models import UseGrant

from . import services
from .models import (
    ClaimEvent, Event, EventAccount, EventLink, EventRelation, EventRole, EventTag, Precision,
    format_date, format_range, normalize_date,
)
from .seed import ev0043_anchor


def chron(client, code, query=""):
    resp = client.get(f"/api/proceedings/{code}/chronology{query}")
    assert resp.status_code == 200, resp.content
    return resp.json()


def by_desc(events, needle):
    return next(e for e in events if needle in e["description"])


# ------------------------------------------------------------------ dates and invariants


def test_precision_never_shows_a_made_up_day():
    assert normalize_date(date(2024, 10, 17), Precision.MONTH) == date(2024, 10, 1)
    assert format_date(date(2024, 10, 1), Precision.MONTH) == "October 2024"
    assert format_date(date(2024, 1, 1), Precision.YEAR) == "2024"
    assert format_date(None, Precision.UNKNOWN) == "Date unknown"
    assert format_date(date(2024, 5, 8), Precision.DAY) == "May 8, 2024"
    assert format_range(date(2024, 5, 3), date(2024, 5, 8), Precision.DAY) == "May 3, 2024 – May 8, 2024"


def test_db_rejects_inconsistent_dates(world):
    user = world["user"]
    with pytest.raises(IntegrityError), transaction.atomic():
        Event.objects.create(description="x", precision=Precision.UNKNOWN, date_start=date(2024, 1, 1), created_by=user)
    with pytest.raises(IntegrityError), transaction.atomic():
        Event.objects.create(description="x", precision=Precision.DAY, created_by=user)
    with pytest.raises(IntegrityError), transaction.atomic():
        Event.objects.create(description="x", precision=Precision.DAY, date_start=date(2024, 5, 8),
                             date_end=date(2024, 5, 1), created_by=user)


def test_api_validates_dates(world):
    c = world["client"]
    bad = c.post("/api/proceedings/C1/events", {"description": "x", "precision": "unknown", "date_start": "2024-01-01"},
                 format="json")
    assert bad.status_code == 400
    bad = c.post("/api/proceedings/C1/events", {"description": "x", "precision": "day"}, format="json")
    assert bad.status_code == 400
    ok = c.post("/api/proceedings/C1/events",
                {"description": "Inspection in October", "precision": "month", "date_start": "2024-10-17",
                 "claim": "A5", "claim_role": "core"}, format="json")
    assert ok.status_code == 201, ok.content
    body = ok.json()
    assert (body["date_label"], body["date_start"]) == ("October 2024", "2024-10-01")
    assert body["claims"] == [{"case": "C1", "claim": "A5", "title": body["claims"][0]["title"], "role": "core",
                               "role_label": "Core"}]


def test_date_detail_time_zone_wording_and_range_meaning(world):
    c = world["client"]
    post = lambda body: c.post("/api/proceedings/C1/events", {"description": "x", **body}, format="json")  # noqa: E731
    # A time needs a day; a zone needs a time; the zone must exist.
    assert post({"precision": "month", "date_start": "2024-03-01", "time": "14:05"}).status_code == 400
    assert post({"precision": "day", "date_start": "2024-03-12", "timezone": "America/Vancouver"}).status_code == 400
    assert post({"precision": "day", "date_start": "2024-03-12", "time": "14:05",
                 "timezone": "Mars/Olympus"}).status_code == 400
    ok = post({"precision": "day", "date_start": "2024-03-12", "time": "14:05", "timezone": "America/Vancouver",
               "date_text": "the afternoon of 12 March"})
    assert ok.status_code == 201, ok.content
    body = ok.json()
    assert body["date_label"] == "March 12, 2024, 14:05 (America/Vancouver)"
    assert (body["time"], body["timezone"], body["date_text"]) == ("14:05", "America/Vancouver",
                                                                  "the afternoon of 12 March")
    # An uncertainty bound reads differently from an occurrence interval.
    between = post({"precision": "day", "date_start": "2024-03-01", "date_end": "2024-03-09",
                    "range_meaning": "between"}).json()
    assert between["date_label"] == "Between March 1, 2024 and March 9, 2024"
    lasted = post({"precision": "day", "date_start": "2024-03-01", "date_end": "2024-03-09"}).json()
    assert lasted["date_label"] == "March 1, 2024 – March 9, 2024"
    # Without an end date "between" means nothing, so it is not kept.
    single = post({"precision": "day", "date_start": "2024-03-01", "range_meaning": "between"}).json()
    assert single["range_meaning"] == "lasted"
    # Changing precision away from day drops nothing silently: the time must be cleared first.
    event_id = body["id"]
    bad = c.patch(f"/api/proceedings/C1/events/{event_id}", {"precision": "month"}, format="json")
    assert bad.status_code == 400
    with pytest.raises(IntegrityError), transaction.atomic():
        Event.objects.filter(id=event_id).update(precision=Precision.MONTH, date_start=date(2024, 3, 1))


# ------------------------------------------------------------------ claim timeline


def test_claim_timeline_shows_core_later_unknown_and_competing_distinctly(world):
    """Core date, later account, unknown date and competing version."""
    data = chron(world["client"], "C1", "?claim=A12")
    events = data["events"]
    roles = [e["claim_role"] for e in events]
    assert roles == ["core", "earlier_context", "later_context"]

    core = events[0]
    assert (core["date_label"], core["dated"]) == ("May 8, 2024", True)
    relations = {a["relation"]: a for a in core["accounts"]}
    assert set(relations) == {"original", "later_account", "competing"}
    # Later account: same event date, recorded later (the pleading).
    assert relations["later_account"]["recorded_on"] == "2025-03-14"
    assert relations["later_account"]["differs_from_event"] is False
    # Competing version: a different date at month precision, flagged.
    assert relations["competing"]["date_label"] == "June 2024"
    assert relations["competing"]["differs_from_event"] is True
    assert core["disputed"] is True and core["competing_count"] == 1
    # The contemporaneous record cites EV-0043 p.2.
    assert relations["original"]["source"]["label"] == "EV-0043"

    unknown = events[-1]
    assert unknown["dated"] is False and unknown["date_label"] == "Date unknown" and unknown["date_start"] is None


def test_case_timeline_sorts_dated_events_and_groups_unknown_last(world):
    events = chron(world["client"], "C1")["events"]
    dated = [e for e in events if e["dated"]]
    assert [e["date_start"] for e in dated] == sorted(e["date_start"] for e in dated)
    assert not events[-1]["dated"]
    assert all(e["cases"] == ["C1"] for e in events)


def test_case_and_claim_chronology_order_same_day_by_recorded_time(world):
    client = world["client"]
    created = {}
    for description, time, role in [
        ("Meeting without a recorded time", None, "core"),
        ("Follow-up", "14:20", "core"),
        ("Meeting after the roll call", "09:02:30", "core"),
        ("Roll call", "09:02", "core"),
        ("Second record of that roll call", "09:02", "core"),
        ("Earlier site check", "08:00", "earlier_context"),
    ]:
        body = {
            "description": description, "date_start": "2026-03-03", "claim": "A12", "claim_role": role,
            **({"time": time, "timezone": "America/Vancouver"} if time else {}),
        }
        resp = client.post("/api/proceedings/C1/events", body, format="json")
        assert resp.status_code == 201, resp.content
        created[description] = resp.json()["id"]
    expected = [created[description] for description in (
        "Roll call", "Second record of that roll call", "Meeting after the roll call", "Follow-up",
        "Meeting without a recorded time",
    )]
    earlier = created["Earlier site check"]
    case_rows = chron(client, "C1")["events"]
    assert [row["id"] for row in case_rows if row["id"] in created.values()] == [earlier, *expected]
    claim_rows = chron(client, "C1", "?claim=A12")["events"]
    assert [row["id"] for row in claim_rows if row["id"] in created.values()] == [*expected, earlier]


def test_cross_case_view_deduplicates_shared_event_and_tags_accounts(world):
    data = chron(world["client"], "C1", "?compare=C2,C3")
    assert data["cases"] == ["C1", "C2", "C3"]
    shared = [e for e in data["events"] if "still pending" in e["description"]]
    assert len(shared) == 1, "one row for the event both proceedings link"
    e = shared[0]
    assert e["cases"] == ["C1", "C2"]
    tags = sorted((a["relation"], tuple(a["visible_in"])) for a in e["accounts"])
    assert tags == [("corroborating", ("C1",)), ("original", ("C1",)), ("original", ("C2",))]
    # Claim links from both proceedings, each badged with its case.
    assert {(c["case"], c["claim"]) for c in e["claims"]} >= {("C1", "A2"), ("C1", "A12"), ("C2", "A8")}
    # C3's own events are present with their own badge.
    assert any(ev["cases"] == ["C3"] for ev in data["events"])


def test_strict_compare_shows_only_the_viewing_case_with_also_in_badges(world):
    client = world["client"]
    # Viewing from C2, comparing C1: C2's own view, with badges where C1 shares it.
    data = chron(client, "C2", "?compare=C1&mode=strict")
    assert data["mode"] == "strict" and data["cases"] == ["C2", "C1"]
    own = chron(client, "C2")
    assert sorted(e["id"] for e in data["events"]) == sorted(e["id"] for e in own["events"])
    shared = by_desc(data["events"], "still pending")
    assert shared["cases"] == ["C2", "C1"], "badged as also in C1"
    assert [a["relation"] for a in shared["accounts"]] == ["original"]
    assert {c["case"] for c in shared["claims"]} == {"C2"}
    raw = json.dumps(data)
    assert "undecided" not in raw and "EV-0043" not in raw, "nothing only C1 may see"
    assert not any("stop work" in e["description"] for e in data["events"])
    # The default ("all") view of the same comparison does include C1's material.
    union = chron(client, "C2", "?compare=C1")
    assert union["mode"] == "all" and len(union["events"]) > len(data["events"])
    assert client.get("/api/proceedings/C2/chronology?mode=bogus").status_code == 400


def test_person_timeline_filters_by_party(world):
    data = chron(world["client"], "C1")
    morgan = next(p for p in data["parties"] if p["name"] == "Casey Morgan")
    only = chron(world["client"], "C1", f"?party={morgan['id']}")["events"]
    assert [e["dated"] for e in only] == [False]


def test_person_timeline_filters_by_group_and_multiple_people(world):
    client = world["client"]
    case = Proceeding.objects.get(code="C1")
    data = chron(client, case.code)
    morgan = next(p for p in data["parties"] if p["name"] == "Casey Morgan")
    other_person = next(p for p in data["parties"] if p["id"] != morgan["id"])
    member = ProceedingParty.objects.filter(proceeding=case, party_id=morgan["id"]).first()
    if member is None:
        member = ProceedingParty.objects.create(proceeding=case, party_id=morgan["id"], role="defendant")
    group = PartyGroup.objects.create(proceeding=case, name="Named parties")
    PartyGroupMember.objects.create(group=group, party=member)
    morgan_events = chron(client, case.code, f"?party={morgan['id']}")["events"]
    other_events = chron(client, case.code, f"?party={other_person['id']}")["events"]
    assert chron(client, case.code, f"?party_group={group.id}")["events"] == morgan_events
    matching = chron(client, case.code, f"?party_group={group.id}&party={other_person['id']}")["events"]
    assert {e["id"] for e in matching} == {e["id"] for e in morgan_events + other_events}
    assert chron(client, "C2", f"?party_group={group.id}")["events"] == []


# ------------------------------------------------------------------ scope negatives


def test_account_citing_c1_only_evidence_is_invisible_from_c2(world):
    client = world["client"]
    c2 = chron(client, "C2")
    shared = by_desc(c2["events"], "still pending")
    assert [a["relation"] for a in shared["accounts"]] == ["original"]
    assert shared["account_count"] == 1
    raw = json.dumps(c2)
    assert "undecided" not in raw and "EV-0043" not in raw, "no wording, label or count from the C1-only source"
    # The C1-only core event is not in C2 at all, nor reachable by id.
    assert not any("stop work" in e["description"] for e in c2["events"])
    stop = Event.objects.get(description__contains="stop work")
    assert client.get(f"/api/proceedings/C2/events/{stop.id}").status_code == 404
    # Claim worksheet in C2 only shows what C2 may see.
    brief = client.get("/api/proceedings/C2/claims/A8/brief").json()
    assert [len(e["accounts"]) for e in brief["events"]] == [1]


def test_search_hits_respect_account_scope(world):
    client = world["client"]
    c1 = client.get("/api/proceedings/C1/search?q=undecided").json()
    c2 = client.get("/api/proceedings/C2/search?q=undecided").json()
    assert any(r["kind"] == "event" for r in c1["results"])
    assert not any(r["kind"] == "event" for r in c2["results"])
    assert c2.get("counts", {}).get("event", 0) == 0
    # The provider itself, called directly.
    hits = services.search_provider(user=world["user"], proceeding=world["C2"], query="undecided",
                                    normalized="undecided", limit=20)
    assert hits == []
    hits = services.search_provider(user=world["user"], proceeding=world["C2"], query="pending",
                                    normalized="pending", limit=20)
    assert [h["url"] for h in hits] == [f"/c/C2/chronology?event={hits[0]['id']}"]


def test_search_checks_accounts_without_loading_every_event_detail(world):
    with CaptureQueriesContext(connection) as captured:
        hits = services.search_provider(user=world["user"], proceeding=world["C1"], query="undecided",
                                        normalized="undecided", limit=20)
    assert hits
    for model in (EventTag, ClaimEvent, EventRole, EventRelation):
        assert not any(f'FROM "{model._meta.db_table}"' in q["sql"] for q in captured)


def test_sharing_an_event_does_not_share_its_restricted_accounts(world):
    client = world["client"]
    stop = Event.objects.get(description__contains="stop work")
    resp = client.post(f"/api/proceedings/C1/events/{stop.id}/share", {"to": "C2"}, format="json")
    assert resp.status_code == 201
    seen = client.get(f"/api/proceedings/C2/events/{stop.id}").json()
    # Original cites EV-0043 (C1 only); the later account is tied to C1's pleading.
    assert [a["relation"] for a in seen["accounts"]] == ["competing"]
    # The precedes-relationship was proposed in C1 only.
    assert seen["relations"] == []


def test_revoking_the_grant_hides_the_account_immediately(world):
    anchor = ev0043_anchor()
    UseGrant.objects.filter(acquisition__evidence_item=anchor.version.evidence_item,
                            proceeding=world["C1"]).update(status=UseGrant.Status.REVOKED)
    shared = by_desc(chron(world["client"], "C1")["events"], "still pending")
    assert [a["relation"] for a in shared["accounts"]] == ["original"]


def test_cannot_cite_or_relate_what_the_proceeding_cannot_see(world):
    client = world["client"]
    shared = Event.objects.get(description__contains="still pending")
    anchor = ev0043_anchor()
    resp = client.post(f"/api/proceedings/C2/events/{shared.id}/accounts",
                       {"relation": "corroborating", "anchor_id": anchor.id}, format="json")
    assert resp.status_code == 404
    stop = Event.objects.get(description__contains="stop work")
    resp = client.post(f"/api/proceedings/C2/events/{shared.id}/relations",
                       {"to_event": stop.id, "kind": "precedes"}, format="json")
    assert resp.status_code == 404
    # A C1 evidence use cannot be cited from C2.
    from caseorg_legal.arguments.models import EvidenceUse

    use = EvidenceUse.objects.filter(proceeding=world["C1"]).first()
    resp = client.post(f"/api/proceedings/C2/events/{shared.id}/accounts",
                       {"relation": "original", "use_id": use.id}, format="json")
    assert resp.status_code == 404
    assert client.post(f"/api/proceedings/C2/events/{shared.id}/claims", {"claim": "A45"}, format="json").status_code == 404


@pytest.mark.parametrize(("recorded_time", "expected_time"), [("14:05:00", "14:05"), ("14:05:47", "14:05:47")])
def test_new_event_from_a_passage_saves_its_source_in_one_step(world, recorded_time, expected_time):
    client = world["client"]
    anchor = ev0043_anchor()
    body = {"description": "Site meeting about the stop-work notice", "precision": "day", "date_start": "2024-05-03",
            "time": recorded_time, "timezone": "America/Vancouver",
            "source": {"anchor_id": anchor.id, "source_text": "WhatsApp chat, message 12", "wording": "See you at 2."}}
    resp = client.post("/api/proceedings/C1/events", body, format="json")
    assert resp.status_code == 201, resp.content
    event = resp.json()
    (acc,) = event["accounts"]
    assert acc["relation"] == "original" and acc["source_text"] == "WhatsApp chat, message 12"
    assert acc["source"]["anchor_id"] == anchor.id
    assert event["time"] == acc["time"] == expected_time
    assert event["date_label"] == acc["date_label"] == f"May 3, 2024, {expected_time} (America/Vancouver)"
    assert acc["source"]["where"].startswith("PDF p.")
    # A passage the case can't see: no event is left behind without its source.
    before = Event.objects.count()
    resp = client.post("/api/proceedings/C2/events", {**body, "description": "Should not be saved"}, format="json")
    assert resp.status_code == 404 and Event.objects.count() == before


def test_add_account_with_use_and_delete(world):
    client = world["client"]
    from caseorg_legal.arguments.models import EvidenceUse

    use = EvidenceUse.objects.filter(proceeding=world["C1"], claim__local_id="A2").first()
    shared = Event.objects.get(description__contains="still pending")
    resp = client.post(f"/api/proceedings/C1/events/{shared.id}/accounts",
                       {"relation": "later_account", "use_id": use.id, "recorded_on": "2025-01-10",
                        "wording": "Lee's affidavit repeats the May 3 email."}, format="json")
    assert resp.status_code == 201, resp.content
    acc = next(a for a in resp.json()["accounts"] if a["relation"] == "later_account")
    assert acc["source"]["use"]["claim"] == "A2" and acc["date_label"] == "May 3, 2024"
    # Removing the evidence link is refused while the account cites it.
    assert client.delete(f"/api/proceedings/C1/evidence-uses/{use.id}").status_code == 409
    # C2 does not see an account anchored to C1's per-case evidence copy.
    c2 = by_desc(chron(client, "C2")["events"], "still pending")
    assert not any(a["relation"] == "later_account" for a in c2["accounts"])
    assert client.delete(f"/api/proceedings/C2/event-accounts/{acc['id']}").status_code == 404
    assert client.delete(f"/api/proceedings/C1/event-accounts/{acc['id']}").status_code == 204
    assert not EventAccount.objects.filter(id=acc["id"]).exists()


def test_unlink_deletes_event_only_when_no_proceeding_links_it(world):
    client = world["client"]
    shared = Event.objects.get(description__contains="still pending")
    assert client.delete(f"/api/proceedings/C2/events/{shared.id}").status_code == 204
    assert Event.objects.filter(id=shared.id).exists()
    assert not EventLink.objects.filter(event=shared, proceeding=world["C2"]).exists()
    assert not any("still pending" in e["description"] for e in chron(client, "C2")["events"])
    created = client.post("/api/proceedings/C2/events", {"description": "Temp", "precision": "year",
                                                         "date_start": "2023-05-05"}, format="json").json()
    assert created["date_label"] == "2023"
    assert client.delete(f"/api/proceedings/C2/events/{created['id']}").status_code == 204
    assert not Event.objects.filter(id=created["id"]).exists()


# ------------------------------------------------------------------ capture from the reader (CF2)


def capture_prefill(client, text, code="C1"):
    resp = client.post(f"/api/proceedings/{code}/capture/prefill", {"text": text}, format="json")
    assert resp.status_code == 200, resp.content
    return resp.json()


def test_prefill_reads_the_date_wording_and_keeps_every_reading(world):
    c = world["client"]
    found = capture_prefill(c, "Both boxes are still at Pier 7 as of Tuesday 4 March 2025, and nobody can say when.")
    (d,) = found["dates"]
    assert (d["written"], d["date"], d["precision"]) == ("4 March 2025", "2025-03-04", "day")
    assert d["ambiguous"] is False
    # 03/04/2025 could be either day: both readings are kept and it is marked for checking.
    (d,) = capture_prefill(c, "Delivered on 03/04/2025.")["dates"]
    assert d["readings"] == ["2025-03-04", "2025-04-03"] and d["ambiguous"] is True
    # A month only stays a month; wording without a year gives no starting date.
    (d,) = capture_prefill(c, "In October 2024 the crane arrived.")["dates"]
    assert (d["date"], d["precision"]) == ("2024-10-01", "month")
    (d,) = capture_prefill(c, "See you on 4 March.")["dates"]
    assert (d["date"], d["precision"], d["readings"]) == ("", "unknown", ["--03-04"])
    assert capture_prefill(c, "No dates here.") == {"dates": [], "names": [], "things": []}


def test_prefill_offers_known_names_of_this_case_only(world):
    c = world["client"]
    people = c.get("/api/proceedings/C1/capture/people").json()
    assert people and {"id", "name", "kind", "roles", "side", "side_label"} <= set(people[0])
    person = next(p for p in people if p["kind"] == "person" and len(p["name"]) > 5)
    found = capture_prefill(c, f"Met with {person['name']} at the site.")
    assert any(person["id"] in [x["party_id"] for x in n["candidates"]] for n in found["names"])
    stranger = Party.objects.create(name="Quentin Zebedee-Example", kind="person")
    assert capture_prefill(c, "Quentin Zebedee-Example called.")["names"] == []
    assert stranger.id not in {p["id"] for p in people}


def test_recent_events_newest_first_searchable_and_scoped(world):
    c = world["client"]
    for n in range(7):
        resp = c.post("/api/proceedings/C1/events", {"description": f"Capture test {n}", "precision": "unknown"},
                      format="json")
        assert resp.status_code == 201
    recent = c.get("/api/proceedings/C1/events/recent").json()
    assert [e["description"] for e in recent] == [f"Capture test {n}" for n in (6, 5, 4, 3, 2)]
    assert [e["description"] for e in c.get("/api/proceedings/C1/events/recent?q=test 1").json()] == ["Capture test 1"]
    assert all("Capture test" not in e["description"] for e in c.get("/api/proceedings/C2/events/recent").json())


def test_add_another_passage_to_an_existing_event(world):
    c = world["client"]
    anchor = ev0043_anchor()
    event = c.post("/api/proceedings/C1/events", {
        "description": "Boxes still at the pier", "precision": "day", "date_start": "2025-03-04",
        "source": {"anchor_id": anchor.id, "source_text": "EV-0043 p. 2", "wording": "first quote"},
    }, format="json").json()
    resp = c.post(f"/api/proceedings/C1/events/{event['id']}/accounts",
                  {"anchor_id": anchor.id, "source_text": "EV-0043 p. 2", "wording": "second quote"}, format="json")
    assert resp.status_code == 201, resp.content
    accounts = resp.json()["accounts"]
    assert [a["wording"] for a in accounts] == ["first quote", "second quote"]
    assert all(a["source"]["anchor_id"] == anchor.id for a in accounts)
    # The same passage cannot be added from a case that cannot see it.
    assert c.post(f"/api/proceedings/C2/events/{event['id']}/accounts",
                  {"anchor_id": anchor.id}, format="json").status_code == 404


def test_new_event_with_several_passages_and_linked_people_in_one_step(world):
    c = world["client"]
    anchor = ev0043_anchor()
    person = c.get("/api/proceedings/C1/capture/people").json()[0]
    body = {
        "description": "Chen tells Patel the boxes are still at the pier", "precision": "unknown",
        "source": {"anchor_id": anchor.id, "wording": "quote one"},
        "more_sources": [{"anchor_id": anchor.id, "wording": "quote two"}],
        "people": [{"party_id": person["id"]}, {"party_id": person["id"], "role": "mentioned"}],
    }
    resp = c.post("/api/proceedings/C1/events", body, format="json")
    assert resp.status_code == 201, resp.content
    event = resp.json()
    assert [a["wording"] for a in event["accounts"]] == ["quote one", "quote two"]
    assert [(r["party"]["id"], r["role"]) for r in event["roles"]] == [(person["id"], "mentioned")]
    # Someone outside the case is refused and nothing is saved.
    stranger = Party.objects.create(name="Not In This Case", kind="person")
    before = Event.objects.count()
    resp = c.post("/api/proceedings/C1/events", {**body, "people": [{"party_id": stranger.id}]}, format="json")
    assert resp.status_code == 400 and Event.objects.count() == before
