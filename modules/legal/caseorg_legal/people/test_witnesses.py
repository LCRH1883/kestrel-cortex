"""Witnesses move from the parties to the claim to case roles (invented data)."""

import importlib
from datetime import date

import pytest
from django.apps import apps as django_apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from rest_framework.test import APIClient

from caseorg_core.cases import case_people
from caseorg_core.cases.models import Party, Proceeding, ProceedingParty
from caseorg_legal.people.models import CaseRole

copy_witnesses = importlib.import_module("caseorg_legal.people.migrations.0002_witnesses_from_parties").copy_witnesses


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

    def witness(name, side, **extra):
        return ProceedingParty.objects.create(
            proceeding=proc, party=Party.objects.create(name=name, kind="person"), role="witness", side=side, **extra
        )

    return proc, smith, witness


def test_migration_copies_witnesses_once_with_sides_dates_and_notes(case):
    proc, smith, witness = case
    ours = witness("Wren Ours", "ours", notes="Saw the leak", added_on=date(2026, 1, 5), representative="R. Guard")
    opposing = witness("Olive Opposing", "opposing")
    gone = witness("Gil Gone", "neutral", status="removed", added_on=date(2026, 1, 1), removed_on=date(2026, 3, 1))
    assert copy_witnesses(django_apps) == 3
    assert copy_witnesses(django_apps) == 0  # idempotent

    roles = {r.party_id: r for r in CaseRole.objects.filter(proceeding=proc)}
    assert set(roles) == {ours.party_id, opposing.party_id, gone.party_id}  # the plaintiff is not copied
    r = roles[ours.party_id]
    assert (r.role, r.side, r.status, r.connection) == ("witness", "ours", "confirmed", "participant")
    assert (r.valid_from, r.valid_to, r.note) == (date(2026, 1, 5), None, "Saw the leak\nRepresentative: R. Guard")
    assert roles[opposing.party_id].side == "opposing"
    g = roles[gone.party_id]
    assert (g.side, g.valid_from, g.valid_to, g.is_current) == ("neutral", date(2026, 1, 1), date(2026, 3, 1), False)
    # Nothing is deleted or changed on the party rows (contract step comes later).
    assert ProceedingParty.objects.filter(proceeding=proc, role="witness").count() == 3
    assert ProceedingParty.objects.get(pk=gone.pk).status == "removed"


def test_migration_skips_a_witness_already_a_case_role(case):
    proc, _, witness = case
    w = witness("Wanda Witness", "neutral")
    CaseRole.objects.create(proceeding=proc, party=w.party, role="witness", side="ours", note="edited by hand")
    assert copy_witnesses(django_apps) == 0
    assert list(CaseRole.objects.values_list("side", "note")) == [("ours", "edited by hand")]


def test_api_refuses_a_new_witness_party(api, case):
    proc, smith, _ = case
    res = api.post("/api/proceedings/acme/parties", {"name": "New Witness", "role": "witness", "side": "neutral",
                                                     "create_new": True}, format="json")
    assert res.status_code == 400 and "People" in res.json()["detail"]
    res = api.post("/api/proceedings", {"label": "Other", "parties": [
        {"name": "Pat Example", "role": "witness", "side": "neutral"}]}, format="json")
    assert res.status_code == 400
    res = api.patch(f"/api/proceedings/acme/parties/{smith.id}", {"role": "witness"}, format="json")
    assert res.status_code == 400
    assert not ProceedingParty.objects.filter(role="witness").exists()


def test_old_witness_row_is_hidden_from_party_lists_but_still_readable(api, case):
    proc, smith, witness = case
    w = witness("Wren Example", "neutral")
    copy_witnesses(django_apps)
    listed = api.get("/api/proceedings/acme/parties").json()
    assert [p["id"] for p in listed] == [smith.id]
    detail = next(p for p in api.get("/api/proceedings").json() if p["code"] == "acme")
    assert [p["id"] for p in detail["parties"]] == [smith.id]
    assert api.get(f"/api/proceedings/acme/parties/{w.id}").json()["role"] == "witness"
    # Editing the old row without changing its role still works.
    assert api.patch(f"/api/proceedings/acme/parties/{w.id}", {"notes": "x", "role": "witness"},
                     format="json").status_code == 200
    # A lawyer acting for the old row keeps it.
    lawyer = Party.objects.create(name="Kim Moore", kind="person")
    res = api.post("/api/proceedings/acme/case-roles", {"party_id": lawyer.id, "role": "lawyer", "acts_for": [w.id]},
                   format="json")
    assert res.status_code == 201 and res.json()["acts_for"][0]["name"] == "Wren Example"


def test_each_witness_is_listed_once(api, case):
    proc, smith, witness = case
    w = witness("Wren Example", "neutral")
    copy_witnesses(django_apps)
    assert case_people.members(proc) == {smith.party_id: "Plaintiff", w.party_id: "Witness"}
    people = {p["name"]: p for p in api.get("/api/people/across-cases").json()["people"]}
    assert [(r["source"], r["role"]) for r in people["Wren Example"]["roles"]] == [("case_role", "witness")]
    # A witness only on the old row (no case role) still counts, once.
    CaseRole.objects.all().delete()
    assert case_people.members(proc)[w.party_id] == "Witness (non-party)"
    people = {p["name"]: p for p in api.get("/api/people/across-cases").json()["people"]}
    assert [r["source"] for r in people["Wren Example"]["roles"]] == ["party"]


def test_chronology_offers_case_role_witnesses(api, case):
    proc, smith, _ = case
    new = Party.objects.create(name="Nia Newwitness", kind="person")
    CaseRole.objects.create(proceeding=proc, party=new, role="witness", side="neutral")
    from caseorg_core.chronology.services import _party_options

    options = {o["name"]: o["role"] for o in _party_options(proc)}
    assert options == {"Jane Smith": "Plaintiff", "Nia Newwitness": "Witness"}


def test_demo_seed_records_the_witness_as_a_case_role(db):
    call_command("seed_demo", "--no-files")
    c3 = Proceeding.objects.get(code="C3")
    assert not ProceedingParty.objects.filter(role="witness").exists()
    role = CaseRole.objects.get(proceeding=c3, party__name="Casey Morgan")
    assert (role.role, role.side, role.status) == ("witness", "neutral", "confirmed")
    call_command("seed_demo", "--no-files")
    assert CaseRole.objects.filter(party__name="Casey Morgan").count() == 1
