"""Merging two records of the same person, and undoing it (plan §10.3; invented data only)."""

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.cases.models import (Party, PartyAddress, PartyIdentifier, PartyLink, PartyMerge, Proceeding,
                                       ProceedingParty, merged_into)
from caseorg_core.sync import registry


@pytest.fixture
def api(db):
    get_user_model().objects.create_user("tester", password="a-long-test-password")
    c = APIClient()
    assert c.login(username="tester", password="a-long-test-password")
    return c


@pytest.fixture
def two(db):
    """The same person recorded twice, with overlapping details."""
    p1 = Proceeding.objects.create(label="First dispute", code="first")
    p2 = Proceeding.objects.create(label="Second dispute", code="second")
    kept = Party.objects.create(name="Robin Park", kind="person")
    dup = Party.objects.create(name="R. Park", kind="person")
    other = Party.objects.create(name="Acme Example Ltd.", kind="organization")
    PartyIdentifier.objects.create(party=kept, kind="phone", value="+1 604 555 0100")
    PartyIdentifier.objects.create(party=dup, kind="phone", value="+1 604 555 0100")  # the kept one has it
    PartyIdentifier.objects.create(party=dup, kind="email", value="rpark@example.test")
    PartyAddress.objects.create(party=dup, kind="mailing", line1="1 Example St")
    ProceedingParty.objects.create(proceeding=p1, party=kept, role="witness", side="neutral")
    ProceedingParty.objects.create(proceeding=p1, party=dup, role="witness", side="neutral")  # same role: stays
    ProceedingParty.objects.create(proceeding=p2, party=dup, role="plaintiff", side="ours")
    PartyLink.objects.create(from_party=dup, to_party=kept, kind="agent")  # between the two: stays
    PartyLink.objects.create(from_party=dup, to_party=other, kind="director")
    return kept, dup, other


def merge(api, dup, kept, **extra):
    return api.post(f"/api/people/{dup.id}/merge", {"into": kept.id, **extra}, format="json")


def test_preview_changes_nothing(api, two):
    kept, dup, _ = two
    res = merge(api, dup, kept, dry_run=True)
    assert res.status_code == 200, res.content
    moved = {r["model"]: r["count"] for r in res.json()["moved"]}
    assert moved == {"cases.PartyIdentifier": 1, "cases.PartyAddress": 1, "cases.ProceedingParty": 1,
                     "cases.PartyLink": 1}
    left = {(r["model"], r["why"]) for r in res.json()["left"]}
    assert left == {("cases.PartyIdentifier", "the kept record already has this"),
                    ("cases.ProceedingParty", "the kept record already has this"),
                    ("cases.PartyLink", "a link between the two records")}
    dup.refresh_from_db()
    assert merged_into(dup.id) is None and dup.identifiers.count() == 2 and not PartyMerge.objects.exists()


def test_merge_moves_everything_and_keeps_the_name(api, two):
    kept, dup, other = two
    res = merge(api, dup, kept, note="Same phone")
    assert res.status_code == 201, res.content
    assert merged_into(dup.id) == kept.id
    assert set(kept.identifiers.values_list("kind", "value")) == {
        ("phone", "+1 604 555 0100"), ("email", "rpark@example.test"), ("alias", "R. Park")}
    assert kept.addresses.count() == 1 and kept.roles.filter(proceeding__code="second").exists()
    assert PartyLink.objects.filter(from_party=kept, to_party=other).exists()
    # The merged record isn't offered any more: searching finds the kept one.
    assert [r["name"] for r in api.get("/api/people", {"q": "park"}).json()] == ["Robin Park"]
    assert api.get(f"/api/people/{dup.id}").json()["merged_into"] == kept.id
    history = api.get(f"/api/people/{kept.id}/merges").json()
    assert history[0]["merged"]["name"] == "R. Park" and history[0]["note"] == "Same phone"


def test_undo_puts_back_exactly_what_moved(api, two):
    kept, dup, other = two
    merge_id = merge(api, dup, kept).json()["id"]
    res = api.post(f"/api/people/merges/{merge_id}/undo")
    assert res.status_code == 200, res.content
    assert merged_into(dup.id) is None
    assert set(dup.identifiers.values_list("kind", flat=True)) == {"phone", "email"}
    assert set(kept.identifiers.values_list("kind", flat=True)) == {"phone"}  # the alias went too
    assert dup.roles.filter(proceeding__code="second").exists() and dup.addresses.count() == 1
    assert PartyLink.objects.filter(from_party=dup, to_party=other).exists()
    assert api.post(f"/api/people/merges/{merge_id}/undo").status_code == 400  # only once
    assert api.get(f"/api/people/{kept.id}/merges").json()[1]["undone"] is True


def test_a_row_made_again_keeps_its_time_and_the_record_has_its_new_id(api, two):
    kept, dup, _ = two
    email = dup.identifiers.get(kind="email")
    record = PartyMerge.objects.get(pk=merge(api, dup, kept).json()["id"])
    moved = kept.identifiers.get(kind="email")
    assert moved.pk != email.pk and moved.created_at == email.created_at
    assert ["cases.PartyIdentifier", moved.pk, "party"] in [row[:3] for row in record.moved]
    assert not PartyIdentifier.objects.filter(pk=email.pk).exists()


def test_a_merge_recorded_by_an_older_version_still_undoes(api, two):
    """It changed the rows in place, so its record has the ids they always had."""
    kept, dup, _ = two
    email, address = dup.identifiers.get(kind="email"), dup.addresses.get()
    for row in (email, address):
        type(row).objects.filter(pk=row.pk).update(party=kept)
    alias = PartyIdentifier.objects.create(party=kept, kind="alias", value="R. Park")
    record = PartyMerge.objects.create(kind="merge", kept=kept, merged=dup, left=[],
                                       moved=[["cases.PartyIdentifier", email.pk, "party"],
                                              ["cases.PartyAddress", address.pk, "party"]],
                                       created=[["cases.PartyIdentifier", alias.pk]])
    res = api.post(f"/api/people/merges/{record.id}/undo")
    assert res.status_code == 200 and res.json()["left"] == [], res.content
    assert merged_into(dup.id) is None and dup.addresses.get().pk == address.pk
    assert dup.identifiers.get(kind="email").value == email.value
    assert set(kept.identifiers.values_list("kind", flat=True)) == {"phone"}


def test_records_that_are_never_edited_stay(api, two, monkeypatch):
    kept, dup, _ = two
    monkeypatch.setitem(registry.REGISTRY, "cases.PartyAddress", registry.IMMUTABLE)
    res = merge(api, dup, kept)
    assert {"model": "cases.PartyAddress", "what": "party address", "count": 1,
            "why": "a record that is never edited"} in res.json()["left"]
    assert dup.addresses.count() == 1


def test_refusals(api, two):
    kept, dup, other = two
    assert merge(api, dup, dup).status_code == 400
    assert "organization" in merge(api, dup, other).json()["detail"]
    merge(api, dup, kept)
    third = Party.objects.create(name="Robin P.", kind="person")
    assert "already merged" in merge(api, third, dup).json()["detail"]
