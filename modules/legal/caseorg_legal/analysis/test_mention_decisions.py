"""Review decisions about names and dates found in documents (M3). Invented names and documents only."""

from uuid import UUID

from caseorg_core.audit.models import AuditEvent
from caseorg_core.cases import case_people, name_rejections
from caseorg_core.cases.models import NameRejection, Party, PartyIdentifier, PartyMerge, Proceeding, ProceedingParty
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import UseGrant
from caseorg_core.extraction import jobs as extraction
from caseorg_core.extraction.tests import client, user, ingest, process  # noqa: F401
from caseorg_core.sync.identity import uuid_for, uuid_for_pk

from .document_models import DocumentJobItem
from .mention_models import MentionDecision, MentionRow
from .services import document_jobs as jobs
from .services import mention_reviews as reviews
from .services import mention_scan
from .test_document_jobs import CSV, start
from .test_mention_jobs import NOTES, finish, found, member, people, scan  # noqa: F401

KIMS = b"Kim one.\n\nKim two.\n\nKim three on 4 March 2025.\n"
PROVENANCE = {"reading", "source_hash", "source_key", "rule", "engine", "written", "term", "start", "end",
              "candidates", "offered", "readings", "precision", "segment", "reviewer", "rejections"}
SECRETS = ("Kim", "박서연", "03/04", "March", "2025년")


def scanned(user, client, name, data=NOTES):
    version = ingest(user, data, name)
    process(version)
    url, items = scan(client, version)
    finish(items)
    return version, url, items.get()


def mention(item, written, kind="name", n=0):
    return MentionRow.objects.filter(item=item, kind=kind, written=written).order_by("pk")[n]


def post(client, url, row, **body):
    return client.post(f"{url}/mentions/{row.pk}/review", body, format="json")


def view(row):
    """The row as a reviewer sees it now, through the read-side core rather than the read API."""
    job = row.item.job
    fresh = reviews.job_rows(job).select_related("item").get(pk=row.pk)
    return reviews.seen(fresh, reviews.decisions_for([fresh]), reviews.people(job.proceeding))


def offered_now(item):
    return [view(r).offered for r in MentionRow.objects.filter(item=item, kind="name").order_by("pk")]


def uuids(*parties):
    return [str(uuid_for_pk(Party, p.pk)) for p in parties]


def counts():
    return [m.objects.count() for m in (Party, PartyIdentifier, ProceedingParty, PartyMerge, NameRejection, Anchor,
                                        MentionDecision)]


def assert_no_text(since):
    for event in AuditEvent.objects.filter(pk__gt=since):
        shown = str(event.detail) + event.target_label
        assert not any(s in shown for s in SECRETS), event.action


def last_event():
    return AuditEvent.objects.order_by("-pk").values_list("pk", flat=True).first() or 0


def test_every_action_stores_a_cited_decision_with_uuid_provenance(user, client, people):
    alex, jordan, seoyeon = people
    since = last_event()
    _, url, item = scanned(user, client, "decisions.md")
    asks = [(mention(item, "Alex Kim"), {"action": "link", "party": alex.id}, "linked", alex.id, ""),
            (mention(item, "박서연"), {"action": "none_of_them"}, "none_of_them", None, ""),
            (mention(item, "Jordan Kim", n=1), {"action": "not_person"}, "not_person", None, ""),
            (mention(item, "4 March 2025", "date"), {"action": "date_reading", "reading": "2025-03-04"},
             "date_reading", None, "2025-03-04"),
            (mention(item, "2025년 3월 4일", "date"), {"action": "not_date"}, "not_date", None, "")]
    for row, body, outcome, party, reading in asks:
        response = post(client, url, row, **body)
        assert response.status_code == 200, response.content
        out = response.json()
        decision = MentionDecision.objects.get(fingerprint=row.fingerprint)
        assert out["id"] == row.pk and out["status"] == "decided" and out["open"] is None and out["rejected"] == []
        assert out["decision"]["id"] == decision.pk and out["decision"]["outcome"] == outcome
        assert (decision.outcome, decision.party_id, decision.reading, decision.kind) == (outcome, party, reading,
                                                                                         row.kind)
        assert decision.anchor.quote == row.written and decision.anchor.run_id == item.run_id
        assert decision.locator == row.locator and decision.actor == user
        p = decision.provenance
        assert set(p) == PROVENANCE
        assert p["reading"] == str(uuid_for(item.run)) and p["source_hash"] == item.source_hash
        assert (p["source_key"], p["written"], p["term"], p["start"], p["end"]) == (
            row.source_key, row.written, row.term, row.start, row.end)
        assert p["rule"] == mention_scan.RULE and p["engine"] == mention_scan.ENGINE and p["rejections"] == []
        assert p["readings"] == row.readings and p["reviewer"] == "tester"
        for value in p["candidates"] + p["offered"]:
            assert isinstance(value, str) and UUID(value)
        expected = [str(uuid_for(Party.objects.get(pk=pid))) for pid in row.candidates]
        assert p["candidates"] == expected and p["offered"] == expected
        assert view(row).status == "decided"
    events = AuditEvent.objects.filter(target_id=str(item.job_id)).order_by("pk")
    assert [e.action for e in events][-5:] == [f"analysis.mentions_{a[2]}" for a in asks]
    assert set(events.last().detail) == {"decision", "version", "reading", "generation", "rule", "rejections"}
    assert_no_text(since)


