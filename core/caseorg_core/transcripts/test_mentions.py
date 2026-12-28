"""Testimony tabs: transcript lines of this case that name a person or a place or thing, by any of their names."""

import pytest

from caseorg_core.cases.models import Party, PartyIdentifier, Proceeding, ProceedingParty, ProceedingThing, Thing

from . import samples as S
from .test_transcripts import client, read, upload, user  # noqa: F401 - pytest fixtures

pytestmark = pytest.mark.django_db
M = "/api/proceedings/{code}/transcripts/mentions"


def thing_in(code, name, aliases=()):
    thing = Thing.objects.create(name=name, kind="place", aliases=list(aliases))
    ProceedingThing.objects.create(proceeding=Proceeding.objects.get(code=code), thing=thing)
    return thing


@pytest.fixture
def transcript(client):
    return read(client, upload(client, S.THREE_PAGES))


def test_lines_naming_a_thing_by_any_of_its_names(client, transcript):
    terminal = thing_in("C1", "Deltaport container terminal", aliases=["the terminal", "gate log"])
    resp = client.get(M.format(code="C1"), {"thing": terminal.id})
    assert resp.status_code == 200, resp.content
    hits = resp.json()
    assert [(h["page"], h["line"], h["name"]) for h in hits] == [(45, 6, "the terminal"), (45, 9, "gate log")]
    h = hits[0]
    assert (h["transcript_id"], h["label"], h["speaker"]) == (transcript["id"], transcript["label"], "Q")
    assert "check with the terminal" in h["text"]
    # Another case cannot see the transcript, and cannot ask about a thing that is not its own.
    assert client.get(M.format(code="C2"), {"thing": terminal.id}).status_code == 404
    other = thing_in("C2", "the terminal")
    assert client.get(M.format(code="C2"), {"thing": other.id}).json() == []


def test_lines_naming_a_person_by_name_short_name_or_alias(client, transcript):
    lin = Party.objects.create(name="Amy Lin", short_name="Ms. Lin", kind="person")
    ProceedingParty.objects.create(proceeding=Proceeding.objects.get(code="C1"), party=lin, role="plaintiff",
                                   side="ours")
    PartyIdentifier.objects.create(party=lin, kind=PartyIdentifier.Kind.ALIAS, value="dispatcher",
                                   source=PartyIdentifier.Source.MANUAL, verified=True)
    hits = client.get(M.format(code="C1"), {"person": lin.id}).json()
    assert [(h["page"], h["line"]) for h in hits] == [(44, 6), (45, 1)]
    stranger = Party.objects.create(name="Nobody Here", kind="person")
    assert client.get(M.format(code="C1"), {"person": stranger.id}).status_code == 404
    assert client.get(M.format(code="C1")).status_code == 400
