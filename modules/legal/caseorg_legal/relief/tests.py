import pytest
from django.db import IntegrityError, transaction

from caseorg_core.cases import parties as party_services
from caseorg_core.cases.models import ClaimIssue, Party, Proceeding, ProceedingParty
from caseorg_legal.relief.models import ReliefClaim, ReliefParty, ReliefResponse, ReliefSought


@pytest.fixture
def case(db):
    proc = Proceeding.objects.create(label="Acme dispute", code="acme")
    smith = ProceedingParty.objects.create(
        proceeding=proc, party=Party.objects.create(name="Jane Smith", kind="person"),
        role="plaintiff", side="ours",
    )
    acme = ProceedingParty.objects.create(
        proceeding=proc, party=Party.objects.create(name="Acme Holdings Ltd.", kind="organization"),
        role="defendant", side="opposing",
    )
    a1 = ClaimIssue.objects.create(proceeding=proc, local_id="A1", title="Breach of contract", advanced_by=smith)
    a2 = ClaimIssue.objects.create(proceeding=proc, local_id="A2", title="Negligent misrepresentation", advanced_by=smith)
    return proc, smith, acme, a1, a2


def test_relief_with_no_claims_is_general(case):
    proc, *_ = case
    costs = ReliefSought.objects.create(proceeding=proc, local_id="R1", kind="costs", wording="Costs.")
    assert costs.is_general


def test_one_relief_item_rests_on_two_claims(case):
    proc, _, _, a1, a2 = case
    damages = ReliefSought.objects.create(
        proceeding=proc, local_id="R1", kind="general_damages", wording="General damages."
    )
    ReliefClaim.objects.create(relief=damages, claim=a1)
    ReliefClaim.objects.create(relief=damages, claim=a2)
    assert not damages.is_general
    assert a1.relief_links.get().relief == damages and a2.relief_links.get().relief == damages


def test_relief_ids_are_unique_per_case_and_survive_reordering(case):
    proc, *_ = case
    r1 = ReliefSought.objects.create(proceeding=proc, local_id="R1", wording="Damages.", order=1)
    ReliefSought.objects.create(proceeding=proc, local_id="R2", wording="Costs.", order=2)
    r1.order = 3
    r1.save()
    assert list(ReliefSought.objects.filter(proceeding=proc).values_list("local_id", flat=True)) == ["R2", "R1"]
    with pytest.raises(IntegrityError), transaction.atomic():
        ReliefSought.objects.create(proceeding=proc, local_id="R1", wording="Again.")


def test_relief_against_a_group_and_one_answer_per_party(case):
    proc, smith, acme, *_ = case
    r = ReliefSought.objects.create(proceeding=proc, local_id="R1", wording="An injunction.", kind="injunction")
    ReliefParty.objects.create(relief=r, relation="sought_by", party=smith)
    ReliefParty.objects.create(relief=r, relation="against", group=party_services.role_group(proc, "defendant"))
    with pytest.raises(IntegrityError), transaction.atomic():
        ReliefParty.objects.create(relief=r, relation="against")
    ReliefResponse.objects.create(relief=r, party=acme, stance="opposes")
    with pytest.raises(IntegrityError), transaction.atomic():
        ReliefResponse.objects.create(relief=r, party=acme, stance="consents")


# --- API ------------------------------------------------------------------------------------


@pytest.fixture
def api(db):
    from django.contrib.auth import get_user_model
    from rest_framework.test import APIClient

    get_user_model().objects.create_user("tester", password="a-long-test-password")
    c = APIClient()
    assert c.login(username="tester", password="a-long-test-password")
    return c


URL = "/api/proceedings/acme/relief"


