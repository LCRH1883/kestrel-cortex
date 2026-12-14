"""Where a review of a found name applies: one case only, the same text only, today's people only (M3, increment 3).

Invented names and documents only.
"""

from uuid import uuid4

from rest_framework.test import APIClient

from caseorg_core.cases import merge as merging
from caseorg_core.cases.models import Proceeding, ProceedingParty
from caseorg_core.documents.models import UseGrant
from caseorg_core.extraction.jobs import queue_extraction, run_extraction
from caseorg_core.extraction.tests import client, user, ingest, process  # noqa: F401

from .document_models import DocumentJobItem
from .mention_models import MentionDecision, MentionRow
from .services import mention_reviews
from .test_mention_jobs import NOTES, finish, people, scan  # noqa: F401
from .test_mention_review import D, by_key, decide, listed, rows, scanned


def scan_in(client, code, version):
    """A scan of ``version`` started in case ``code`` (``scan`` always starts in C1)."""
    response = client.post(f"/api/proceedings/{code}/intelligence/jobs", {
        "request_id": str(uuid4()), "operation": "mentions",
        "sources": [{"label": version.evidence_item.label, "version": version.number}]}, format="json")
    assert response.status_code == 202, response.content
    pk = response.json()["id"]
    items = DocumentJobItem.objects.filter(job_id=pk)
    finish(items)
    return f"/api/proceedings/{code}/intelligence/jobs/{pk}", items.get()


def reread(client, version):
    run = queue_extraction(version)
    run_extraction(run.pk)
    url, items = scan(client, version)
    finish(items)
    return url, items.get()


def test_a_decision_in_another_case_never_shows_here(user, client, people):
    alex, jordan, _ = people
    version = ingest(user, NOTES, "shared notes.md")
    process(version)
    other = Proceeding.objects.get(code="C2")
    UseGrant.objects.create(acquisition=version.evidence_item.acquisitions.get(), proceeding=other,
                            status=UseGrant.Status.APPROVED)
    for person in (alex, jordan):
        ProceedingParty.objects.create(proceeding=other, party=person, role=ProceedingParty.Role.WITNESS)
    there, far = scan_in(client, "C2", version)
    [kim_there] = rows(far, "Kim")
    linked = client.post(f"{there}/mentions/{kim_there.pk}/review", {"action": "link", "party": alex.id},
                         format="json")
    assert linked.status_code == 200, linked.content
    [decided] = listed(client, there, status="decided")
    assert decided["id"] == kim_there.pk and decided["decision"]["person"]["id"] == alex.id
    shared = mention_reviews.group_key(kim_there, (alex.id, jordan.id))
    assert by_key(client, there)[shared]["pending"] == 0

    here, near = scan_in(client, "C1", version)
    [kim] = rows(near, "Kim")
    assert kim.item.run_id == kim_there.item.run_id and kim.fingerprint == kim_there.fingerprint  # same reading
    assert listed(client, here, status="decided") == []
    everything = listed(client, here, status="all")
    assert everything and all(r["seen_before"] is False and r["decision"] is None and r["open"] is None
                              for r in everything)
    assert {r["id"]: r["status"] for r in everything}[kim.pk] == "pending"
    groups = by_key(client, here)
    assert (groups[shared]["total"], groups[shared]["pending"]) == (1, 1)
    assert all(g["pending"] == g["total"] for key, g in groups.items() if key != "u")
    assert MentionDecision.objects.filter(proceeding__code="C1").count() == 0


def _carried_kim(client, version):
    url, item = reread(client, version)
    [kim] = rows(item, "Kim")
    return url, kim, {r["id"]: r for r in listed(client, url, status="all")}[kim.pk]


