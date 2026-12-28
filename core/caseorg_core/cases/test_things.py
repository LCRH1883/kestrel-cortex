"""Places and things: scope by case, event links, profile, merge with undo and refusal (invented data only)."""

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.cases import things_merge
from caseorg_core.cases.models import EventThing, Party, Proceeding, ProceedingThing, Thing, ThingMerge
from caseorg_core.chronology.models import Event, EventLink, Precision
from caseorg_core.citations.testing import make_source
from caseorg_core.sync import registry


@pytest.fixture
def user(db):
    return get_user_model().objects.create_user("tester", password="a-long-test-password")


@pytest.fixture
def api(user):
    c = APIClient()
    assert c.login(username="tester", password="a-long-test-password")
    return c


@pytest.fixture
def cases(db):
    return (Proceeding.objects.create(label="Harbour dispute", code="harbour"),
            Proceeding.objects.create(label="Other dispute", code="other"))


def event_in(proceeding, user, text="Containers seen at the pier."):
    event = Event.objects.create(description=text, precision=Precision.UNKNOWN, created_by=user)
    EventLink.objects.create(event=event, proceeding=proceeding)
    return event


def add(api, code, **data):
    res = api.post(f"/api/proceedings/{code}/things", {"kind": "place", "name": "Pier 7 warehouse", **data},
                   format="json")
    assert res.status_code == 201, res.content
    return res.json()


def test_every_new_model_is_classified_for_sync():
    for label in ("cases.Thing", "cases.ProceedingThing", "cases.EventThing"):
        assert registry.REGISTRY[label] == registry.MUTABLE
    assert registry.REGISTRY["cases.ThingMerge"] == registry.IMMUTABLE


def test_a_thing_is_never_a_party():
    assert not issubclass(Thing, Party)
    assert not any(f.is_relation and f.related_model is Party for f in Thing._meta.get_fields())


def test_add_list_edit_and_scope_by_case(api, cases):
    harbour, other = cases
    made = add(api, "harbour", short_name="Pier 7", aliases=["the pier", " ", "The Pier", "P7 yard"])
    assert made["aliases"] == ["the pier", "P7 yard"] and made["kind_label"] == "Place"
    add(api, "other", kind="object", name="Container 448120")
    listed = api.get("/api/proceedings/harbour/things").json()
    assert [t["name"] for t in listed["things"]] == ["Pier 7 warehouse"]
    assert {k["value"] for k in listed["kinds"]} == {"place", "object", "document_not_held", "other"}
    # A thing of another case is not reachable from this one.
    foreign = Thing.objects.get(name="Container 448120")
    assert api.get(f"/api/proceedings/harbour/things/{foreign.id}").status_code == 404
    assert api.patch(f"/api/proceedings/harbour/things/{foreign.id}", {"name": "x"}, format="json").status_code == 404
    res = api.patch(f"/api/proceedings/harbour/things/{made['id']}", {"notes": "Bonded yard"}, format="json")
    assert res.status_code == 200 and res.json()["notes"] == "Bonded yard"
    assert api.post("/api/proceedings/harbour/things", {"name": "  "}, format="json").status_code == 400


def test_link_events_and_profile(api, user, cases):
    harbour, other = cases
    pier = add(api, "harbour")
    event = event_in(harbour, user)
    elsewhere = event_in(other, user, "Not this case's event.")
    res = api.post(f"/api/proceedings/harbour/events/{event.id}/things",
                   {"thing_id": pier["id"], "involvement": "where_it_happened"}, format="json")
    assert res.status_code == 201, res.content
    link = res.json()["links"][0]
    assert link["involvement_label"] == "Where it happened" and link["thing"]["name"] == "Pier 7 warehouse"
    # An event the case can't see can't be linked.
    res = api.post(f"/api/proceedings/harbour/events/{elsewhere.id}/things", {"thing_id": pier["id"]}, format="json")
    assert res.status_code == 404
    assert api.get("/api/proceedings/harbour/things").json()["things"][0]["event_count"] == 1
    profile = api.get(f"/api/proceedings/harbour/things/{pier['id']}").json()
    assert [e["id"] for e in profile["events"]] == [event.id]
    assert profile["events"][0]["involvement"][0]["involvement"] == "where_it_happened"
    assert profile["testimony"] == []
    # Unlinking from another case's URL is refused; from this case it works.
    assert api.delete(f"/api/proceedings/other/event-things/{link['id']}").status_code == 404
    assert api.delete(f"/api/proceedings/harbour/event-things/{link['id']}").status_code == 204
    assert not EventThing.objects.exists()