def test_api_general_and_linked_relief(api, case):
    proc, smith, acme, a1, a2 = case
    res = api.post(URL, {"kind": "costs", "wording": "Costs."}, format="json")
    assert res.status_code == 201, res.json()
    costs = res.json()
    assert costs["local_id"] == "R1" and costs["claims"] == []
    res = api.post(
        URL,
        {"kind": "general_damages", "wording": "General damages.", "amount": "25000", "claims": ["A1", "A2"]},
        format="json",
    )
    damages = res.json()
    assert damages["local_id"] == "R2" and damages["amount"] == "25000.00"
    assert [c["local_id"] for c in damages["claims"]] == ["A1", "A2"]

    assert [r["local_id"] for r in api.get(f"{URL}?scope=general").json()] == ["R1"]
    assert [r["local_id"] for r in api.get(f"{URL}?scope=linked").json()] == ["R2"]
    # One item linked to two claims shows on both.
    assert [r["local_id"] for r in api.get(f"{URL}?claim=A1").json()] == ["R2"]
    assert [r["local_id"] for r in api.get(f"{URL}?claim=A2").json()] == ["R2"]

    # Unlinking one claim leaves the other.
    res = api.patch(f"{URL}/R2", {"claims": ["A2"]}, format="json")
    assert [c["local_id"] for c in res.json()["claims"]] == ["A2"]


def test_api_refuses_bad_input(api, case):
    assert api.post(URL, {"kind": "costs"}, format="json").status_code == 400
    assert api.post(URL, {"wording": "X", "kind": "gold"}, format="json").status_code == 400
    assert api.post(URL, {"wording": "X", "amount": "-5"}, format="json").status_code == 400
    assert api.post(URL, {"wording": "X", "amount": "lots"}, format="json").status_code == 400
    assert api.post(URL, {"wording": "X", "currency": "dollars"}, format="json").status_code == 400
    assert api.post(URL, {"wording": "X", "claims": ["A99"]}, format="json").status_code == 400
    assert not ReliefSought.objects.exists()


def test_api_reorder_keeps_ids(api, case):
    for w in ("First.", "Second.", "Third."):
        api.post(URL, {"wording": w}, format="json")
    res = api.post(f"{URL}/reorder", {"order": ["R3", "R1", "R2"]}, format="json")
    assert res.status_code == 200
    assert [r["local_id"] for r in api.get(URL).json()] == ["R3", "R1", "R2"]
    assert api.post(f"{URL}/reorder", {"order": ["R3", "R1"]}, format="json").status_code == 400
    # Deleting one in the middle doesn't renumber the rest.
    assert api.delete(f"{URL}/R1").status_code == 204
    assert [r["local_id"] for r in api.get(URL).json()] == ["R3", "R2"]
    assert api.post(URL, {"wording": "Fourth."}, format="json").json()["local_id"] == "R4"


def test_api_parties_against_a_group_flags_later_member(api, case):
    proc, smith, acme, a1, a2 = case
    api.post(URL, {"wording": "Damages."}, format="json")
    defendants = party_services.role_group(proc, "defendant")
    res = api.put(
        f"{URL}/R1/parties",
        {"relation": "against", "party_ids": [], "group_ids": [defendants.id], "joinder": "joint_several"},
        format="json",
    )
    assert res.status_code == 200, res.json()
    api.put(f"{URL}/R1/parties", {"relation": "sought_by", "party_ids": [smith.id], "group_ids": []}, format="json")
    beta = ProceedingParty.objects.create(
        proceeding=proc, party=Party.objects.create(name="Beta Corp."), role="defendant", side="opposing"
    )
    body = api.get(f"{URL}/R1").json()
    against = {c["id"]: c for c in body["sides"]["against"]["covered"]}
    assert set(against) == {acme.id, beta.id}
    assert against[beta.id]["added_after_selection"] is True and against[acme.id]["added_after_selection"] is False
    assert body["sides"]["against"]["joinder"] == "joint_several"
    assert body["sides"]["sought_by"]["party_ids"] == [smith.id]
    # The group can't be deleted while relief chooses it.
    assert api.delete(f"/api/proceedings/acme/groups/{defendants.id}").status_code == 409


def test_api_answered_item_cannot_be_deleted(api, case):
    proc, smith, acme, a1, a2 = case
    api.post(URL, {"wording": "Injunction."}, format="json")
    ReliefResponse.objects.create(relief=ReliefSought.objects.get(local_id="R1"), party=acme, stance="opposes")
    assert api.delete(f"{URL}/R1").status_code == 409
    assert api.patch(f"{URL}/R1", {"status": "abandoned"}, format="json").json()["status"] == "abandoned"
