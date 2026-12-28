"""Places and things in the reader's capture form: found in a selection, linked as "mentioned", made from words."""

import pytest

from caseorg_core.cases.models import EventThing, Party, Proceeding, ProceedingThing, Thing
from caseorg_core.cases.test_things import api, user  # noqa: F401 - pytest fixtures


@pytest.fixture
def world(api):
    for code in ("C1", "C2"):
        Proceeding.objects.create(label=f"Case {code}", code=code)
    return {"client": api}


def thing_in(code, name, kind="place", aliases=()):
    thing = Thing.objects.create(name=name, kind=kind, aliases=list(aliases))
    ProceedingThing.objects.create(proceeding=Proceeding.objects.get(code=code), thing=thing)
    return thing


def test_prefill_offers_this_cases_places_and_things_by_any_name(world):
    c = world["client"]
    pier = thing_in("C1", "Pier 7 warehouse", aliases=["the pier"])
    thing_in("C2", "Crane 4", kind="object")  # another case's thing is never offered
    found = c.post("/api/proceedings/C1/capture/prefill",
                   {"text": "Both boxes are still at the Pier, near Crane 4."}, format="json").json()
    assert found["things"] == [{"written": "the Pier", "start": 24, "end": 32,
                                "candidates": [{"thing_id": pier.id, "name": "Pier 7 warehouse", "kind": "place"}]}]


def test_new_event_links_things_as_mentioned_and_refuses_another_cases(world):
    c = world["client"]
    pier = thing_in("C1", "Pier 7 warehouse")
    body = {"description": "Boxes at the pier", "precision": "unknown",
            "things": [{"thing_id": pier.id}, {"thing_id": pier.id}]}
    resp = c.post("/api/proceedings/C1/events", body, format="json")
    assert resp.status_code == 201, resp.content
    links = EventThing.objects.filter(event_id=resp.json()["id"])
    assert [(lk.thing_id, lk.involvement) for lk in links] == [(pier.id, "mentioned")]
    crane = thing_in("C2", "Crane 4", kind="object")
    before = EventThing.objects.count()
    resp = c.post("/api/proceedings/C1/events", {**body, "things": [{"thing_id": crane.id}]}, format="json")
    assert resp.status_code == 400 and EventThing.objects.count() == before


def test_new_person_or_thing_from_selected_words(world):
    c = world["client"]
    resp = c.post("/api/proceedings/C1/capture/new-name", {"name": "  Loading dock B ", "kind": "place"},
                  format="json")
    assert resp.status_code == 201, resp.content
    made = resp.json()
    thing = Thing.objects.get(id=made["id"])
    assert (made["kind"], made["thing_kind"], thing.name) == ("thing", "place", "Loading dock B")
    assert ProceedingThing.objects.filter(proceeding__code="C1", thing=thing).exists()

    resp = c.post("/api/proceedings/C1/capture/new-name", {"name": "Oliver Example-Witness", "kind": "person"},
                  format="json")
    assert resp.status_code == 201, resp.content
    person = resp.json()
    assert person["kind"] == "person" and Party.objects.get(id=person["id"]).name == "Oliver Example-Witness"
    # The new person is one of the case's people at once, so the @ picker and the save accept them.
    assert person["id"] in {p["id"] for p in c.get("/api/proceedings/C1/capture/people").json()}

    assert c.post("/api/proceedings/C1/capture/new-name", {"name": " ", "kind": "place"},
                  format="json").status_code == 400
    assert c.post("/api/proceedings/C1/capture/new-name", {"name": "X", "kind": "planet"},
                  format="json").status_code == 400
