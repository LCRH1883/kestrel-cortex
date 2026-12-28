"""After two records of one person are merged, claims, the issue matrix and recorded answers show the person kept.
Only what is shown: the rows stay as they were recorded. Made-up data only."""

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.cases import merge
from caseorg_core.cases.models import ClaimIssue, Position, Proceeding, ProceedingParty
from caseorg_core.cases.roles import kept_roles, with_doubles
from caseorg_legal.analysis.models import ElementProposition, FactualProposition, LegalElement, PropositionPosition
from caseorg_legal.analysis.services.issue_matrix import issue_matrix
from caseorg_legal.intake import response
from caseorg_legal.register import answer_progress
from caseorg_legal.register.models import ResponseMatch

from .test_merged_roles import DOUBLE, KEPT, merged, role

pytestmark = pytest.mark.django_db


@pytest.fixture
def world():
    user = get_user_model().objects.create_user("tester", password="a-long-test-password")
    case = Proceeding.objects.create(code="ROLE", label="Roles")
    double, kept = (role(case, name, "defendant", "ours") for name in (DOUBLE, KEPT))
    claim = ClaimIssue.objects.create(proceeding=case, local_id="A1", title="Claim", advanced_by=double)
    api = APIClient()
    api.force_authenticate(user)
    return type("World", (), dict(user=user, case=case, double=double, kept=kept, claim=claim, api=api))


def recorded(case):
    """Every row that names a role, as stored."""
    return [list(m.objects.order_by("pk").values()) for m in (ClaimIssue, Position, ProceedingParty, PropositionPosition,
                                                              LegalElement, FactualProposition, ResponseMatch)]


def test_claims_show_the_kept_person_and_both_answers(world):
    Position.objects.create(claim=world.claim, party=world.double, stance="denies", summary="From the double")
    Position.objects.create(claim=world.claim, party=world.kept, stance="admits", summary="From the kept")
    merged(world.user)
    before = recorded(world.case)
    listed = world.api.get("/api/proceedings/ROLE/claims").json()[0]
    assert listed["advanced_by"]["name"] == KEPT
    assert sorted((p["party"], p["stance"]) for p in listed["positions"]) == [(KEPT, "admits"), (KEPT, "denies")]
    brief = world.api.get("/api/proceedings/ROLE/claims/A1/brief").json()
    assert brief["advanced_by"]["party_id"] == world.kept.party_id
    assert {(p["party"]["name"], p["summary"]) for p in brief["positions"]} == {
        (KEPT, "From the double"), (KEPT, "From the kept")}
    assert len(world.api.get(f"/api/proceedings/ROLE/claims?party={world.kept.pk}").json()) == 1
    assert with_doubles(world.kept) == {world.kept.pk, world.double.pk}
    assert recorded(world.case) == before


@pytest.mark.parametrize("include_register", [False, True])
def test_the_issue_matrix_lists_the_person_once_and_loses_nothing(world, include_register):
    Position.objects.create(claim=world.claim, party=world.double, stance="denies")
    element = LegalElement.objects.create(claim=world.claim, label="Duty", burden_party=world.double, created_by=world.user)
    fact = FactualProposition.objects.create(proceeding=world.case, local_id="P1", text="Made up", created_by=world.user,
                                             advanced_by=world.double)
    ElementProposition.objects.create(claim=world.claim, element=element, proposition=fact, role="supports",
                                      created_by=world.user)
    PropositionPosition.objects.create(proposition=fact, party=world.double, stance="denies",
                                       created_by=world.user)
    merged(world.user)
    before = recorded(world.case)
    matrix = issue_matrix(world.case, user=world.user, include_register=include_register)
    assert [p["name"] for p in matrix["parties"]] == [KEPT]
    (claim,) = matrix["claims"]
    (row,) = claim["elements"]
    (link,) = row["propositions"]
    shown = [claim["advanced_by"], claim["positions"][0]["party"], row["burden_party"],
             link["proposition"]["advanced_by"], link["proposition"]["positions"][0]["party"]]
    assert [(p["id"], p["name"]) for p in shown] == [(world.kept.pk, KEPT)] * 5
    assert recorded(world.case) == before


def test_answers_to_a_pleading_carry_the_kept_name(world):
    merged(world.user)
    answers = [ResponseMatch(responding_party=r, stance="denies", source_paragraph_id=1) for r in (world.double, world.kept)]
    progress = answer_progress.measure([], answers, {world.double.pk, world.kept.pk})
    parties = answer_progress._payload(progress, answers, kept_roles([world.double]))["parties"]
    assert [(p["party_id"], p["name"]) for p in parties] == sorted(
        [(world.double.pk, KEPT), (world.kept.pk, KEPT)])
    shown = response.answers_for(world.case.pk, None, [world.double])["parties"]
    assert [(p["id"], p["name"]) for p in shown] == [(world.double.pk, KEPT)]


def test_undoing_the_merge_shows_the_double_again(world):
    from caseorg_core.cases.models import PartyMerge

    merged(world.user)
    merge.undo(record=PartyMerge.objects.get(), user=world.user)
    assert world.api.get("/api/proceedings/ROLE/claims").json()[0]["advanced_by"]["name"] == DOUBLE
    assert len(issue_matrix(world.case, user=world.user)["parties"]) == 2