def test_requests_that_do_not_fit_the_row_are_refused(user, client, people):
    alex, jordan, _ = people
    _, url, item = scanned(user, client, "refused.md")
    kim, jordan_kim, date = mention(item, "Kim"), mention(item, "Jordan Kim"), mention(item, "03/04/2025", "date")
    before = counts()
    for row, body in ((jordan_kim, {"action": "link", "party": alex.id}),  # not offered for this name
                      (jordan_kim, {"action": "date_reading", "reading": "2025-03-04"}),
                      (date, {"action": "link", "party": alex.id}),
                      (date, {"action": "date_reading", "reading": "2025-05-05"}),
                      (kim, {"action": "not_person", "never_match": [jordan.id]}),
                      (kim, {"action": "link", "party": alex.id, "never_match": [alex.id]}),
                      (jordan_kim, {"action": "none_of_them", "never_match": [alex.id]}),
                      (kim, {"action": "merge", "party": alex.id}), (kim, {})):
        assert post(client, url, row, **body).status_code == 400, body
    unread = MentionRow.objects.create(item=item, block=kim.block, locator="order:900", kind="unread",
                                       fingerprint="0" * 64, source_key="1" * 64)
    assert post(client, url, unread, action="not_person").status_code == 400
    assert counts() == before
    assert client.post(f"{url}/mentions/999999999/review", {"action": "not_person"}, format="json").status_code == 404
    other = url.replace("/C1/", "/C2/")
    assert client.post(f"{other}/mentions/{kim.pk}/review", {"action": "not_person"},
                       format="json").status_code == 404
    sheet = ingest(user, CSV, "not mentions.csv")
    statements, _ = start(client, sheet)
    assert client.post(f"{statements}/mentions/{kim.pk}/review", {"action": "not_person"},
                       format="json").status_code == 404


def test_two_people_sharing_a_surname_stay_distinct(user, client, people):
    alex, jordan, _ = people
    version, url, item = scanned(user, client, "surname.md")
    before = counts()
    assert post(client, url, mention(item, "Kim"), action="link", party=alex.id).status_code == 200
    assert view(mention(item, "Kim")).decision.party_id == alex.id
    assert [view(mention(item, "Jordan Kim", n=n)).offered for n in (0, 1)] == [(jordan.id,), (jordan.id,)]
    after = counts()
    assert after[:5] == before[:5], "no person, identifier, role, merge or rejection is written by a link"
    assert Party.objects.get(pk=jordan.pk).name == "Jordan Kim" and not PartyMerge.objects.exists()
    _, again = scan(client, version)
    finish(again)
    assert found(again.get())[0] == ("Kim", (alex.id, jordan.id))  # a link is no rule for other text


def test_a_rejected_alias_stays_out_of_retries_and_new_scans(user, client, people, monkeypatch):
    alex, jordan, _ = people
    monkeypatch.setattr(mention_scan, "SECTIONS", 1)
    since = last_event()
    version, url, first = scanned(user, client, "alias.md", KIMS)
    retried_url, retried = scan(client, version)
    jobs.execute(retried.get().pk)  # one section read before the rejection
    DocumentJobItem.objects.filter(pk=retried.get().pk).update(state="failed", reason=jobs.REASONS["processing_failed"])
    kim = mention(first, "Kim")
    response = post(client, url, kim, action="none_of_them", never_match=[jordan.id])
    assert response.status_code == 200 and response.json()["rejected"] == [jordan.id]
    rejection = NameRejection.objects.get()
    assert (rejection.party_id, rejection.origin) == (jordan.id, NameRejection.Origin.DOCUMENT)
    decision = MentionDecision.objects.get()
    assert decision.party_id is None and decision.provenance["rejections"] == [str(uuid_for(rejection))]
    # Who was shown is recorded as it was when deciding, before the rejection the same request made.
    assert decision.provenance["offered"] == decision.provenance["candidates"] == uuids(alex, jordan)
    assert client.post(retried_url + "/retry").status_code == 200
    finish(retried)
    assert found(retried.get()) == [("Kim", (alex.id, jordan.id)), ("Kim", (alex.id,)), ("Kim", (alex.id,))]
    assert offered_now(retried.get()) == [(alex.id,)] * 3
    _, fresh = scan(client, version)
    finish(fresh)
    assert found(fresh.get()) == [("Kim", (alex.id,))] * 3
    withdrawn = client.post(f"{url}/name-rejections/withdraw", {"row": kim.pk, "party": jordan.id}, format="json")
    assert withdrawn.status_code == 200 and withdrawn.json() == {"person": jordan.id, "rejected": False,
                                                                 "withdrawn": 1}
    _, later = scan(client, version)
    finish(later)
    assert found(later.get()) == [("Kim", (alex.id, jordan.id))] * 3
    date_row = mention(first, "4 March 2025", "date")
    before = counts()
    refused = client.post(f"{url}/name-rejections/withdraw", {"row": date_row.pk, "party": jordan.id}, format="json")
    assert refused.status_code == 400 and refused.json()["detail"] and counts() == before
    assert_no_text(since)


