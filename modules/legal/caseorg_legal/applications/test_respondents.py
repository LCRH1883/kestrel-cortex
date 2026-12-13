"""Choosing parties by group outside claims: application respondents, and claim sides shown in the matrix and briefs."""

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.ai.services.tools import _tool_get_claim_brief
from caseorg_core.cases.groups import ensure_role_groups
from caseorg_core.cases.models import ClaimIssue, Party, PartyGroup, Proceeding, ProceedingParty
from caseorg_core.cases.parties import set_claim_selection
from caseorg_core.sync.registry import unclassified
from caseorg_legal.analysis.services.issue_matrix import issue_matrix

from .models import Application


@pytest.fixture
def user(db):
    return get_user_model().objects.create_user("tester", password="a-long-test-password")


@pytest.fixture
def api(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


@pytest.fixture
def case(db):
    proc = Proceeding.objects.create(label="Acme dispute", code="acme")

    def add(name, role, side):
        return ProceedingParty.objects.create(proceeding=proc, party=Party.objects.create(name=name), role=role, side=side)

    smith = add("Jane Smith", "plaintiff", "ours")
    acme = add("Acme Holdings Ltd.", "defendant", "opposing")
    beta = add("Beta Corp.", "defendant", "opposing")
    ensure_role_groups(proc)
    defendants = PartyGroup.objects.get(proceeding=proc, kind="role", role="defendant")
    return proc, smith, acme, beta, defendants


def test_application_against_a_group_follows_its_members(api, case):
    proc, smith, acme, beta, defendants = case
    res = api.post(
        "/api/proceedings/acme/applications",
        {"title": "Production of documents", "applicant_id": smith.id, "respondent_group_ids": [defendants.id]},
        format="json",
    )
    assert res.status_code == 201, res.json()
    app = Application.objects.get(pk=res.json()["id"])
    assert set(app.respondents.values_list("id", flat=True)) == {acme.id, beta.id}

    # A defendant added later is covered, and flagged as joining after the group was chosen.
    late = ProceedingParty.objects.create(proceeding=proc, party=Party.objects.create(name="R. Park"), role="defendant", side="opposing")
    assert late in app.respondents.all()
    body = api.get(f"/api/proceedings/acme/applications/{app.id}").json()
    side = body["respondent_side"]
    assert side["group_ids"] == [defendants.id] and side["party_ids"] == []
    flagged = {c["name"]: c["added_after_selection"] for c in side["covered"]}
    assert flagged["R. Park"] is True and flagged["Beta Corp."] is False

    # A removed party drops out.
    beta.status = "removed"
    beta.save()
    assert beta not in app.respondents.all()


def test_changing_individual_respondents_keeps_chosen_groups(api, case):
    proc, smith, acme, beta, defendants = case
    app_id = api.post(
        "/api/proceedings/acme/applications",
        {"title": "Adjournment", "respondent_group_ids": [defendants.id]},
        format="json",
    ).json()["id"]
    res = api.patch(f"/api/proceedings/acme/applications/{app_id}", {"respondent_ids": [smith.id]}, format="json")
    assert res.status_code == 200, res.json()
    side = res.json()["respondent_side"]
    assert side["group_ids"] == [defendants.id] and side["party_ids"] == [smith.id]
    assert set(Application.objects.get(pk=app_id).respondents.values_list("id", flat=True)) == {smith.id, acme.id, beta.id}
    bad = api.patch(f"/api/proceedings/acme/applications/{app_id}", {"respondent_group_ids": [999999]}, format="json")
    assert bad.status_code == 400


def test_claims_filter_by_party_on_either_side(api, case):
    proc, smith, acme, beta, defendants = case
    claim = ClaimIssue.objects.create(proceeding=proc, local_id="A1", title="Breach", advanced_by=smith)
    set_claim_selection(claim, "against", party_ids=[], group_ids=[defendants.id])
    ClaimIssue.objects.create(proceeding=proc, local_id="A2", title="Other", advanced_by=smith)
    ids = [c["local_id"] for c in api.get(f"/api/proceedings/acme/claims?party={beta.id}").json()]
    assert ids == ["A1"]
    assert api.get("/api/proceedings/acme/claims?party=x").json() == []


def test_matrix_and_brief_show_both_sides_and_joinder(user, case):
    proc, smith, acme, beta, defendants = case
    claim = ClaimIssue.objects.create(proceeding=proc, local_id="A1", title="Breach", advanced_by=smith)
    set_claim_selection(claim, "against", party_ids=[], group_ids=[defendants.id])
    ClaimIssue.objects.filter(pk=claim.pk).update(against_joinder="joint_several")
    row = issue_matrix(proc, user=user)["claims"][0]
    assert (row["brought_by"], row["against"], row["against_joinder"]) == ("Jane Smith", "Defendants", "Jointly and severally")
    brief = _tool_get_claim_brief({"claim_local_id": "A1"}, user=user, proceeding=proc, destination="local_ai")
    assert brief["against"] == "Defendants" and brief["against_joinder"] == "Jointly and severally"


def test_respondent_selection_is_classified_for_sync(db):
    assert "applications.ApplicationRespondent" not in unclassified()
