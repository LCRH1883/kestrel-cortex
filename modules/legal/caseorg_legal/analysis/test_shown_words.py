"""Suggestions, Find evidence and AI answers show a transcript's lines without the file's line numbers. What is stored,
compared, fingerprinted or read by a check keeps the quotation as it is."""

import json

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext

from caseorg_core.ai import api as ai_api
from caseorg_core.ai.models import AiQuestion, Proposal, Snippet
from caseorg_core.ai.services import proposals, snippets
from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.citations.models import Anchor
from caseorg_core.citations.services import Segment, create_text_anchor
from caseorg_core.citations.testing import make_source
from caseorg_core.documents.models import Acquisition
from caseorg_core.extraction.models import SourceBlock
from caseorg_core.review.models import Restriction
from caseorg_core.transcripts import places, shown_words
from caseorg_core.transcripts.models import TranscriptLine
from caseorg_core.transcripts.test_transcripts import T, client, three, user  # noqa: F401 (fixtures)
from caseorg_legal.arguments import evidence_link_proposals as links

from .models import ElementProposition, FactualProposition, LinkBasis
from .services import suggestions

pytestmark = pytest.mark.django_db
C1 = "/api/proceedings/C1"


@pytest.fixture
def case(client, three):  # noqa: F811
    p, who = Proceeding.objects.get(code="C1"), get_user_model().objects.get(username="tester")
    made = client.post(f"{T}/{three['id']}/anchor", {"range": "45:4–45:5"}, format="json").json()
    anchor = Anchor.objects.select_related("version").get(id=made["anchor_id"])
    claim = ClaimIssue.objects.create(proceeding=p, local_id="TZ1", title="Late delivery (test)")
    fact = FactualProposition.objects.create(proceeding=p, local_id="P91", text="Delivery was promised within the week.",
                                             created_by=who)
    ElementProposition.objects.create(claim=claim, proposition=fact, created_by=who)
    return {"p": p, "user": who, "anchor": anchor, "fact": fact, "file": three["evidence_label"],
            "words": places.shown(anchor), "copy": Acquisition.objects.get(evidence_item=anchor.version.evidence_item)}


def raw(model, pk, column):
    """The column as the database holds it."""
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT {column}::text FROM {model._meta.db_table} WHERE id = %s", [pk])
        return cursor.fetchone()[0]


def question(case, n=1, status=AiQuestion.Status.OK):
    """An answer with one source found by a search (a part of a page, no passage) and one saved passage."""
    anchor = case["anchor"]
    block = SourceBlock.objects.get(id=anchor.segments[0]["block_id"])
    start = block.text.index(anchor.quote)
    base = {"label": case["file"], "version": 1, "page": block.page or block.page_hint, "cited": True, "sources_complete": True}
    return AiQuestion.objects.create(
        proceeding=case["p"], user=case["user"], question=f"When? {n}", answer="Within the week.", status=status,
        citations=[{**base, "anchor_id": None, "quote": block.text[start:start + len(anchor.quote)]},
                   {**base, "anchor_id": anchor.id, "quote": anchor.quote}])


def test_the_four_question_calls_show_the_words_and_leave_the_saved_citations(client, case, monkeypatch):  # noqa: F811
    q = question(case)
    before = raw(AiQuestion, q.id, "citations")
    assert "words" not in before and case["anchor"].quote != case["words"]
    monkeypatch.setattr(ai_api.provider_service, "enqueue_question", lambda *a, **k: AiQuestion.objects.get(id=q.id))

    def stop():
        AiQuestion.objects.filter(id=q.id).update(status=AiQuestion.Status.QUEUED)
        return client.post(f"{C1}/ai/questions/{q.id}/cancel").json()

    for call in (lambda: client.get(f"{C1}/ai/questions").json()[0],
                 lambda: client.post(f"{C1}/ai/questions", {"question": "When?"}, format="json").json(),
                 lambda: client.get(f"{C1}/ai/questions/{q.id}").json(), stop):
        cited = call()["citations"]
        assert [(c["quote"], c["words"]) for c in cited] == [(case["anchor"].quote, case["words"])] * 2
        assert raw(AiQuestion, q.id, "citations") == before


def test_many_answers_take_a_fixed_number_of_queries(client, case):  # noqa: F811
    def asked(rows):
        with CaptureQueriesContext(connection) as seen:
            body = client.get(f"{C1}/ai/questions").json()
        assert len(body) == rows and all(c["words"] for q in body for c in q["citations"])
        return len(seen)

    question(case)
    asked(1)
    few = asked(1)
    for n in range(2, 6):
        question(case, n)
    assert asked(5) == few


def test_a_source_sealed_after_the_answer_gives_no_words(client, case):  # noqa: F811
    q = question(case)
    Restriction.objects.create(item=case["anchor"].version.evidence_item, category=Restriction.Category.SEALED,
                               created_by=case["user"])
    said = case["words"][4:30]
    for resp in (client.get(f"{C1}/ai/questions"), client.get(f"{C1}/ai/questions/{q.id}")):
        body = resp.json()[0] if isinstance(resp.json(), list) else resp.json()
        assert body["citations"] == [] and said not in resp.content.decode() and '"words"' not in resp.content.decode()