def test_earlier_text_is_never_substituted(user, client, people):
    alex, _, _ = people
    version, _, item = scanned(user, client, "substituted notes.md")
    [first] = rows(item, "Kim")
    decision = decide(first, user, D.LINKED, party=alex)
    MentionDecision.objects.filter(pk=decision.pk).update(provenance={**decision.provenance, "source_key": "0" * 64})
    url, kim, shown = _carried_kim(client, version)
    assert kim.source_key == first.source_key != "0" * 64
    assert (shown["status"], shown["decision"], shown["seen_before"]) == ("pending", None, True)
    assert kim.pk in {r["id"] for r in listed(client, url)}

    # A decision without a source key is never carried, not even to a row that has none either.
    MentionDecision.objects.filter(pk=decision.pk).update(provenance={**decision.provenance, "source_key": ""})
    MentionRow.objects.filter(pk=kim.pk).update(source_key="")
    shown = {r["id"]: r for r in listed(client, url, status="all")}[kim.pk]
    assert (shown["status"], shown["decision"], shown["seen_before"]) == ("pending", None, True)
    # With the true source key on both sides the same decision does carry, so only the key kept it out above.
    MentionDecision.objects.filter(pk=decision.pk).update(provenance=decision.provenance)
    MentionRow.objects.filter(pk=kim.pk).update(source_key=first.source_key)
    [carried] = listed(client, url, status="decided")
    assert carried["id"] == kim.pk and carried["decision"]["id"] == decision.pk


def test_a_merge_offers_only_the_kept_person(user, client, people):
    alex, jordan, _ = people
    _, url, item = scanned(user, client, "merge notes.md")
    [kim] = rows(item, "Kim")
    merging.merge(merged=jordan, kept=alex, user=user)
    shown = {r["id"]: r for r in listed(client, url, status="all")}[kim.pk]
    assert [p["id"] for p in shown["candidates"]] == [alex.id]
    assert shown["group"] == f"p{alex.id}" and shown["excluded"] == [] and shown["status"] == "pending"
    assert MentionRow.objects.get(pk=kim.pk).candidates == [alex.id, jordan.id]  # the found row is never edited
    assert f"p{jordan.id}" not in by_key(client, url)


def test_a_person_who_left_the_case_is_excluded_not_offered(user, client, people):
    alex, jordan, _ = people
    _, url, item = scanned(user, client, "departure notes.md")
    [kim] = rows(item, "Kim")
    ProceedingParty.objects.filter(proceeding__code="C1", party=jordan).delete()
    shown = {r["id"]: r for r in listed(client, url, status="all")}[kim.pk]
    assert shown["candidates"] == [{"id": alex.id, "name": "Alex Kim"}]
    assert shown["excluded"] == [{"id": jordan.id, "name": "Jordan Kim"}]
    assert shown["group"] == f"p{alex.id}" and shown["status"] == "pending"
    for row in listed(client, url, status="all", kind="name"):
        if row["written"] == "Jordan Kim":
            assert (row["status"], row["group"], row["candidates"]) == ("excluded", "x", [])


def test_a_link_to_a_merged_person_carries_to_the_kept_one(user, client, people):
    alex, jordan, _ = people
    version, _, item = scanned(user, client, "carried merge notes.md")
    linked = decide(rows(item, "Kim")[0], user, D.LINKED, party=jordan)
    merging.merge(merged=jordan, kept=alex, user=user)
    url, kim, shown = _carried_kim(client, version)
    assert kim.item.run_id != item.run_id
    assert shown["status"] == "decided" and shown["decision"]["id"] == linked.pk
    assert shown["decision"]["person"]["id"] == jordan.id  # the record keeps whom it named
    assert [p["id"] for p in shown["candidates"]] == [alex.id] and shown["group"] == f"p{alex.id}"
    assert kim.pk not in {r["id"] for r in listed(client, url)}


def test_anonymous_callers_are_refused_without_names(user, client, people):
    _, url, item = scanned(user, client, "anonymous notes.md")
    [kim] = rows(item, "Kim")
    alex = people[0]
    anonymous = APIClient()
    reads = ["/api/proceedings/C1/intelligence/name-rejections", f"{url}/mentions", f"{url}/mentions/groups",
             f"{url}/mentions/next"]
    writes = [(f"{url}/mentions/{kim.pk}/review", {"action": "link", "party": alex.id}),
              (f"{url}/mentions/bulk", {"ids": [kim.pk], "action": "link", "party": alex.id}),
              (f"{url}/name-rejections/withdraw", {"row": kim.pk, "party": alex.id})]
    responses = [anonymous.get(path, {"status": "all"}) for path in reads]
    responses += [anonymous.post(path, body, format="json") for path, body in writes]
    for response in responses:
        assert response.status_code in (401, 403), (response.request["PATH_INFO"], response.status_code)
        assert b"Kim" not in response.content
    assert not MentionDecision.objects.exists()
