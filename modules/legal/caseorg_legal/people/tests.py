"""S4: lawyers and other people in a case, and the outbound guard covering them (invented data)."""

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.cases import parties as party_services
from caseorg_core.cases.models import Party, PartyAddress, PartyIdentifier, PartyLink, Proceeding, ProceedingParty
from caseorg_legal.research.guard import outbound_refusal


@pytest.fixture
def api(db):
    get_user_model().objects.create_user("tester", password="a-long-test-password")
    c = APIClient()
    assert c.login(username="tester", password="a-long-test-password")
    return c


@pytest.fixture
def case(db):
    proc = Proceeding.objects.create(label="Acme dispute", code="acme")
    smith = ProceedingParty.objects.create(
        proceeding=proc, party=Party.objects.create(name="Jane Smith", kind="person"), role="plaintiff", side="ours"
    )
    acme = ProceedingParty.objects.create(
        proceeding=proc, party=Party.objects.create(name="Acme Holdings Ltd.", kind="organization"),
        role="defendant", side="opposing",
    )
    return proc, smith, acme


def test_lawyer_acts_for_parties_of_the_case_only(api, case):
    proc, smith, acme = case
    moore = Party.objects.create(name="Kim Moore", kind="person")
    firm = Party.objects.create(name="Moore Example LLP", kind="organization")
    res = api.post(
        "/api/proceedings/acme/case-roles",
        {"party_id": moore.id, "role": "lawyer", "title": "Counsel", "side": "ours", "acts_for": [smith.id],
         "firm_id": firm.id, "valid_from": "2026-11-01"},
        format="json",
    )
    assert res.status_code == 201, res.json()
    body = res.json()
    assert body["acts_for"][0]["name"] == "Jane Smith" and body["firm"]["name"] == "Moore Example LLP"
    assert body["is_current"] is True

    other = Proceeding.objects.create(label="Other", code="other")
    outsider = ProceedingParty.objects.create(
        proceeding=other, party=Party.objects.create(name="Outsider Inc.", kind="organization"),
        role="defendant", side="opposing",
    )
    bad = api.post(
        "/api/proceedings/acme/case-roles",
        {"party_id": moore.id, "role": "lawyer", "acts_for": [outsider.id]},
        format="json",
    )
    assert bad.status_code == 400
    person_as_firm = api.post(
        "/api/proceedings/acme/case-roles", {"party_id": moore.id, "role": "lawyer", "firm_id": moore.id}, format="json"
    )
    assert person_as_firm.status_code == 400


def test_change_of_counsel_keeps_history(api, case):
    proc, smith, _ = case
    first = Party.objects.create(name="First Lawyer", kind="person")
    second = Party.objects.create(name="Second Lawyer", kind="person")
    r1 = api.post("/api/proceedings/acme/case-roles", {"party_id": first.id, "role": "lawyer", "acts_for": [smith.id]}, format="json").json()
    api.patch(f"/api/proceedings/acme/case-roles/{r1['id']}", {"valid_to": "2020-01-31"}, format="json")
    api.post("/api/proceedings/acme/case-roles", {"party_id": second.id, "role": "lawyer", "acts_for": [smith.id]}, format="json")
    lawyers = api.get("/api/proceedings/acme/case-roles", {"role": "lawyer"}).json()
    assert {(r["person"]["name"], r["is_current"]) for r in lawyers} == {("First Lawyer", False), ("Second Lawyer", True)}
    bad = api.patch(f"/api/proceedings/acme/case-roles/{r1['id']}", {"valid_from": "2021-01-01"}, format="json")
    assert bad.status_code == 400  # ends before it starts


def test_other_people_and_filtering(api, case):
    w = Party.objects.create(name="Wanda Witness", kind="person")
    api.post("/api/proceedings/acme/case-roles", {"party_id": w.id, "role": "witness", "side": "ours"}, format="json")
    others = api.get("/api/proceedings/acme/case-roles", {"exclude": "lawyer"}).json()
    assert [r["role"] for r in others] == ["witness"]
    rid = others[0]["id"]
    assert api.delete(f"/api/proceedings/acme/case-roles/{rid}").status_code == 204
    assert api.get("/api/proceedings/other/case-roles").status_code == 404


def test_lawyer_counts_as_a_reference_to_the_party(api, case):
    proc, smith, _ = case
    moore = Party.objects.create(name="Kim Moore", kind="person")
    api.post("/api/proceedings/acme/case-roles", {"party_id": moore.id, "role": "lawyer", "acts_for": [smith.id]}, format="json")
    assert party_services.party_references(smith) == [{"model": "people.CaseRole", "label": "lawyer or agent", "count": 1}]


def test_guard_blocks_everyone_in_the_case_and_their_addresses(case):
    proc, smith, acme = case
    park = Party.objects.create(name="Robin Parkhurst", kind="person")
    PartyLink.objects.create(from_party=park, to_party=acme.party, kind="director")
    PartyIdentifier.objects.create(party=smith.party, kind="alias", value="Janie Smythe")
    PartyAddress.objects.create(party=acme.party, kind="registered", line1="100 Example Street", postal_code="V0V 0V0")
    from caseorg_legal.people.models import CaseRole

    lawyer = Party.objects.create(name="Kim Moore", kind="person")
    firm = Party.objects.create(name="Moore Example LLP", kind="organization")
    CaseRole.objects.create(proceeding=proc, party=lawyer, firm=firm, role="lawyer")

    for text, reason in [
        ("director liability Robin Parkhurst", "party name"),
        ("Janie Smythe negligence", "party name"),
        ("Kim Moore solicitor duty", "party name"),
        ("Moore Example LLP conflict", "party name"),
        ("lease at 100 Example Street", "address"),
        ("postal V0V 0V0 lease", "address"),
    ]:
        refusal = outbound_refusal(text, proc)
        assert refusal and reason in refusal, (text, refusal)
    assert outbound_refusal("duty of honest performance", proc) is None


