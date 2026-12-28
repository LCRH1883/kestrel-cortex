"""Which facts local AI may read, on a pleading whose paragraphs were found by reading its file. Nothing is replaced."""

import pytest

from caseorg_core.cases.models import ClaimIssue
from caseorg_core.citations import services as citations
from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_core.review.models import Restriction
from caseorg_legal.arguments import services as arguments
from caseorg_legal.arguments.models import EvidenceUse
from caseorg_legal.register.models import ParagraphAnchor, ParagraphClaimLink
from caseorg_legal.register.tests import _make_evidence, api_client, api_user, two_proceedings  # noqa: F401

from .models import ElementProposition, FactualProposition
from .services import link_combination
from .services.evidence_matching import find_evidence
from .services.link_semantic_matching import permitted_target
from .services.link_targets import read_claim_targets

PAGE = """Part 1: STATEMENT OF FACTS
1. The Plaintiff lives at 1168 Example Street, Vancouver.
2. The Defendant agreed to finish the repairs by
14 March 2024. The Plaintiff paid the deposit.
"""
OWN_WORDS = "The Defendant promised to finish everything."
FACT = "The Defendant agreed to finish the repairs by 14 March 2024."


@pytest.fixture
def pleaded(api_client, api_user, two_proceedings):  # noqa: F811
    case, _other, party, *_rest = two_proceedings
    _item, version = _make_evidence(api_user, case, "EV-9101", "Notice of Civil Claim")
    run = ExtractionRun.objects.create(version=version, generation=1, profile="pdf-v1", status=ExtractionRun.Status.READY)
    block = SourceBlock.objects.create(run=run, page=1, order=1, text=PAGE, search_text=PAGE.lower(), origin="embedded")
    family = api_client.post(f"/api/proceedings/{case.code}/documents", {
        "doc_type_code": "nocc", "display_label": "NOCC", "party_id": party.id, "evidence_label": "EV-9101",
        "meaningful_date": "2024-05-01", "date_kind": "filed", "status": "active",
    }, format="json").json()
    url = f"/api/proceedings/{case.code}/documents/{family['id']}/versions/{family['versions'][0]['id']}/paragraphs/detect"
    assert api_client.post(url).status_code == 201
    paragraph = ParagraphAnchor.objects.get(family_version__family_id=family["id"], label="2")
    assert paragraph.anchor_id is None and "\n" in paragraph.text
    claim = ClaimIssue.objects.create(proceeding=case, local_id="A900", title="Repairs")
    fact = FactualProposition.objects.create(proceeding=case, local_id="P900", text=FACT, created_by=api_user)
    ElementProposition.objects.create(claim=claim, proposition=fact, created_by=api_user)
    ParagraphClaimLink.objects.create(paragraph=paragraph, claim=claim, created_by=api_user)

    def permitted():
        target = read_claim_targets(case, for_matching=True, claim_local_id="A900", proposition_local_id="P900")
        return permitted_target(api_user, case, target["propositions"][0])

    pleading = paragraph.family_version.document_version.evidence_item  # the court copy
    return {"block": block, "pleading": pleading, "case": case, "user": api_user, "fact": fact, "permitted": permitted}


@pytest.mark.django_db
def test_local_ai_may_read_a_fact_quoted_from_a_pleading_that_was_read_automatically(pleaded):
    assert pleaded["permitted"]() == FACT


@pytest.mark.django_db
def test_local_ai_may_read_a_fact_in_the_persons_own_words(pleaded):
    pleaded["fact"].text = OWN_WORDS
    pleaded["fact"].save()
    assert pleaded["permitted"]() == OWN_WORDS
    ParagraphClaimLink.objects.all().delete()
    assert pleaded["permitted"]() == OWN_WORDS
    pleaded["fact"].text = "x" * 1001
    pleaded["fact"].save()
    assert pleaded["permitted"]() is None


@pytest.mark.django_db
def test_a_restricted_pleading_keeps_its_facts_too(pleaded):
    Restriction.objects.create(
        item=pleaded["pleading"], category=Restriction.Category.PRIVATE, created_by=pleaded["user"])
    target = read_claim_targets(pleaded["case"], for_matching=True, claim_local_id="A900", proposition_local_id="P900")
    assert permitted_target(pleaded["user"], pleaded["case"], target["propositions"][0]) is None
    own = {**target["propositions"][0], "text": OWN_WORDS}
    assert permitted_target(pleaded["user"], pleaded["case"], own) is None


@pytest.mark.django_db
def test_own_words_about_a_restricted_passage_are_not_read(pleaded):
    fact, user, case = pleaded["fact"], pleaded["user"], pleaded["case"]
    ParagraphClaimLink.objects.all().delete()
    fact.text = OWN_WORDS
    fact.save()
    version = pleaded["block"].run.version
    anchor = citations.create_text_anchor(version=version, user=user, segments=[citations.Segment(page=1, start=0, end=6)])
    arguments.create_use(proceeding=case, user=user, proposition=fact, anchor=anchor,
                         direction=EvidenceUse.Direction.CONTEXT, explanation="")
    assert pleaded["permitted"]() == OWN_WORDS
    Restriction.objects.create(item=version.evidence_item, category=Restriction.Category.PRIVATE, created_by=user)
    assert pleaded["permitted"]() is None


@pytest.mark.django_db
def test_a_fact_taken_from_a_passage_may_be_read_while_the_passage_may(pleaded):
    fact, user, case = pleaded["fact"], pleaded["user"], pleaded["case"]
    words = "The Plaintiff paid the deposit."
    ParagraphClaimLink.objects.all().delete()
    fact.text = words
    fact.save()
    start = PAGE.index(words)
    anchor = citations.create_text_anchor(
        version=pleaded["block"].run.version, user=user, segments=[citations.Segment(page=1, start=start, end=start + len(words))],
    )
    arguments.create_use(proceeding=case, user=user, proposition=fact, anchor=anchor,
                         direction=EvidenceUse.Direction.CONTEXT, explanation="")
    assert pleaded["permitted"]() == words
    Restriction.objects.create(
        item=anchor.version.evidence_item, category=Restriction.Category.PRIVATE, created_by=user)
    assert pleaded["permitted"]() is None


@pytest.mark.django_db
def test_the_search_says_when_the_ai_cannot_read_a_fact(pleaded, monkeypatch):
    def search():
        return find_evidence(pleaded["user"], pleaded["case"], claim_local_id="A900", proposition_local_id="P900")

    assert "fact_not_read" not in search()  # the AI is off
    monkeypatch.setattr(link_combination, "enabled", lambda text: True)
    assert "fact_not_read" not in search()
    pleaded["fact"].text = OWN_WORDS
    pleaded["fact"].save()
    assert "fact_not_read" not in search()
    Restriction.objects.create(
        item=pleaded["pleading"], category=Restriction.Category.PRIVATE, created_by=pleaded["user"])
    assert search()["fact_not_read"]
