"""Scope and integrity guards on the mention decision write path (M3, increment 3). Invented names and documents only.

Every refusal here must save nothing: no decision, anchor, person, case role or name rejection.
"""

from caseorg_core import audit
from caseorg_core.cases import case_people, name_rejections
from caseorg_core.cases.models import NameRejection, Party, PartyIdentifier, ProceedingParty
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import UseGrant
from caseorg_core.extraction.jobs import queue_extraction, run_extraction
from caseorg_core.extraction.models import SourceBlock
from caseorg_core.extraction.tests import client, user, ingest, process  # noqa: F401
from caseorg_legal.people.models import CaseRole

from .document_models import DocumentJobItem
from .mention_models import MentionDecision, MentionRow
from .services import document_jobs as jobs
from .services import mention_decisions
from .test_mention_jobs import NOTES, finish, people, scan  # noqa: F401
from .test_mention_review import decide

OTHER = NOTES + b"\nA second copy of the notes.\n"
D = MentionDecision.Outcome


def scanned(user, client, name, data=NOTES):
    version = ingest(user, data, name)
    process(version)
    url, items = scan(client, version)
    finish(items)
    return version, url, items.get()


def mention(item, written, n=0):
    return (MentionRow.objects.filter(item=item, written=written).select_related(
        "item__version", "item__run", "item__job", "block").order_by("pk")[n])


def counts():
    return [m.objects.count() for m in (MentionDecision, Anchor, NameRejection, Party, PartyIdentifier,
                                        ProceedingParty, CaseRole)]


def review(client, url, row, **body):
    return client.post(f"{url}/mentions/{row.pk}/review", body, format="json")


def assert_conflict(response):
    assert response.status_code == 409, response.content
    assert response.json()["code"] == "reference_changed"


def test_rows_of_another_job_in_the_same_case_are_refused(user, client, people):
    _, jordan, _ = people
    _, url_a, a = scanned(user, client, "first notes.md")
    version_b, _, b = scanned(user, client, "second notes.md", OTHER)
    assert a.job_id != b.job_id
    row_a, row_b = mention(a, "Jordan Kim"), mention(b, "Jordan Kim")
    before = counts()
    assert review(client, url_a, row_b, action="not_person").status_code == 404
    bulk = client.post(f"{url_a}/mentions/bulk", {"ids": [row_a.pk, row_b.pk], "action": "link",
                                                  "party": jordan.id}, format="json")
    assert bulk.status_code == 400 and bulk.json() == {"detail": "Some of these are not names found by this scan."}
    withdrawn = client.post(f"{url_a}/name-rejections/withdraw", {"row": row_b.pk, "party": jordan.id},
                            format="json")
    assert withdrawn.status_code == 400 and withdrawn.json() == {"detail": "Choose a name found by this scan."}
    assert counts() == before
    UseGrant.objects.filter(proceeding__code="C1", acquisition__blob=version_b.blob).update(status="revoked")
    assert review(client, url_a, row_b, action="not_person").status_code == 404
    assert counts() == before
    assert review(client, url_a, row_a, action="not_person").status_code == 200  # job A itself is still usable


def test_a_source_no_longer_allowed_is_a_conflict_under_the_lock(user, client, people, monkeypatch):
    _, jordan, _ = people
    _, url, item = scanned(user, client, "allowed.md")
    row = mention(item, "Kim")
    name_rejections.reject(proceeding=item.job.proceeding, party_id=jordan.id, value="Kim", user=user)
    before = counts()
    monkeypatch.setattr(jobs, "allowed", lambda job, version: False)
    assert_conflict(review(client, url, mention(item, "Alex Kim"), action="not_person"))
    assert_conflict(client.post(f"{url}/name-rejections/withdraw", {"row": row.pk, "party": jordan.id},
                                format="json"))
    assert counts() == before
    assert NameRejection.objects.filter(withdrawals__isnull=True).count() == 1
    monkeypatch.undo()
    assert review(client, url, mention(item, "Alex Kim"), action="not_person").status_code == 200


