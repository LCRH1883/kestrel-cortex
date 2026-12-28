"""Two records of one person who both have a role in the case, then merged: every list and every court form has the
person once, under the kept name, and what was recorded for either stays as it was. Synthetic data only."""

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.cases import case_people, merge, people_csv
from caseorg_core.cases.groups import claim_side, create_group
from caseorg_core.cases.models import ClaimIssue, Party, PartyAddress, PartyMerge, Proceeding, ProceedingParty
from caseorg_core.cases.parties import group_members, role_group
from caseorg_core.cases.roles import counted
from caseorg_core.chronology.services import _party_options
from caseorg_legal.applications import services as applications
from caseorg_legal.applications.models import Application, ApplicationRespondent
from caseorg_legal.intake import additional_claims, content, local_confirm, services
from caseorg_legal.register.correspondence_services import list_recipient_options

from . import across

DOUBLE, KEPT = "R. Park", "Robin Park"


def role(case, name, kind, side):
    party, _ = Party.objects.get_or_create(name=name, defaults={"kind": "person"})
    return ProceedingParty.objects.create(proceeding=case, party=party, role=kind, side=side)


@pytest.fixture
def user(db):
    return get_user_model().objects.create_user("tester", password="a-long-test-password")


@pytest.fixture
def case(db):
    return Proceeding.objects.create(code="ROLE", label="Roles", court_file_number="S-1", court="Test court",
                                     title_is_custom=False)


@pytest.fixture
def ours(case, user):
    """(the double, the kept one): both plaintiffs on our side, against Dana Lee."""
    pair = role(case, DOUBLE, "plaintiff", "ours"), role(case, KEPT, "plaintiff", "ours")
    role(case, "Dana Lee", "defendant", "opposing")
    ClaimIssue.objects.create(proceeding=case, local_id="A1", title="Claim", advanced_by=pair[0])
    create_group(case, name="The Parks", defined_term="the Parks", member_ids=[pp.pk for pp in pair])
    for pp in pair:
        PartyAddress.objects.create(party=pp.party, kind="service", proceeding=case, line1="1 Example St")
    return pair


def merged(user):
    return merge.merge(merged=Party.objects.get(name=DOUBLE), kept=Party.objects.get(name=KEPT), user=user)


def test_lists_title_and_groups_have_the_person_once(case, user, ours):
    double, kept = ours
    client = APIClient()
    client.force_authenticate(user)
    case.refresh_from_db()
    merged(user)
    case.refresh_from_db()
    assert case.title == "Robin Park v. Dana Lee"
    listed = client.get("/api/proceedings/ROLE/parties")
    assert listed.status_code == 200 and [r["name"] for r in listed.json()] == ["Dana Lee", KEPT]
    everyone = {double.party_id, kept.party_id} & case_people.party_ids(case)
    assert everyone == {kept.party_id}
    assert DOUBLE not in people_csv.export_csv(case).replace("Robin Park", "")
    assert [o["name"] for o in _party_options(case)].count(KEPT) == 1
    assert DOUBLE not in [o["name"] for o in _party_options(case)]
    assert [p["party_id"] for p in list_recipient_options(case)["parties"]].count(kept.party_id) == 1
    assert double.party_id not in [p["party_id"] for p in list_recipient_options(case)["parties"]]
    assert group_members(role_group(case, "plaintiff")) == [kept]
    assert [p["name"] for p in across.listing(case="ROLE")["people"]].count(KEPT) == 1
    side = claim_side(ClaimIssue.objects.get(), "advanced_by")
    assert side["party_ids"] == [kept.pk] and [p["name"] for p in side["covered"]] == [KEPT]
    assert ClaimIssue.objects.get().advanced_by == double  # shown so; the record is as it was
    merge.undo(record=PartyMerge.objects.get(), user=user)
    case.refresh_from_db()
    assert counted(case.parties.filter(role="plaintiff")).count() == 2 and DOUBLE in case.title


def test_a_notice_of_claim_names_the_person_once(case, user, ours):
    merged(user)
    form = content.gather(case)
    assert [p.name for p in form.plaintiffs] == [KEPT]
    assert len(form.service_addresses) == 1 and form.service_addresses[0].startswith(KEPT)
    assert form.defined_terms == ["Robin Park (together, “the Parks”)"]
    assert services._lead_plaintiff(case) == ours[1]
    assert [pp.party.name for pp in local_confirm._case_parties(case).filter(role="plaintiff")] == [KEPT]


def test_a_counterclaim_drafted_for_the_double_names_the_kept_person(case, user):
    double, kept = (role(case, name, "defendant", "ours") for name in (DOUBLE, KEPT))
    plaintiff = role(case, "Dana Lee", "plaintiff", "opposing")
    merged(user)
    form = additional_claims.gather(case, "counterclaim", [double, kept], [plaintiff])
    assert [p.name for p in form.defendants] == [KEPT]
    built = additional_claims.build("Counterclaim", case, "counterclaim", [double], [plaintiff])
    text = document_text(built)
    assert KEPT in text and DOUBLE not in text


def document_text(built):
    import io
    import zipfile

    return zipfile.ZipFile(io.BytesIO(built.data)).read("word/document.xml").decode()


def test_someone_removed_does_not_hide_the_one_still_in_the_case(case, user, ours):
    double, kept = ours
    ProceedingParty.objects.filter(pk=kept.pk).update(status="removed")
    merged(user)
    assert [p.name for p in content.gather(case).plaintiffs] == [DOUBLE]


def test_an_applications_respondents_stay_as_recorded(case, user, ours):
    double, kept = ours
    app = Application.objects.create(proceeding=case, title="Motion", created_by=user)
    ApplicationRespondent.objects.create(application=app, party=double)
    applications._sync_respondents(app)
    merged(user)
    applications._sync_respondents(app)
    assert list(app.respondents.all()) == [double]