def test_case_roles_count_as_people_of_the_case_for_core(case):
    from caseorg_core.cases import case_people

    from .models import CaseRole

    proc, smith, _acme = case
    witness = Party.objects.create(name="Wren Example", kind="person")
    CaseRole.objects.create(proceeding=proc, party=witness, role=CaseRole.Role.WITNESS)
    people = case_people.members(proc)
    assert people[smith.party_id] == "Plaintiff" and people[witness.id] == "Witness"
    found = Party.objects.create(name="Named Only", kind="person")
    said = case_people.add_mentioned(proceeding=proc, party=found, note="Named in chat messages")
    role = CaseRole.objects.get(proceeding=proc, party=found)
    assert (role.role, role.status, role.connection) == ("mentioned", "proposed", "outside") and "proposed" in said
    assert "already recorded" in case_people.add_mentioned(proceeding=proc, party=found)
    assert case_people.is_member(proc, found.id)


# --- everyone across cases (plan §10.4) -------------------------------------------------------


@pytest.fixture
def across(case):
    from caseorg_core.cases import merge

    from .models import CaseRole

    proc, smith, acme = case
    other = Proceeding.objects.create(label="Second dispute", code="second")
    moore = Party.objects.create(name="Kim Moore", kind="person", short_name="KM")
    role = CaseRole.objects.create(proceeding=proc, party=moore, role="lawyer", side="opposing", title="Counsel")
    role.acts_for.set([acme])
    CaseRole.objects.create(proceeding=other, party=moore, role="witness", side="ours", status="proposed",
                            connection="outside")
    ProceedingParty.objects.create(proceeding=other, party=smith.party, role="defendant", side="opposing")
    PartyIdentifier.objects.create(party=moore, kind="phone", value="+1 (604) 555-0142")
    PartyIdentifier.objects.create(party=smith.party, kind="alias", value="Janie Smythe")
    Party.objects.create(name="In No Case", kind="person")
    dup = Party.objects.create(name="K. Moore", kind="person")
    CaseRole.objects.create(proceeding=other, party=dup, role="expert")
    merge.merge(merged=dup, kept=moore, user=None)
    CaseRole.objects.create(proceeding=proc, party=dup, role="other")  # a row left on the merged record
    return moore, dup


def names(api, **params):
    res = api.get("/api/people/across-cases", params)
    assert res.status_code == 200, res.content
    return [p["name"] for p in res.json()["people"]]


def test_people_across_cases_lists_roles_and_leaves_out_merged_records(api, across):
    moore, dup = across
    body = api.get("/api/people/across-cases").json()
    assert [p["name"] for p in body["people"]] == ["Acme Holdings Ltd.", "Jane Smith", "Kim Moore"]  # not K. Moore
    kim = body["people"][2]
    assert kim["party_id"] == moore.id
    roles = {(r["case"]["code"], r["role"]): r for r in kim["roles"]}
    assert set(roles) == {("acme", "lawyer"), ("second", "witness"), ("second", "expert")}  # the merged one's role
    lawyer = roles[("acme", "lawyer")]
    assert (lawyer["side_label"], lawyer["acts_for"], lawyer["title"]) == ("Opposing", ["Acme Holdings Ltd."], "Counsel")
    assert (roles[("second", "witness")]["status_label"], roles[("second", "witness")]["connection"]) == (
        "Proposed", "outside")
    jane = {(r["case"]["code"], r["role_label"], r["source"]) for r in body["people"][1]["roles"]}
    assert jane == {("acme", "Plaintiff", "party"), ("second", "Defendant", "party")}
    assert [c["code"] for c in body["cases"]] == ["acme", "second"]
    assert {"value": "witness", "label": "Witness"} in body["roles"]


def test_people_across_cases_search_and_filters(api, across):
    assert names(api, q="604 555 0142") == ["Kim Moore"]  # a number, however it was written
    assert names(api, q="5550142") == ["Kim Moore"]
    assert names(api, q="smythe") == ["Jane Smith"] and names(api, q="km") == ["Kim Moore"]
    assert names(api, q="k. moore") == ["Kim Moore"]  # the merged record's name is now an alias
    assert names(api, case="second") == ["Jane Smith", "Kim Moore"]
    assert names(api, role="lawyer") == ["Kim Moore"] and names(api, role="plaintiff") == ["Jane Smith"]
    assert names(api, kind="organization") == ["Acme Holdings Ltd."]
    assert names(api, side="opposing") == ["Acme Holdings Ltd.", "Jane Smith", "Kim Moore"]
    # Filters apply to one role together: Kim is a lawyer in acme and on our side only in the second case.
    assert names(api, role="lawyer", side="ours") == [] and names(api, case="second", side="ours") == ["Kim Moore"]
    # Scoping to ?case=second keeps each person's returned roles and filter options within second only.
    second_body = api.get("/api/people/across-cases", {"case": "second"}).json()
    assert [c["code"] for c in second_body["cases"]] == ["second"]
    for p in second_body["people"]:
        assert all(r["case"]["code"] == "second" for r in p["roles"])
    assert api.get("/api/people/across-cases", {"kind": "robot"}).status_code == 400