def test_an_ambiguous_date_keeps_its_wording_and_both_readings(user, client, people):
    _, url, item = scanned(user, client, "ambiguous.md")
    row = mention(item, "03/04/2025", "date")
    response = post(client, url, row, action="keep_readings")
    assert response.status_code == 200, response.content
    out = response.json()
    assert out["status"] == "open" and out["decision"] is None and out["open"]["outcome"] == "keep_readings"
    kept = MentionDecision.objects.get()
    assert kept.anchor.quote == "03/04/2025" and kept.reading == "" and kept.party_id is None
    assert kept.provenance["written"] == "03/04/2025" and kept.provenance["readings"] == ["2025-03-04", "2025-04-03"]
    assert post(client, url, row, action="keep_readings").status_code == 409
    chosen = post(client, url, row, action="date_reading", reading="2025-04-03")
    assert chosen.status_code == 200 and chosen.json()["status"] == "decided"
    assert chosen.json()["decision"]["reading"] == "2025-04-03" and chosen.json()["open"]["id"] == kept.pk
    assert post(client, url, row, action="date_reading", reading="2025-03-04").status_code == 409
    assert post(client, url, row, action="not_date").status_code == 409
    assert MentionDecision.objects.count() == 2


def test_changes_to_the_source_or_review_are_conflicts(user, client, people):
    alex, _, _ = people
    version, url, item = scanned(user, client, "conflicts.md")
    row = mention(item, "Alex Kim")
    assert post(client, url, row, action="link", party=alex.id).status_code == 200
    second = post(client, url, row, action="not_person")
    assert second.status_code == 409 and second.json()["code"] == "reference_changed"
    _, other_url, other = scanned(user, client, "rule.md", NOTES + b"\nAlex Kim again.\n")
    DocumentJobItem.objects.filter(pk=other.pk).update(rule="mentions-dictionary-v0")
    before = counts()
    assert post(client, other_url, mention(other, "Alex Kim"), action="not_person").status_code == 409
    _, new_url, newer = scanned(user, client, "reread.md", NOTES + b"\nAlex Kim later.\n")
    extraction.queue_extraction(newer.version)
    process(newer.version)
    assert post(client, new_url, mention(newer, "Alex Kim"), action="not_person").status_code == 409
    _, revoked_url, revoked = scanned(user, client, "revoked.md", NOTES + b"\nAlex Kim at last.\n")
    UseGrant.objects.filter(proceeding__code="C1", acquisition__blob=revoked.version.blob).update(status="revoked")
    assert post(client, revoked_url, mention(revoked, "Alex Kim"), action="not_person").status_code == 404
    assert counts() == before


def test_a_changed_carried_link_can_be_decided_again(user, client, people):
    alex, jordan, _ = people
    version, url, item = scanned(user, client, "carried.md")
    old = mention(item, "Kim")
    assert post(client, url, old, action="link", party=jordan.id).status_code == 200
    run = extraction.queue_extraction(version)
    extraction.run_extraction(run.pk)
    new_url, items = scan(client, version)
    finish(items)
    newer = items.get()
    assert newer.run_id == run.pk != item.run_id
    kim = mention(newer, "Kim")
    assert kim.source_key == old.source_key and view(kim).status == "decided"  # carried from the earlier reading
    name_rejections.reject(proceeding=Proceeding.objects.get(code="C1"), party_id=jordan.id, value="Kim", user=user)
    assert view(kim).status == "changed" and view(kim).offered == (alex.id,)
    assert post(client, url, old, action="not_person").status_code == 409  # the old reading is no longer current
    response = post(client, new_url, kim, action="link", party=alex.id)
    assert response.status_code == 200 and response.json()["status"] == "decided"
    assert view(kim).decision.party_id == alex.id and view(kim).decision.anchor.run_id == run.pk


