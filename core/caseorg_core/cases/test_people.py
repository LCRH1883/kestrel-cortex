"""S4: contact details, addresses and links for people and organizations (invented data only)."""

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.cases.models import Party, PartyLink, Proceeding


@pytest.fixture
def api(db):
    get_user_model().objects.create_user("tester", password="a-long-test-password")
    c = APIClient()
    assert c.login(username="tester", password="a-long-test-password")
    return c


def test_create_person_asks_about_similar_names(api):
    Party.objects.create(name="Jane Smith", kind="person")
    ask = api.post("/api/people", {"name": "JANE SMITH", "kind": "person"}, format="json")
    assert ask.status_code == 409 and ask.json()["candidates"][0]["name"] == "Jane Smith"
    made = api.post("/api/people", {"name": "Jane Smith", "kind": "person", "create_new": True}, format="json")
    assert made.status_code == 201 and Party.objects.filter(name__iexact="jane smith").count() == 2


def test_search_finds_names_and_identifiers(api):
    p = Party.objects.create(name="Kim Moore", kind="person")
    api.post(f"/api/people/{p.id}/identifiers", {"kind": "email", "value": "kmoore@example.test"}, format="json")
    assert [r["name"] for r in api.get("/api/people", {"q": "kmoore"}).json()] == ["Kim Moore"]
    assert [r["name"] for r in api.get("/api/people", {"q": "moore", "kind": "organization"}).json()] == []


def test_contact_details_add_edit_delete(api):
    p = Party.objects.create(name="Kim Moore", kind="person")
    res = api.post(
        f"/api/people/{p.id}/identifiers",
        {"kind": "phone", "value": "+1 604 555 0100", "label": "work"},
        format="json",
    )
    assert res.status_code == 201
    ident = res.json()
    assert ident["is_contact"] is True and ident["label"] == "work"
    dup = api.post(f"/api/people/{p.id}/identifiers", {"kind": "phone", "value": "+1-604-555-0100"}, format="json")
    assert dup.status_code == 400  # same number, other formatting
    edited = api.patch(f"/api/people/{p.id}/identifiers/{ident['id']}", {"label": "mobile"}, format="json")
    assert edited.json()["label"] == "mobile"
    assert api.delete(f"/api/people/{p.id}/identifiers/{ident['id']}").status_code == 204
    # An identifier can't be reached through another person.
    other = Party.objects.create(name="Other", kind="person")
    ident2 = api.post(f"/api/people/{p.id}/identifiers", {"kind": "email", "value": "a@example.test"}, format="json").json()
    assert api.patch(f"/api/people/{other.id}/identifiers/{ident2['id']}", {"label": "home"}, format="json").status_code == 404


def test_addresses_general_and_for_one_case(api):
    Proceeding.objects.create(label="Acme dispute", code="acme")
    Proceeding.objects.create(label="Other", code="other")
    p = Party.objects.create(name="Acme Holdings Ltd.", kind="organization")
    general = api.post(
        f"/api/people/{p.id}/addresses",
        {"kind": "registered", "line1": "100 Example Street", "city": "Vancouver", "postal_code": "V0V 0V0"},
        format="json",
    )
    assert general.status_code == 201 and general.json()["proceeding"] is None
    service = api.post(
        f"/api/people/{p.id}/addresses",
        {"kind": "service", "line1": "200 Sample Avenue", "proceeding": "acme"},
        format="json",
    )
    assert service.json()["proceeding"] == "acme"
    api.post(f"/api/people/{p.id}/addresses", {"kind": "service", "line1": "300 Other Road", "proceeding": "other"}, format="json")
    seen = api.get(f"/api/people/{p.id}", {"proceeding": "acme"}).json()["addresses"]
    assert sorted(a["line1"] for a in seen) == ["100 Example Street", "200 Sample Avenue"]
    empty = api.post(f"/api/people/{p.id}/addresses", {"kind": "mailing"}, format="json")
    assert empty.status_code == 400
    bad = api.post(f"/api/people/{p.id}/addresses", {"kind": "nowhere", "city": "X"}, format="json")
    assert bad.status_code == 400


def test_links_read_from_both_sides(api):
    park = Party.objects.create(name="R. Park", kind="person")
    acme = Party.objects.create(name="Acme Holdings Ltd.", kind="organization")
    res = api.post(
        f"/api/people/{acme.id}/links",
        {"other_party_id": park.id, "kind": "director", "direction": "in", "valid_from": "2020-01-01"},
        format="json",
    )
    assert res.status_code == 201
    assert res.json()["direction"] == "in" and res.json()["other"]["name"] == "R. Park"
    link = PartyLink.objects.get()
    assert (link.from_party, link.to_party) == (park, acme)  # read: R. Park is director of Acme
    from_park = api.get(f"/api/people/{park.id}").json()["links"]
    assert from_park[0]["direction"] == "out" and from_park[0]["other"]["name"] == "Acme Holdings Ltd."
    assert api.post(f"/api/people/{park.id}/links", {"other_party_id": park.id, "kind": "other"}, format="json").status_code == 400
    assert api.delete(f"/api/people/{park.id}/links/{link.id}").status_code == 204


def test_renaming_a_person_updates_titles_built_from_parties(api):
    code = api.post("/api/proceedings", {"label": "Acme dispute"}, format="json").json()["code"]
    added = api.post(
        f"/api/proceedings/{code}/parties",
        {"name": "Jane Smith", "kind": "person", "role": "plaintiff", "side": "ours", "create_new": True},
        format="json",
    ).json()
    party_id = added["parties"][0]["party_id"]
    api.patch(f"/api/people/{party_id}", {"name": "Jane Smith-Lee"}, format="json")
    assert api.get(f"/api/proceedings/{code}").json()["title"] == "Jane Smith-Lee v. —"


def test_people_search_and_links_stay_isolated_to_proceeding(api):
    a = api.post("/api/proceedings", {"label": "Case A"}, format="json").json()["code"]
    b = api.post("/api/proceedings", {"label": "Case B"}, format="json").json()["code"]
    alice_id = api.post(
        f"/api/proceedings/{a}/parties",
        {"name": "Alice North", "kind": "person", "role": "plaintiff", "side": "ours", "create_new": True},
        format="json",
    ).json()["parties"][0]["party_id"]
    bob_id = api.post(
        f"/api/proceedings/{b}/parties",
        {"name": "Bob South", "kind": "person", "role": "defendant", "side": "opposing", "create_new": True},
        format="json",
    ).json()["parties"][0]["party_id"]

    # Scoped search only returns people in the requested case.
    assert [r["name"] for r in api.get("/api/people", {"q": "North", "proceeding": a}).json()] == ["Alice North"]
    assert api.get("/api/people", {"q": "North", "proceeding": b}).json() == []

    # Creating a person with proceeding=B does not collide with Alice North from case A.
    assert api.post("/api/people", {"name": "Alice North", "kind": "person", "proceeding": b}, format="json").status_code == 201
    # Creating the same name in case A still asks first.
    assert api.post("/api/people", {"name": "Alice North", "kind": "person", "proceeding": a}, format="json").status_code == 409

    # Links to someone exclusively in Case B are hidden when viewing Alice in Case A.
    assert api.post(
        f"/api/people/{alice_id}/links",
        {"other_party_id": bob_id, "kind": "affiliate", "direction": "out"},
        format="json",
    ).status_code == 201
    assert api.get(f"/api/people/{alice_id}", {"proceeding": a}).json()["links"] == []
    assert len(api.get(f"/api/people/{alice_id}").json()["links"]) == 1