def test_a_changed_source_hash_is_a_conflict(user, client, people):
    _, url, item = scanned(user, client, "hash.md")
    DocumentJobItem.objects.filter(pk=item.pk).update(source_hash="0" * 64)
    before = counts()
    assert_conflict(review(client, url, mention(item, "Alex Kim"), action="not_person"))
    assert counts() == before


def test_changed_block_text_is_a_conflict(user, client, people):
    _, url, item = scanned(user, client, "block.md")
    row = mention(item, "Alex Kim")
    text = row.block.text
    SourceBlock.objects.filter(pk=row.block_id).update(text=text[:row.start] + "Alex Kin" + text[row.end:])
    before = counts()
    assert_conflict(review(client, url, row, action="not_person"))
    assert counts() == before


def test_an_anchor_that_would_quote_other_text_is_a_conflict(user, client, people):
    _, url, item = scanned(user, client, "anchor.md")
    row = mention(item, "Alex Kim")
    assert row.block.text[row.end] == " "
    # The row still matches the block, but the anchor trims the trailing space, so it would quote other text.
    MentionRow.objects.filter(pk=row.pk).update(end=row.end + 1, written=row.written + " ")
    before = counts()
    assert_conflict(review(client, url, row, action="not_person"))
    assert counts() == before


def test_a_decision_made_first_by_someone_else_rolls_back_a_created_person(user, client, people, monkeypatch):
    _, url, item = scanned(user, client, "race.md")
    row = mention(item, "박서연")
    decide(row, user, D.NOT_PERSON)
    before = counts()
    monkeypatch.setattr(mention_decisions, "_check_choice", lambda row, view, choice: None)
    real, made = case_people.create_mentioned_person, []

    def spy(**kwargs):
        person, role = real(**kwargs)
        made.append(person.pk)
        return person, role

    monkeypatch.setattr(case_people, "create_mentioned_person", spy)
    assert_conflict(review(client, url, row, action="create"))
    assert len(made) == 1, "the person was created before the decision clashed"
    assert counts() == before and not Party.objects.filter(pk=made[0]).exists()
    assert not Party.objects.filter(name="박서연").exclude(pk=people[2].pk).exists()


def test_bulk_saves_nothing_when_the_second_activity_entry_fails(user, client, people, monkeypatch):
    _, jordan, _ = people
    _, url, item = scanned(user, client, "bulk log.md")
    ids = [mention(item, "Jordan Kim", n).pk for n in (0, 1)]
    real, calls = audit.record, []

    def flaky(*args, **kwargs):
        calls.append(args[1] if len(args) > 1 else "")
        return None if len(calls) == 2 else real(*args, **kwargs)

    before = counts()
    monkeypatch.setattr("caseorg_core.audit.record", flaky)
    response = client.post(f"{url}/mentions/bulk", {"ids": ids, "action": "link", "party": jordan.id},
                           format="json")
    assert response.status_code == 503, response.content
    assert calls == ["analysis.mentions_linked"] * 2
    assert counts() == before


def test_bulk_across_two_versions_and_after_one_is_read_again(user, client, people):
    alex, jordan, _ = people
    one, two = (ingest(user, data, name) for data, name in ((NOTES, "one.md"), (OTHER, "two.md")))
    for v in (one, two):
        process(v)
    url, items = scan(client, one, two)
    finish(items)
    first, second = items.all()
    assert {first.version_id, second.version_id} == {one.pk, two.pk}
    twins = [mention(i, "Jordan Kim", n).pk for i in (first, second) for n in (0, 1)]
    response = client.post(f"{url}/mentions/bulk", {"ids": twins, "action": "link", "party": jordan.id},
                           format="json")
    assert response.status_code == 200, response.content
    assert response.json()["decided"] == 4 and MentionDecision.objects.filter(party=jordan).count() == 4
    run = queue_extraction(second.version)
    run_extraction(run.pk)
    undecided = [mention(i, "Alex Kim").pk for i in (first, second)]
    before = counts()
    assert_conflict(client.post(f"{url}/mentions/bulk", {"ids": undecided, "action": "link", "party": alex.id},
                                format="json"))
    assert counts() == before