def test_bulk_decides_only_names_that_offer_one_person(user, client, people):
    alex, jordan, _ = people
    _, url, item = scanned(user, client, "bulk.md")
    twins = [mention(item, "Jordan Kim", n=n).pk for n in (0, 1)]
    kim, alex_kim = mention(item, "Kim").pk, mention(item, "Alex Kim").pk
    date = mention(item, "03/04/2025", "date").pk
    before = counts()
    for body in ({"ids": twins + [kim], "action": "link", "party": jordan.id},
                 {"ids": twins + [date], "action": "link", "party": jordan.id},
                 {"ids": twins, "action": "link", "party": alex.id},
                 {"ids": twins + [999999999], "action": "link", "party": jordan.id},
                 {"ids": [], "action": "link", "party": jordan.id},
                 {"ids": list(range(1, 202)), "action": "link", "party": jordan.id},
                 {"ids": twins, "action": "not_person", "party": jordan.id}):
        assert client.post(f"{url}/mentions/bulk", body, format="json").status_code == 400, body
    assert counts() == before
    response = client.post(f"{url}/mentions/bulk", {"ids": twins, "action": "link", "party": jordan.id},
                           format="json")
    assert response.status_code == 200, response.content
    following = MentionRow.objects.filter(item=item, pk__gt=max(twins)).exclude(kind="unread").order_by("pk").first()
    assert response.json() == {"decided": 2, "next": following.pk if following else None}
    linked = MentionDecision.objects.filter(outcome="linked").order_by("pk")
    assert [d.party_id for d in linked] == [jordan.id] * 2 and len({d.anchor_id for d in linked}) == 2
    assert AuditEvent.objects.filter(target_id=str(item.job_id), action="analysis.mentions_linked").count() == 2
    again = client.post(f"{url}/mentions/bulk", {"ids": twins, "action": "link", "party": jordan.id}, format="json")
    assert again.json()["decided"] == 0 and MentionDecision.objects.count() == 2
    ruled = client.post(f"{url}/mentions/bulk", {"ids": [alex_kim], "action": "none_of_them", "party": alex.id},
                        format="json")
    assert ruled.json()["decided"] == 1
    assert MentionDecision.objects.get(fingerprint=mention(item, "Alex Kim").fingerprint).party_id is None


def test_a_new_person_is_created_only_on_request(user, client, people, monkeypatch):
    _, _, seoyeon = people
    _, url, item = scanned(user, client, "create.md")
    row = mention(item, "박서연")
    before = counts()
    monkeypatch.setattr(case_people, "_adder", [])
    refused = post(client, url, row, action="create")
    assert refused.status_code == 400 and refused.json()["detail"] and counts() == before
    monkeypatch.undo()
    response = post(client, url, row, action="create")
    assert response.status_code == 200, response.content
    person = Party.objects.order_by("-pk").first()
    assert person.pk != seoyeon.pk and person.name == "박서연"
    after = counts()
    assert after[0] == before[0] + 1 and after[1:5] == before[1:5]
    decision = MentionDecision.objects.get()
    assert (decision.outcome, decision.party_id) == ("created", person.pk)
    assert response.json()["decision"]["person"]["id"] == person.pk


def test_nothing_is_saved_when_the_activity_log_is_unavailable(user, client, people, monkeypatch):
    alex, jordan, _ = people
    version, url, item = scanned(user, client, "no log.md")
    before = counts()
    monkeypatch.setattr("caseorg_core.audit.record", lambda *args, **kwargs: None)
    for row, body in ((mention(item, "Kim"), {"action": "none_of_them", "never_match": [jordan.id]}),
                      (mention(item, "Kim"), {"action": "link", "party": alex.id}),
                      (mention(item, "박서연"), {"action": "create"}),
                      (mention(item, "03/04/2025", "date"), {"action": "keep_readings"})):
        assert post(client, url, row, **body).status_code == 503, body
        assert counts() == before
    bulk = {"ids": [mention(item, "Alex Kim").pk], "action": "link", "party": alex.id}
    assert client.post(f"{url}/mentions/bulk", bulk, format="json").status_code == 503
    monkeypatch.undo()
    name_rejections.reject(proceeding=item.job.proceeding, party_id=jordan.id, value="Kim", user=user)
    monkeypatch.setattr("caseorg_core.audit.record", lambda *args, **kwargs: None)
    withdrawn = client.post(f"{url}/name-rejections/withdraw", {"row": mention(item, "Kim").pk, "party": jordan.id},
                            format="json")
    assert withdrawn.status_code == 503 and NameRejection.objects.filter(withdrawals__isnull=True).count() == 1
    assert MentionDecision.objects.count() == 0
