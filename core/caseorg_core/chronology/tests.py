import json
from datetime import date

import pytest
from django.db import IntegrityError, transaction

from caseorg_legal.arguments.legal_fixtures import world  # noqa: F401 - pytest fixture
from caseorg_core.cases.models import PartyGroup, PartyGroupMember, Proceeding, ProceedingParty
from caseorg_core.documents.models import UseGrant

from . import services
from .models import Event, EventAccount, EventLink, Precision, format_date, format_range, normalize_date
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


def test_cross_case_view_deduplicates_shared_event_and_tags_accounts(world):
    data = chron(world["client"], "C1", "?compare=C2,C3")
    assert data["cases"] == ["C1", "C2", "C3"]
    shared = [e for e in data["events"] if "still pending" in e["description"]]
    assert len(shared) == 1, "one row for the event both proceedings link"
    e = shared[0]
    assert e["cases"] == ["C1", "C2"]
    tags = {a["relation"]: a["visible_in"] for a in e["accounts"]}
    assert tags == {"original": ["C1", "C2"], "corroborating": ["C1"]}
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


def test_new_event_from_a_passage_saves_its_source_in_one_step(world):
    client = world["client"]
    anchor = ev0043_anchor()
    body = {"description": "Site meeting about the stop-work notice", "precision": "day", "date_start": "2024-05-03",
            "time": "14:05", "timezone": "America/Vancouver",
            "source": {"anchor_id": anchor.id, "source_text": "WhatsApp chat, message 12", "wording": "See you at 2."}}
    resp = client.post("/api/proceedings/C1/events", body, format="json")
    assert resp.status_code == 201, resp.content
    (acc,) = resp.json()["accounts"]
    assert acc["relation"] == "original" and acc["source_text"] == "WhatsApp chat, message 12"
    assert acc["source"]["anchor_id"] == anchor.id and acc["date_label"] == resp.json()["date_label"]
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
    # C2 sees the account (EV-0042 is permitted there) but not C1's interpretation.
    c2 = by_desc(chron(client, "C2")["events"], "still pending")
    later = next(a for a in c2["accounts"] if a["relation"] == "later_account")
    assert "use" not in later["source"]
    assert client.delete(f"/api/proceedings/C2/event-accounts/{acc['id']}").status_code == 204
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
