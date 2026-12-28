"""The same party chosen for the same group, or for the same relief, on a server and a paired desktop while apart."""

from caseorg_core.cases.models import Party, PartyGroup, PartyGroupMember, Proceeding, ProceedingParty
from caseorg_core.sync.identity import uuid_for
from caseorg_legal.relief.models import ReliefParty, ReliefSought

from .test_note_sync import pair, pending  # noqa: F401


def role():
    return ProceedingParty.objects.create(proceeding=Proceeding.objects.get(), role="defendant", side="opposing",
                                          party=Party.objects.get(name="Owen Tran"))


def both(pair, model, choose):
    for copy in pair.both:
        with pair.on(copy):
            choose()
    pair.sync()
    pair.sync()
    found = []
    for copy in pair.both:
        with pair.on(copy):
            found.append([str(uuid_for(r)) for r in model.objects.all()])
    assert found[0] == found[1] and len(found[0]) == 1 and not pending(pair)


def test_one_group_member_added_on_both_copies(pair):  # noqa: F811
    with pair.on(pair.hub):
        role()
        PartyGroup.objects.create(proceeding=Proceeding.objects.get(), name="The Trans")
    pair.sync()
    both(pair, PartyGroupMember, lambda: PartyGroupMember.objects.create(
        group=PartyGroup.objects.get(), party=ProceedingParty.objects.get()))


def test_one_party_chosen_for_relief_on_both_copies(pair):  # noqa: F811
    with pair.on(pair.hub):
        role()
        ReliefSought.objects.create(proceeding=Proceeding.objects.get(), local_id="R1", wording="Damages")
    pair.sync()
    both(pair, ReliefParty, lambda: ReliefParty.objects.create(
        relief=ReliefSought.objects.get(), relation="against", party=ProceedingParty.objects.get()))
