"""The same person given the same role in a case on a server and on a paired desktop while apart, with claims and a
lawyer that refer to each copy's own row. Synthetic data only.

Every story ends by comparing what both copies hold, not only that sync says it succeeded.
"""

import pytest
from django.contrib.auth import get_user_model

from caseorg_core.cases.models import ClaimIssue, ClaimParty, Party, Proceeding, ProceedingParty
from caseorg_core.sync import client
from caseorg_core.sync.identity import uuid_for
from caseorg_core.sync.models import SyncPairingCode, SyncPeer
from caseorg_core.sync.s5_testing import HUB_URL, CopyTransport

from .models import CaseRole
from .test_note_sync import pair, pending  # noqa: F401


def add_role(notes=""):
    return ProceedingParty.objects.create(proceeding=Proceeding.objects.get(), role="defendant", side="opposing",
                                          party=Party.objects.get(name="Owen Tran"), notes=notes)


def add_claim(number, role):
    return ClaimIssue.objects.create(proceeding=role.proceeding, local_id=number, title=f"Claim {number}",
                                     advanced_by=role)


def give(number, role):
    claim = ClaimIssue.objects.get(local_id=number)
    claim.advanced_by = role
    claim.save()  # adds the claim's own row for the party too


def represent(role):
    CaseRole.objects.get(party__name="O. Tran").acts_for.add(role)


def held(pair, copy):
    """The roles, whose claims they are and whom the lawyer acts for, each role by its sync id."""
    with pair.on(copy):
        return {
            "roles": sorted((str(uuid_for(r)), r.party.name, r.role, r.notes) for r in
                            ProceedingParty.objects.select_related("party")),
            "claims": sorted((c.local_id, str(uuid_for(c.advanced_by)) if c.advanced_by else None)
                             for c in ClaimIssue.objects.select_related("advanced_by")),
            "claim parties": sorted((c.claim.local_id, str(uuid_for(c.party)), str(uuid_for(c)))
                                    for c in ClaimParty.objects.select_related("claim", "party")),
            "acts for": sorted(str(uuid_for(r)) for r in CaseRole.objects.get(party__name="O. Tran").acts_for.all()),
        }


def same(pair):
    pair.sync()
    pair.sync()
    found = held(pair, pair.hub)
    assert found == held(pair, pair.desk)
    return found


def test_the_same_role_on_both_copies_each_with_its_own_claim(pair):  # noqa: F811
    with pair.on(pair.hub):
        add_claim("A1", add_role())
    with pair.on(pair.desk):
        role = add_role()
        add_claim("A2", role)
        represent(role)
    found = same(pair)
    (role,) = found["roles"]
    assert found["claims"] == [("A1", role[0]), ("A2", role[0])] and found["acts for"] == [role[0]]
    assert not pending(pair)


def test_both_copies_give_one_claim_the_role_they_each_added(pair):  # noqa: F811
    with pair.on(pair.hub):
        ClaimIssue.objects.create(proceeding=Proceeding.objects.get(), local_id="A1", title="Claim A1")
    pair.sync()
    for copy in pair.both:
        with pair.on(copy):
            give("A1", add_role())
    found = same(pair)
    assert len(found["roles"]) == len(found["claim parties"]) == 1 and not pending(pair)
    assert found["claims"] == [("A1", found["roles"][0][0])]


def test_the_same_role_with_different_notes_is_a_conflict_and_nothing_is_lost(pair):  # noqa: F811
    with pair.on(pair.hub):
        add_role("Served in May")
    with pair.on(pair.desk):
        add_claim("A2", add_role("Moved to Surrey"))
    found = same(pair)
    (conflict,) = pending(pair)
    assert conflict.changed_fields == ["notes"]
    assert (conflict.server_fields["notes"], conflict.desktop_fields["notes"]) == ("Served in May", "Moved to Surrey")
    assert found["claims"] == [("A2", found["roles"][0][0])]


@pytest.fixture
def role_and_claim(pair):  # noqa: F811
    with pair.on(pair.hub):
        role = add_role("First")
        add_claim("A1", role)
        represent(role)
    assert len(same(pair)["roles"]) == 1
    return pair


def take_off():
    ClaimIssue.objects.update(advanced_by=None)
    ClaimParty.objects.all().delete()
    ProceedingParty.objects.get().delete()


@pytest.mark.parametrize("copy", ["desk", "hub"])
def test_a_role_taken_off_and_given_again_before_a_sync(role_and_claim, copy):
    pair = role_and_claim
    with pair.on(getattr(pair, copy)):
        take_off()
        again = add_role("Second")
        give("A1", again)
        uid = str(uuid_for(again))
    found = same(pair)
    assert found["roles"] == [(uid, "Owen Tran", "defendant", "Second")] and found["claims"] == [("A1", uid)]
    assert [c[:2] for c in found["claim parties"]] == [("A1", uid)] and found["acts for"] == []
    assert not pending(pair)


def test_another_desktop_follows_a_role_given_again(role_and_claim):
    pair = role_and_claim
    copies = pair.on.__self__
    third = copies.create("third")
    transport = CopyTransport(copies, pair.hub)
    with pair.on(third):
        third.user = get_user_model().objects.create_superuser("tablet", password="a-long-test-password")
    with pair.on(pair.hub):
        _, code = SyncPairingCode.issue(pair.hub.user, "Tablet")

    def sync_third():
        with pair.on(third):
            out = client.sync_once(user=third.user, transport=transport)
            assert out["status"] == SyncPeer.Status.SYNCED, out

    with pair.on(third):
        client.pair_with_hub(HUB_URL, code, "Tablet", third.user, transport=transport)
    sync_third()
    assert held(pair, third) == held(pair, pair.hub)
    with pair.on(pair.desk):
        take_off()
        give("A1", add_role("Second"))
    found = same(pair)
    sync_third()
    assert held(pair, third) == found and found["roles"][0][3] == "Second"


def test_taken_off_and_given_again_while_the_server_changed_it(role_and_claim):
    pair = role_and_claim
    with pair.on(pair.hub):
        ProceedingParty.objects.update(notes="Written on the server")
    with pair.on(pair.desk):
        take_off()
        again = add_role("Written on the desktop")
        give("A1", again)
        uid = str(uuid_for(again))
    found = same(pair)
    assert found["roles"] == [(uid, "Owen Tran", "defendant", "Written on the server")]
    assert found["claims"] == [("A1", uid)]
    (conflict,) = pending(pair)
    assert str(conflict.row_uuid) == uid and conflict.desktop_fields["notes"] == "Written on the desktop"


def test_only_taken_off_is_still_taken_off(role_and_claim):
    with role_and_claim.on(role_and_claim.desk):
        take_off()
    assert same(role_and_claim) == {"roles": [], "claims": [("A1", None)], "claim parties": [], "acts for": []}
