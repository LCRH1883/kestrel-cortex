"""Two records of one person merged on a server or a paired desktop while the kept one is given, on the other copy, the
role the merged one has. Each role has a claim of its own and one is named by a filed pleading. Synthetic data only.

Whatever happened where, both copies end the same: the kept person's own role counts, the merged record keeps its role
as it was, and nothing that refers to either is changed.
"""

import pytest

from caseorg_core.cases import merge
from caseorg_core.cases.groups import claim_sides
from caseorg_core.cases.models import ClaimIssue, Party, PartyMerge, PleadingVersion, Proceeding, ProceedingParty
from caseorg_core.cases.roles import counted
from caseorg_core.sync.identity import uuid_for

from .test_note_sync import pair, pending  # noqa: F401

DOUBLE, KEPT = "O. Tran", "Owen Tran"


def add_role(name, claim):
    role = ProceedingParty.objects.create(proceeding=Proceeding.objects.get(), role="defendant", side="opposing",
                                          party=Party.objects.get(name=name))
    ClaimIssue.objects.create(proceeding=role.proceeding, local_id=claim, title=f"Claim {claim}", advanced_by=role)
    return role


@pytest.fixture
def story(pair):  # noqa: F811
    with pair.on(pair.hub):
        role = add_role(DOUBLE, "A1")
        PleadingVersion.objects.create(proceeding=role.proceeding, author=role, doc_type="response", title="Response",
                                       status="filed")
    pair.sync()
    return pair


def do_merge(pair, copy):
    with pair.on(copy):
        merge.merge(merged=Party.objects.get(name=DOUBLE), kept=Party.objects.get(name=KEPT), user=copy.user)


def undo(pair, copy):
    with pair.on(copy):
        merge.undo(record=PartyMerge.objects.get(kind="merge"), user=copy.user)


def held(pair, copy):
    with pair.on(copy):
        role = {r.pk: str(uuid_for(r)) for r in ProceedingParty.objects.all()}
        return {
            "roles": sorted((r.party.name, role[r.pk]) for r in ProceedingParty.objects.select_related("party")),
            "counted": sorted(r.party.name for r in counted(ProceedingParty.objects.select_related("party"))),
            "claims": sorted((c.local_id, role[c.advanced_by_id]) for c in ClaimIssue.objects.all()),
            "filed by": [role[v.author_id] for v in PleadingVersion.objects.all()],
            "claim sides": [[p["name"] for p in claim_sides(c)["advanced_by"]["covered"]]
                            for c in ClaimIssue.objects.order_by("local_id")],
        }


def same(pair):
    pair.sync()
    pair.sync()
    found = held(pair, pair.hub)
    assert found == held(pair, pair.desk) and not pending(pair)
    return found


@pytest.mark.parametrize("undone", ["desk", "hub"])
@pytest.mark.parametrize("merged", ["desk", "hub", "before"])
def test_the_kept_person_has_the_role_once_and_nothing_is_lost(story, merged, undone):
    before = held(story, story.hub)["roles"][0][1]
    if merged == "before":  # both had it already, and then they were merged
        with story.on(story.hub):
            add_role(KEPT, "A2")
        story.sync()
        do_merge(story, story.desk)
    else:
        one = getattr(story, merged)
        do_merge(story, one)
        with story.on(story.desk if one is story.hub else story.hub):
            add_role(KEPT, "A2")
    found = same(story)
    own = dict(found["roles"])[KEPT]
    assert found["roles"] == [(DOUBLE, before), (KEPT, own)] and found["counted"] == [KEPT]
    assert found["claims"] == [("A1", before), ("A2", own)] and found["filed by"] == [before]
    assert found["claim sides"] == [[KEPT], [KEPT]]
    undo(story, getattr(story, undone))
    after = same(story)
    assert after["roles"] == found["roles"] and after["counted"] == [DOUBLE, KEPT]
    assert after["claims"] == found["claims"] and after["claim sides"] == [[DOUBLE], [KEPT]]


@pytest.mark.parametrize("merged, undone", [("desk", "hub"), ("hub", "desk"), ("desk", "desk")])
def test_with_no_role_of_its_own_the_kept_person_takes_the_role(story, merged, undone):
    before = held(story, story.hub)
    do_merge(story, getattr(story, merged))
    found = same(story)
    assert found["roles"] == [(KEPT, before["roles"][0][1])] and found["counted"] == [KEPT]
    undo(story, getattr(story, undone))
    assert same(story) == before


def test_merged_on_both_copies(story):
    do_merge(story, story.desk)
    do_merge(story, story.hub)
    assert same(story)["counted"] == [KEPT]