def test_documents_tab_only_shows_files_this_case_can_see(api, user, cases):
    harbour, other = cases
    pier = add(api, "harbour", aliases=["P7 yard"])
    make_source(user, harbour, "EV-0012", [("The containers are still at the P7 yard on Monday.", "embedded")])
    make_source(user, other, "EV-0099", [("Pier 7 warehouse gate log.", "embedded")])
    docs = api.get(f"/api/proceedings/harbour/things/{pier['id']}").json()["documents"]
    assert [d["label"] for d in docs] == ["EV-0012"]
    assert docs[0]["names"] == ["P7 yard"] and docs[0]["mentions"] == 1


def test_remove_from_case_keeps_a_record_used_elsewhere(api, user, cases):
    harbour, other = cases
    pier = add(api, "harbour")
    ProceedingThing.objects.create(proceeding=other, thing_id=pier["id"])
    assert api.get("/api/proceedings/harbour/things").json()["things"][0]["other_cases"] == 1
    assert api.delete(f"/api/proceedings/harbour/things/{pier['id']}").status_code == 204
    assert Thing.objects.filter(id=pier["id"]).exists()
    assert api.delete(f"/api/proceedings/other/things/{pier['id']}").status_code == 204
    assert not Thing.objects.filter(id=pier["id"]).exists()


def test_a_merge_recorded_by_an_older_version_still_undoes(cases, user):
    """Its record has only the ids of the rows it moved."""
    kept, extra = (Thing.objects.create(kind="place", name=name) for name in ("Pier 7", "Pier seven"))
    link = EventThing.objects.create(event=event_in(cases[0], user), thing=kept)
    record = ThingMerge.objects.create(kept=kept, merged=extra, moved=[["cases.EventThing", link.pk, "thing"]])
    assert things_merge.undo(record=record)["left"] == []
    link.refresh_from_db()
    assert link.thing == extra


def test_merge_moves_links_adds_names_and_undoes(api, user, cases):
    harbour, _ = cases
    kept = add(api, "harbour", aliases=["the pier"])
    dup = add(api, "harbour", name="Pier Seven", aliases=["the pier", "P7 yard"])
    event = event_in(harbour, user)
    EventThing.objects.create(event=event, thing_id=dup["id"], involvement="about")
    preview = api.post(f"/api/proceedings/harbour/things/{dup['id']}/merge", {"into": kept["id"], "dry_run": True},
                       format="json")
    assert preview.status_code == 200 and not ThingMerge.objects.exists()
    res = api.post(f"/api/proceedings/harbour/things/{dup['id']}/merge", {"into": kept["id"]}, format="json")
    assert res.status_code == 201, res.content
    assert res.json()["aliases_added"] == ["Pier Seven", "P7 yard"]
    assert {r["model"]: r["count"] for r in res.json()["left"]} == {"cases.ProceedingThing": 1}
    listed = api.get("/api/proceedings/harbour/things").json()["things"]
    assert [t["id"] for t in listed] == [kept["id"]] and listed[0]["event_count"] == 1
    assert Thing.objects.get(id=kept["id"]).aliases == ["the pier", "Pier Seven", "P7 yard"]
    again = api.post(f"/api/proceedings/harbour/things/{dup['id']}/merge", {"into": kept["id"]}, format="json")
    assert again.status_code == 404  # the merged record is no longer in the case's list
    undo = api.post(f"/api/proceedings/harbour/thing-merges/{res.json()['id']}/undo")
    assert undo.status_code == 200, undo.content
    assert EventThing.objects.get(event=event).thing_id == dup["id"]
    assert Thing.objects.get(id=kept["id"]).aliases == ["the pier"]
    assert len(api.get("/api/proceedings/harbour/things").json()["things"]) == 2
    assert api.post(f"/api/proceedings/harbour/thing-merges/{res.json()['id']}/undo").status_code == 400


def test_merge_is_refused_when_a_never_edited_record_cites_either(api, user, cases, monkeypatch):
    harbour, _ = cases
    kept = add(api, "harbour")
    dup = add(api, "harbour", name="Pier Seven")
    EventThing.objects.create(event=event_in(harbour, user), thing_id=dup["id"])
    # Stand-in for a filed or frozen record: mark the event-link table as never edited.
    monkeypatch.setitem(registry.REGISTRY, "cases.EventThing", registry.IMMUTABLE)
    assert things_merge.cited_by_fixed_record(Thing.objects.get(id=dup["id"]))
    res = api.post(f"/api/proceedings/harbour/things/{dup['id']}/merge", {"into": kept["id"]}, format="json")
    assert res.status_code == 400 and "never edited" in res.json()["detail"]
    assert not ThingMerge.objects.exists()
