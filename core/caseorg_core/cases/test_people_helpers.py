"""Shared people helpers used on a reviewer's explicit choice (chat names, document mentions). Invented data only."""

import pytest

from caseorg_core.cases import case_people
from caseorg_core.cases.models import Party, PartyIdentifier, Proceeding, ProceedingParty

pytestmark = pytest.mark.django_db


@pytest.fixture
def here():
    proceeding = Proceeding.objects.create(label="Synthetic helpers", code="PH1", is_synthetic=True)
    alex = Party.objects.create(name="Alex Kim", kind=Party.Kind.PERSON)
    ProceedingParty.objects.create(proceeding=proceeding, party=alex, role=ProceedingParty.Role.WITNESS)
    return proceeding, alex


def test_creating_a_mentioned_person_needs_the_product_adder(here, monkeypatch):
    proceeding, _ = here
    monkeypatch.setattr(case_people, "_adder", [])
    before = Party.objects.count()
    with pytest.raises(case_people.CannotAdd):
        case_people.create_mentioned_person(proceeding=proceeding, name="Robin Park")
    assert Party.objects.count() == before


def test_creating_a_mentioned_person_leaves_everyone_else_alone(here):
    proceeding, alex = here
    before = case_people.members(proceeding)
    person, recorded = case_people.create_mentioned_person(proceeding=proceeding, name="  Robin Park ",
                                                           note="Named in a document")
    after = case_people.members(proceeding)
    assert person.name == "Robin Park" and person.kind == Party.Kind.PERSON and "Robin Park" in recorded
    assert person.id in after and {k: after[k] for k in before} == before
    with pytest.raises(ValueError):
        case_people.create_mentioned_person(proceeding=proceeding, name="   ")


def test_adding_a_name_is_idempotent_and_keeps_its_source(here):
    proceeding, alex = here
    for expected in (True, False):
        assert case_people.add_name_identifier(
            proceeding=proceeding, party_id=alex.id, kind=PartyIdentifier.Kind.ALIAS, value="AK",
            source=PartyIdentifier.Source.DOCUMENT, note="Named in a document") is expected
    alias = PartyIdentifier.objects.get(party=alex, kind="alias")
    assert (alias.value, alias.source, alias.verified) == ("AK", "document", True)


def test_adding_a_name_refuses_other_people_and_other_details(here):
    proceeding, alex = here
    stranger = Party.objects.create(name="Lee Ha-eun", kind=Party.Kind.PERSON)
    with pytest.raises(case_people.NotAMember):
        case_people.add_name_identifier(proceeding=proceeding, party_id=stranger.id, kind="alias", value="Ha-eun",
                                        source="document")
    for kind, source in (("phone", "document"), ("alias", "guess")):
        with pytest.raises(ValueError):
            case_people.add_name_identifier(proceeding=proceeding, party_id=alex.id, kind=kind, value="x",
                                            source=source)
    assert not PartyIdentifier.objects.exists()