def test_a_part_of_a_passage_gets_only_its_own_words(case):
    anchor = case["anchor"]
    second = anchor.quote.split("\n", 1)[1]
    rows = {"citations": [{"anchor_id": anchor.id, "quote": second}, {"anchor_id": anchor.id, "quote": "Not in it."},
                          {"anchor_id": anchor.id, "quote": ""}, {"label": case["file"], "version": 9, "page": 45, "quote": second}]}
    given = rows["citations"]
    shown_words.fill(case["p"], [(rows, "citations")])
    assert rows["citations"][0]["words"] == case["words"].split("\n")[1] != second
    assert all("words" not in row for row in [*rows["citations"][1:], *given])


def test_a_waiting_link_shows_the_words_and_keeps_its_fingerprint(client, case):  # noqa: F811
    def propose():
        return links.propose_evidence_use(
            case["user"], case["p"], proposition_id=case["fact"].id, anchor_id=case["anchor"].id,
            acquisition_id=case["copy"].id, role="supports", title="Review evidence for this fact", claim_local_id="TZ1")

    proposal = propose()
    basis = LinkBasis.objects.get(proposal=proposal)
    marks = (basis.match_key, basis.input_digest, basis.target_digest)
    stored = [raw(Proposal, proposal.id, column) for column in ("citations", "payload")]

    def row():
        return next(r["item"] for r in client.get(f"{C1}/inbox/suggestions").json()["results"]
                    if r["key"] == f"proposal:{proposal.id}")

    one = client.get(f"{C1}/ai/proposals/{proposal.id}").json()
    for item in (row(), one, client.get(f"{C1}/ai/proposals").json()["proposals"][0]):
        assert (item["citations"][0]["quote"], item["citations"][0]["words"]) == (case["anchor"].quote, case["words"])
        assert item["accept_blocked"] == "" and "words" not in item["payload"]
    # The words may be read differently later. The link still waits as it was, and is not made a second time.
    TranscriptLine.objects.update(text="Read again.")
    assert row()["citations"][0]["words"] != case["words"] and row()["accept_blocked"] == ""
    assert links._input_digest(Anchor.objects.get(id=case["anchor"].id), basis.target_digest) == marks[1]
    assert propose().id == proposal.id and Proposal.objects.filter(kind="evidence_use").count() == 1
    basis.refresh_from_db()
    assert (basis.match_key, basis.input_digest, basis.target_digest) == marks
    assert [raw(Proposal, proposal.id, column) for column in ("citations", "payload")] == stored
    # What the checks read has no words.
    assert '"words"' not in json.dumps(proposals.list_proposals(case["user"], case["p"]), default=str)
    accepted = client.post(f"{C1}/ai/proposals/{proposal.id}/accept", {}, format="json")
    assert accepted.status_code == 200, accepted.content


def test_a_picked_passage_shows_the_words_in_the_inbox_only(client, case):  # noqa: F811
    s, _ = snippets.propose_snippet(case["user"], case["p"], anchor_ids=[case["anchor"].id], idempotency_key="k", run_id="r")
    row = next(r for r in client.get(f"{C1}/inbox/suggestions").json()["results"] if r["key"] == f"snippet:{s.id}")
    assert (row["item"]["verbatim_text"], row["item"]["words"]) == (case["anchor"].quote, case["words"])
    assert row["summary"] == " ".join(case["words"].split()) and " 5 " not in row["title"]
    assert Snippet.objects.get(id=s.id).verbatim_text == case["anchor"].quote
    assert "words" not in snippets.list_snippets(case["user"], case["p"])[0]


def test_find_evidence_and_a_suggestion_show_the_words(client, case):  # noqa: F811
    resp = client.post(f"{C1}/intelligence/find-evidence",
                       {"claim_local_id": "TZ1", "phrase": "delivered within"}, format="json")
    assert resp.status_code == 200, resp.content
    rows = [r for r in resp.json()["candidates"] if r["label"] == case["file"]]
    saved = Anchor.objects.in_bulk([r["anchor_id"] for r in rows])
    assert rows and all(r["quote"] == saved[r["anchor_id"]].quote and r["words"] == places.shown(saved[r["anchor_id"]])
                        for r in rows)
    s, _ = suggestions.propose(case["p"], case["user"], {
        "kind": "proposition", "payload": {"text": "Delivery was promised (test)."}, "rationale": "Made up.",
        "citations": [{"ref": f"anchor:{case['anchor'].id}", "role": "supports"}]}, origin="import", destination="ui")
    cited = client.get(f"{C1}/analysis/suggestions/{s.local_id}").json()["citations"][0]
    assert (cited["quote"], cited["words"]) == (case["anchor"].quote, case["words"])


def test_a_pdf_passage_has_no_words(case):
    _, version, _ = make_source(case["user"], case["p"], "EV-9911", [("   4   A made-up page.", "embedded")])
    pdf = create_text_anchor(version=version, segments=[Segment(page=1, start=0, end=22)], user=case["user"])
    rows = {"citations": [{"anchor_id": pdf.id, "quote": pdf.quote},
                          {"label": "EV-9911", "version": 1, "page": 1, "quote": pdf.quote}]}
    shown_words.fill(case["p"], [(rows, "citations")])
    assert all("words" not in row for row in rows["citations"])


def test_a_long_list_is_looked_up_together(client, case):  # noqa: F811
    cited = question(case).citations

    def asked(times):
        rows = {"citations": cited * times}
        with CaptureQueriesContext(connection) as seen:
            shown_words.fill(case["p"], [(rows, "citations")])
        assert len(rows["citations"]) == 2 * times and all(row["words"] for row in rows["citations"])
        return len(seen)

    assert asked(1) == asked(30) <= 8
