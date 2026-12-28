"""The claim an AI reads names the person kept after two records of one person were merged. Made-up data only."""

import json

import pytest
from django.contrib.auth import get_user_model

from caseorg_core.ai.services.tools import _tool_get_claim_brief
from caseorg_core.cases import merge
from caseorg_core.cases.models import ClaimIssue, Party, Position, Proceeding, ProceedingParty


@pytest.mark.django_db
def test_a_claim_brief_names_the_kept_person():
    user = get_user_model().objects.create_user("tester", password="a-long-test-password")
    case = Proceeding.objects.create(code="ROLE", label="Roles")
    double, kept = (ProceedingParty.objects.create(
        proceeding=case, party=Party.objects.create(name=name, kind="person"), role="defendant", side="opposing")
        for name in ("R. Park", "Robin Park"))
    claim = ClaimIssue.objects.create(proceeding=case, local_id="A1", title="Claim", advanced_by=double)
    Position.objects.create(claim=claim, party=double, stance="denies", summary="Not so")
    merge.merge(merged=double.party, kept=kept.party, user=user)
    brief = _tool_get_claim_brief({"claim_local_id": "A1"}, user=user, proceeding=case, destination="local")
    text = json.dumps(brief, default=str)
    assert "R. Park" not in text
    assert brief["advanced_by"] == brief["brought_by"] == "Robin Park"
    assert brief["positions"] == [{"party": "Robin Park", "stance": "denies", "summary": "Not so"}]
    assert list(Position.objects.values_list("party_id", flat=True)) == [double.pk]
