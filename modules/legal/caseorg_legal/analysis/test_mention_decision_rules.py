"""Rules a mention decision follows: who was offered, names ruled out, carried reviews, new people and bulk order.

Invented names and documents only.
"""

from caseorg_core.cases import case_people, name_rejections
from caseorg_core.cases.models import NameRejection, NameRejectionWithdrawal, Party, PartyIdentifier, Proceeding
from caseorg_core.extraction import jobs as extraction
from caseorg_core.extraction.tests import client, user, ingest, process  # noqa: F401
from caseorg_core.sync.identity import uuid_for
from caseorg_legal.people.models import CaseRole

from .mention_models import MentionDecision, MentionRow
from .services import mention_reviews as reviews
from .services.mention_decisions import CREATED_NOTE
from .test_mention_decisions import KIMS, counts, mention, post, scanned, uuids, view
from .test_mention_jobs import finish, people, scan  # noqa: F401


def listed(client, url):
    response = client.get(f"{url}/mentions", {"status": "all"})
    assert response.status_code == 200, response.content
    return {r["id"]: r for r in response.json()["rows"]}


def test_provenance_keeps_who_was_found_apart_from_who_was_offered(user, client, people):
    alex, jordan, _ = people
    _, url, item = scanned(user, client, "offered.md")
    name_rejections.reject(proceeding=Proceeding.objects.get(code="C1"), party_id=alex.id, value="Kim", user=user)
    kim = mention(item, "Kim")
    assert kim.candidates == [alex.id, jordan.id] and view(kim).offered == (jordan.id,)
    response = post(client, url, kim, action="none_of_them")
    assert response.status_code == 200, response.content
    p = MentionDecision.objects.get().provenance
    assert p["candidates"] == uuids(alex, jordan) and p["offered"] == uuids(jordan) and p["rejections"] == []


def test_a_link_can_rule_out_the_other_people_offered(user, client, people):
    alex, jordan, _ = people
    _, url, item = scanned(user, client, "link and rule out.md", KIMS)
    first, second, third = (mention(item, "Kim", n=n) for n in range(3))
    before = counts()
    response = post(client, url, first, action="link", party=alex.id, never_match=[jordan.id])
    assert response.status_code == 200, response.content
    assert response.json()["rejected"] == [jordan.id] and response.json()["decision"]["person"]["id"] == alex.id
    decision = MentionDecision.objects.get()
    assert (decision.outcome, decision.party_id) == ("linked", alex.id)
    rejection = NameRejection.objects.get()
    assert (rejection.party_id, rejection.term, rejection.origin) == (jordan.id, "kim", NameRejection.Origin.DOCUMENT)
    assert decision.provenance["rejections"] == [str(uuid_for(rejection))]
    assert decision.provenance["offered"] == uuids(alex, jordan)
    assert counts()[:4] == before[:4], "no person, identifier, role or merge is written"
    assert [view(r).offered for r in (second, third)] == [(alex.id,), (alex.id,)]
    assert [view(r).status for r in (second, third)] == ["pending", "pending"]


def test_ruling_out_everyone_offered_moves_the_name_out_of_the_people_groups(user, client, people):
    alex, jordan, _ = people
    _, url, item = scanned(user, client, "nobody.md", KIMS)
    first, second = mention(item, "Kim"), mention(item, "Kim", n=1)
    assert {listed(client, url)[r.pk]["group"] for r in (first, second)} != {"x"}
    response = post(client, url, first, action="none_of_them", never_match=[alex.id, jordan.id])
    assert response.status_code == 200, response.content
    assert sorted(response.json()["rejected"]) == sorted([alex.id, jordan.id])
    assert NameRejection.objects.count() == 2
    rows = listed(client, url)
    assert rows[first.pk]["group"] == "x" and rows[first.pk]["status"] == "decided"
    assert rows[second.pk]["group"] == "x" and rows[second.pk]["status"] == "excluded"
    groups = {g["key"]: g for g in client.get(f"{url}/mentions/groups").json()["groups"]}
    assert groups["x"]["total"] == 3 and not [k for k in groups if k[0] in "ps"]


