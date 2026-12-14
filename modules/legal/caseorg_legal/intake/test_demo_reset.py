"""Removing demo data still works once demo cases hold the newer case records (groups, relief, roles, drafts,
application picks, links to a real case), and the real case keeps its own records."""

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from rest_framework.test import APIClient

from caseorg_core.cases.groups import ensure_role_groups
from caseorg_core.cases.management.commands.seed_demo import remove_synthetic_data
from caseorg_core.cases.models import Party, PartyGroup, Proceeding, ProceedingLink, ProceedingParty

from .services import create_draft

PASSWORD = "a-long-test-password"


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setenv("DEMO_USERNAME", "tester")
    monkeypatch.setenv("DEMO_PASSWORD", PASSWORD)
    call_command("seed_demo", "--no-files")
    c = APIClient()
    assert c.login(username="tester", password=PASSWORD)
    return c


def test_demo_reset_clears_new_records_and_keeps_the_real_case(client):
    user = get_user_model().objects.get(username="tester")
    c1 = Proceeding.objects.get(code="C1")
    real = Proceeding.objects.create(label="My own case", code="mine")
    mine = ProceedingParty.objects.create(proceeding=real, party=Party.objects.create(name="Real Person"), role="plaintiff", side="ours")

    ensure_role_groups(c1)
    defendants = PartyGroup.objects.get(proceeding=c1, kind="role", role="defendant")
    custom = client.post("/api/proceedings/C1/groups", {"name": "Directors"}, format="json")
    assert custom.status_code == 201, custom.content
    assert client.post("/api/proceedings/C1/applications", {"title": "Adjourn", "respondent_group_ids": [defendants.id]}, format="json").status_code == 201
    assert client.post("/api/proceedings/C1/relief", {"wording": "Costs"}, format="json").status_code == 201
    lawyer = Party.objects.create(name="Sam Counsel")
    assert client.post("/api/proceedings/C1/case-roles", {"party_id": lawyer.id, "role": "lawyer"}, format="json").status_code == 201
    create_draft(c1, user)
    assert client.post("/api/proceedings/mine/linked-cases", {"code": "C1"}, format="json").status_code == 201

    remove_synthetic_data()

    assert not Proceeding.objects.filter(is_synthetic=True).exists()
    assert not ProceedingLink.objects.exists(), "a link to a removed demo case goes with it"
    assert Proceeding.objects.filter(code="mine").exists() and ProceedingParty.objects.filter(pk=mine.pk).exists()
