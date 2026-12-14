"""Party groups on the Case page and choosing parties or groups on each side of a claim."""

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.cases.models import ClaimIssue, Party, PartyGroup, Proceeding, ProceedingParty


@pytest.fixture
def api(db):
    get_user_model().objects.create_user("tester", password="a-long-test-password")
    c = APIClient()
    assert c.login(username="tester", password="a-long-test-password")
    return c


@pytest.fixture
def case(db):
    proc = Proceeding.objects.create(label="Acme dispute", code="acme")

    def pp(name, role, side="opposing", kind="organization"):
        party = Party.objects.create(name=name, kind=kind)
        return ProceedingParty.objects.create(proceeding=proc, party=party, role=role, side=side)

    return proc, pp


def _groups(api):
    res = api.get("/api/proceedings/acme/groups")
    assert res.status_code == 200, res.json()
    return res.json()


def test_role_groups_are_listed_for_roles_in_use(api, case):
    proc, pp = case
    smith = pp("Jane Smith", "plaintiff", "ours", "person")
    acme = pp("Acme Holdings Ltd.", "defendant")
    beta = pp("Beta Corp.", "defendant")
    pp("A. Witness", "witness", "neutral", "person")
    groups = _groups(api)
    assert [(g["name"], g["kind"]) for g in groups] == [("Plaintiffs", "role"), ("Defendants", "role")]
    assert groups[0]["member_ids"] == [smith.id]
    assert set(groups[1]["member_ids"]) == {acme.id, beta.id}
    # Listing twice doesn't make a second set.
    assert len(_groups(api)) == 2


def test_custom_group_nested_inside_a_custom_group(api, case):
    proc, pp = case
    acme = pp("Acme Holdings Ltd.", "defendant")
    park = pp("R. Park", "defendant", kind="person")
    defendants = next(g for g in _groups(api) if g["role"] == "defendant")
    res = api.post(
        "/api/proceedings/acme/groups",
        {"name": "Acme defendants", "defined_term": "the Acme Defendants", "parent_id": defendants["id"],
         "member_ids": [acme.id, park.id]},
        format="json",
    )
    assert res.status_code == 201, res.json()
    outer = res.json()
    res = api.post(
        "/api/proceedings/acme/groups",
        {"name": "Acme officers", "parent_id": outer["id"], "member_ids": [park.id]},
        format="json",
    )
    assert res.status_code == 201
    inner = res.json()
    assert inner["parent_id"] == outer["id"] and inner["member_ids"] == [park.id]

    # A group can't sit inside its own subgroup.
    res = api.patch(f"/api/proceedings/acme/groups/{outer['id']}", {"parent_id": inner["id"]}, format="json")
    assert res.status_code == 400

    # Members can be changed; role groups refuse hand-picked members.
    res = api.patch(f"/api/proceedings/acme/groups/{outer['id']}", {"member_ids": [acme.id]}, format="json")
    assert res.json()["member_ids"] == [acme.id]
    res = api.patch(f"/api/proceedings/acme/groups/{defendants['id']}", {"member_ids": [acme.id]}, format="json")
    assert res.status_code == 400
    res = api.patch(f"/api/proceedings/acme/groups/{defendants['id']}", {"defined_term": "the Respondents"}, format="json")
    assert res.status_code == 200 and res.json()["defined_term"] == "the Respondents"


def test_members_must_be_parties_of_this_case(api, case):
    proc, pp = case
    other = Proceeding.objects.create(label="Other", code="other")
    outsider = ProceedingParty.objects.create(
        proceeding=other, party=Party.objects.create(name="Outsider"), role="defendant", side="opposing"
    )
    res = api.post("/api/proceedings/acme/groups", {"name": "Mixed", "member_ids": [outsider.id]}, format="json")
    assert res.status_code == 400
    assert not PartyGroup.objects.filter(name="Mixed").exists()


def test_claim_side_with_group_covers_later_member_and_flags_it(api, case):
    proc, pp = case
    smith = pp("Jane Smith", "plaintiff", "ours", "person")
    acme = pp("Acme Holdings Ltd.", "defendant")
    claim = ClaimIssue.objects.create(proceeding=proc, local_id="A1", title="Conspiracy", advanced_by=smith)
    defendants = next(g for g in _groups(api) if g["role"] == "defendant")

    res = api.put(
        "/api/proceedings/acme/claims/A1/parties",
        {"relation": "against", "party_ids": [], "group_ids": [defendants["id"]], "joinder": "joint_several"},
        format="json",
    )
    assert res.status_code == 200, res.json()
    against = res.json()["against"]
    assert against["group_ids"] == [defendants["id"]] and against["joinder"] == "joint_several"
    assert [c["id"] for c in against["covered"]] == [acme.id]

    park = pp("R. Park", "defendant", kind="person")
    sides = api.get("/api/proceedings/acme/claims/A1/parties").json()
    covered = {c["id"]: c for c in sides["against"]["covered"]}
    assert covered[park.id]["added_after_selection"] is True
    assert covered[park.id]["via_group"]["name"] == "Defendants"
    assert covered[acme.id]["added_after_selection"] is False
    assert sides["advanced_by"]["party_ids"] == [smith.id]

    # The brief carries the same sides.
    brief = api.get("/api/proceedings/acme/claims/A1/brief").json()
    assert brief["sides"]["against"]["group_ids"] == [defendants["id"]]
    claim.refresh_from_db()
    assert claim.against_joinder == "joint_several"


def test_claim_side_refuses_bad_input(api, case):
    proc, pp = case
    ClaimIssue.objects.create(proceeding=proc, local_id="A1", title="X")
    url = "/api/proceedings/acme/claims/A1/parties"
    assert api.put(url, {"relation": "sideways", "party_ids": []}, format="json").status_code == 400
    assert api.put(url, {"relation": "against", "party_ids": "1"}, format="json").status_code == 400
    assert api.put(url, {"relation": "against", "party_ids": [], "joinder": "maybe"}, format="json").status_code == 400
    assert api.put(url, {"relation": "against", "party_ids": [999999]}, format="json").status_code == 400


def test_group_in_use_cannot_be_deleted(api, case):
    proc, pp = case
    acme = pp("Acme Holdings Ltd.", "defendant")
    ClaimIssue.objects.create(proceeding=proc, local_id="A1", title="X")
    group = api.post("/api/proceedings/acme/groups", {"name": "Acme", "member_ids": [acme.id]}, format="json").json()
    api.put(
        "/api/proceedings/acme/claims/A1/parties",
        {"relation": "against", "party_ids": [], "group_ids": [group["id"]]},
        format="json",
    )
    assert _groups(api)[-1]["used_by"] == 1
    assert api.delete(f"/api/proceedings/acme/groups/{group['id']}").status_code == 409
    api.put("/api/proceedings/acme/claims/A1/parties", {"relation": "against", "party_ids": [], "group_ids": []}, format="json")
    assert api.delete(f"/api/proceedings/acme/groups/{group['id']}").status_code == 204
    defendants = next(g for g in _groups(api) if g["role"] == "defendant")
    assert api.delete(f"/api/proceedings/acme/groups/{defendants['id']}").status_code == 409