def test_withdrawing_a_pair_never_ruled_out_changes_nothing(user, client, people):
    alex, jordan, _ = people
    _, url, item = scanned(user, client, "never ruled out.md")
    kept = name_rejections.reject(proceeding=item.job.proceeding, party_id=jordan.id, value="Kim", user=user)
    before = [NameRejection.objects.count(), NameRejectionWithdrawal.objects.count()]
    response = client.post(f"{url}/name-rejections/withdraw", {"row": mention(item, "Kim").pk, "party": alex.id},
                           format="json")
    assert response.status_code == 200, response.content
    assert response.json() == {"person": alex.id, "rejected": False, "withdrawn": 0}
    assert [NameRejection.objects.count(), NameRejectionWithdrawal.objects.count()] == before
    assert not kept.withdrawals.exists()


def test_a_review_carried_from_an_earlier_reading_is_not_decided_twice(user, client, people):
    alex, _, _ = people
    version, url, item = scanned(user, client, "carried twice.md")
    assert post(client, url, mention(item, "Alex Kim"), action="link", party=alex.id).status_code == 200
    assert post(client, url, mention(item, "03/04/2025", "date"), action="keep_readings").status_code == 200
    run = extraction.queue_extraction(version)
    extraction.run_extraction(run.pk)
    new_url, items = scan(client, version)
    finish(items)
    newer = items.get()
    assert newer.run_id == run.pk != item.run_id
    alex_kim, date = mention(newer, "Alex Kim"), mention(newer, "03/04/2025", "date")
    assert view(alex_kim).status == "decided" and view(alex_kim).decision.anchor.run_id == item.run_id
    assert view(date).status == "open" and view(date).opened.anchor.run_id == item.run_id
    before = MentionDecision.objects.count()
    refused = post(client, new_url, alex_kim, action="not_person")
    assert refused.status_code == 409 and refused.json()["code"] == "reference_changed"
    assert post(client, new_url, date, action="keep_readings").status_code == 409
    assert MentionDecision.objects.count() == before == 2


def test_a_new_person_is_recorded_as_mentioned_under_the_written_name(user, client, people):
    version = ingest(user, b"Alex   Kim called.\n", "spaced.md")
    process(version)
    url, items = scan(client, version)
    finish(items)
    row = MentionRow.objects.get(item=items.get(), kind="name")
    assert row.written == "Alex   Kim"
    before = counts()
    response = post(client, url, row, action="create")
    assert response.status_code == 200, response.content
    person = Party.objects.order_by("-pk").first()
    assert person.name == "Alex Kim" and person.kind == Party.Kind.PERSON
    here = Proceeding.objects.get(code="C1")
    assert case_people.is_member(here, person.pk)
    role = CaseRole.objects.get(proceeding=here, party=person)
    assert (role.role, role.status, role.note) == (CaseRole.Role.MENTIONED, CaseRole.Status.PROPOSED, CREATED_NOTE)
    assert not PartyIdentifier.objects.filter(party=person).exists() and counts()[1] == before[1]
    assert MentionDecision.objects.get().party_id == person.pk


def test_bulk_points_at_the_next_row_still_to_decide(user, client, people):
    _, jordan, _ = people
    _, url, item = scanned(user, client, "bulk next.md")
    twin = mention(item, "Jordan Kim")
    after = list(MentionRow.objects.filter(item=item, pk__gt=twin.pk).exclude(kind="unread").order_by("pk"))
    assert len(after) >= 2
    action = {"name": "not_person", "date": "not_date"}[after[0].kind]
    assert post(client, url, after[0], action=action).status_code == 200
    assert view(after[1]).status in reviews.PENDING
    response = client.post(f"{url}/mentions/bulk", {"ids": [twin.pk], "action": "link", "party": jordan.id},
                           format="json")
    assert response.status_code == 200, response.content
    assert response.json() == {"decided": 1, "next": after[1].pk}
