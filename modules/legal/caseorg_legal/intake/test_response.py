"""Path B: suggestions from a pleading served on us, and a response (Form 2) built from recorded answers."""

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.cases.models import ClaimIssue, Party, PartyAddress, Position, Proceeding, ProceedingParty
from caseorg_core.drafts.models import WorkingDocument
from caseorg_core.extraction import pdf_marks
from caseorg_core.extraction.models import ExtractionRun, SourceBlock
from caseorg_core.sync.registry import unclassified
from caseorg_legal.register.models import (
    DocumentFamily,
    DocumentFamilyVersion,
    ParagraphAnchor,
    ParagraphClaimLink,
    ResponseMatch,
)
from caseorg_legal.register.tests import _make_evidence
from caseorg_legal.relief.models import ReliefResponse, ReliefSought

from . import pleading_text

BASE = "/api/proceedings/acme"

HEADING = """No. S-261234
Vancouver Registry
IN THE SUPREME COURT OF BRITISH COLUMBIA
BETWEEN
JANE SMITH
PLAINTIFF
AND
ACME HOLDINGS LTD. and ROBERT McDONALD
DEFENDANTS
NOTICE OF CIVIL CLAIM
"""
ENDORSEMENT = """Plaintiff's address for service: Smith Law LLP
1200 - 555 West Hastings Street
Vancouver, BC V6B 4N6
Fax number address for service (if any): none
E-mail address for service (if any): service@smithlaw.example
Place of trial: Vancouver
Date: 02/Nov/2026
Signature of
[ ] plaintiff [x] lawyer for plaintiff(s)
Priya Counsel
"""


@pytest.fixture
def user(db):
    return get_user_model().objects.create_user("tester", password="a-long-test-password")


@pytest.fixture
def api(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


@pytest.fixture
def served(db, api, user):
    """A case with a notice of civil claim filed by the other side, its file, and no parties yet."""
    proc = Proceeding.objects.create(label="Acme dispute", code="acme")
    _make_evidence(user, proc, "EV-7001", "Notice of civil claim as served")
    res = api.post(
        f"{BASE}/documents",
        {"doc_type_code": "nocc", "evidence_label": "EV-7001", "filed_by": "other", "meaningful_date": "2026-11-02"},
        format="json",
    )
    assert res.status_code == 201, res.json()
    return proc, DocumentFamily.objects.get(pk=res.json()["id"])


def test_parser_reads_heading_style_and_service():
    h = pleading_text.parse([(1, HEADING), (6, ENDORSEMENT)])
    assert (h.file_number, h.registry, h.court) == ("S-261234", "Vancouver", "Supreme Court of British Columbia")
    assert [(p.name, p.role) for p in h.parties] == [
        ("Jane Smith", "plaintiff"), ("Acme Holdings Ltd.", "defendant"), ("Robert McDonald", "defendant"),
    ]
    assert h.service[0].email == "service@smithlaw.example"
    assert pleading_text.split_address(h.service[0].lines)["postal_code"] == "V6B 4N6"
    assert [(x.name, x.firm) for x in h.lawyers] == [("Priya Counsel", "Smith Law LLP")]


@pytest.mark.parametrize(("role_label", "title", "role"), [
    ("Defendants by way of counterclaim", "Counterclaim", "defendant_cc"),
    ("Third Party", "Third Party Notice", "third_party"),
])
def test_additional_claim_caption_round_trip(role_label, title, role):
    caption = HEADING.split("NOTICE OF CIVIL CLAIM")[0]
    body = f"{caption}AND\nSYNTHETIC SUPPLIER\n{role_label}\n{title}\nFiled by the defendant\nDefendant"
    parties = pleading_text.parse([(1, body)]).parties
    assert [(p.name, p.role) for p in parties[3:]] == [("Synthetic Supplier", role)]


def test_parser_names_a_lawyer_only_when_the_box_is_ticked_or_a_name_is_given():
    unticked = "Signature of\n[ ] plaintiff [ ] lawyer for plaintiff(s)\n____________\n"
    assert pleading_text.parse([(1, HEADING), (6, unticked)]).lawyers == []
    named = "Lawyer for the defendants: SAM O'NEIL\nPlaintiff's address for service: 12 Oak Street\nVictoria, BC V8W 1A1\n"
    h = pleading_text.parse([(1, HEADING), (6, named)])
    assert [(x.name, x.firm) for x in h.lawyers] == [("Sam O'Neil", "")], "an address that isn't a firm gives no firm"


def _stored_pages(family, heading=HEADING, struck=None):
    version = family.versions.get().document_version
    run = ExtractionRun.objects.create(version=version, generation=1, profile="synthetic", status="ready")
    for number, text in [(1, heading), (6, ENDORSEMENT)]:
        marks = {"struck": (struck or []) if number == 1 else [], "underlined": []}
        SourceBlock.objects.create(run=run, order=number, page=number, block_type="page", origin="embedded",
                                   text=text, geometry={"marks": marks, "marks_version": pdf_marks.MARKS_VERSION})


def test_removed_name_is_not_offered_in_the_party_workflow(api, served):
    _, family = served
    old = "FORMER COMPANY LTD. and "
    start = HEADING.index("ACME HOLDINGS")
    _stored_pages(family, HEADING[:start] + old + HEADING[start:], [[start, start + len(old)]])
    body = api.get(f"{BASE}/pleadings/{family.id}/suggestions").json()
    assert "FORMER COMPANY" not in str(body["parties"]).upper()
    assert "ACME HOLDINGS" in str(body["parties"]).upper()


def test_lawyer_suggestion_compares_with_the_case(api, served):
    proc, family = served
    _stored_pages(family)
    smith = ProceedingParty.objects.create(proceeding=proc, party=Party.objects.create(name="Jane Smith"), role="plaintiff", side="opposing")
    url = f"{BASE}/pleadings/{family.id}/suggestions"

    row = api.get(url).json()["lawyers"][0]
    assert (row["name"], row["firm"], row["state"], row["party_id"], row["side"]) == ("Priya Counsel", "Smith Law LLP", "new", None, "opposing")
    assert row["acts_for"] == [{"id": smith.id, "name": "Jane Smith"}]

    # Recorded through the ordinary API, but not yet for Jane Smith: partly. Then for her too: in the case.
    priya = Party.objects.create(name="Priya Counsel", kind="person")
    firm = Party.objects.create(name="Smith Law LLP", kind="organization")
    made = api.post(f"{BASE}/case-roles", {"party_id": priya.id, "role": "lawyer"}, format="json").json()
    row = api.get(url).json()["lawyers"][0]
    assert (row["state"], row["party_id"], row["firm_id"], row["role_id"]) == ("partly", priya.id, firm.id, made["id"])
    api.patch(f"{BASE}/case-roles/{made['id']}", {"acts_for": [smith.id]}, format="json")
    assert api.get(url).json()["lawyers"][0]["state"] == "in_case"


def test_filed_by_is_stored_and_editable(api, served):
    proc, family = served
    assert family.filed_by == "other"
    assert api.patch(f"{BASE}/documents/{family.id}", {"filed_by": "nope"}, format="json").status_code == 400
    ours = ProceedingParty.objects.create(proceeding=proc, party=Party.objects.create(name="Me"), role="defendant", side="ours")
    res = api.patch(f"{BASE}/documents/{family.id}", {"party_id": ours.id}, format="json")
    assert res.status_code == 200 and res.json()["party"]["id"] == ours.id


def test_suggestions_compare_with_the_case(api, served):
    proc, family = served
    _stored_pages(family)
    acme = Party.objects.create(name="Acme Holdings Ltd.", kind="organization")
    ProceedingParty.objects.create(proceeding=proc, party=acme, role="defendant", side="ours")
    proc.registry = "Victoria"
    proc.save()

    body = api.get(f"{BASE}/pleadings/{family.id}/suggestions").json()
    court = {c["field"]: c["state"] for c in body["court"]}
    assert court == {"court": "empty", "registry": "differs", "court_file_number": "empty"}
    by_name = {p["name"]: p for p in body["parties"]}
    # Filed by the other side: its plaintiff is opposing, its defendants are ours.
    assert by_name["Jane Smith"]["side"] == "opposing" and by_name["Jane Smith"]["state"] == "new"
    assert by_name["Acme Holdings Ltd."]["state"] == "in_case"
    assert by_name["Robert McDonald"]["kind"] == "person" and by_name["Robert McDonald"]["side"] == "ours"
    assert body["service"][0]["address"]["city"] == "Vancouver"
    # Nothing was saved by asking.
    assert ProceedingParty.objects.filter(proceeding=proc).count() == 1
    assert not PartyAddress.objects.exists()


def test_suggestions_do_not_auto_link_party_from_another_case(api, served):
    proc, family = served
    _stored_pages(family)
    other = Proceeding.objects.create(label="Other case", code="other-case")
    other_party = Party.objects.create(name="Jane Smith", kind="person")
    ProceedingParty.objects.create(proceeding=other, party=other_party, role="plaintiff", side="opposing")
    body = api.get(f"{BASE}/pleadings/{family.id}/suggestions").json()
    jane = next(p for p in body["parties"] if p["name"] == "Jane Smith")
    assert jane["state"] == "new"
    assert jane["party_id"] is None
    assert jane["similar"] == []


def test_pleadings_list_offers_an_answer_only_for_the_other_sides_claim(api, served):
    proc, family = served
    rows = {r["id"]: r for r in api.get(f"{BASE}/pleadings").json()}
    assert rows[family.id]["can_answer"] is True and rows[family.id]["filed_by"] == "other"
    family.filed_by = "us"
    family.save()
    assert api.get(f"{BASE}/pleadings").json()[0]["can_answer"] is False


@pytest.fixture
def response_case(api, user, served):
    proc, family = served
    smith = ProceedingParty.objects.create(proceeding=proc, party=Party.objects.create(name="Jane Smith"), role="plaintiff", side="opposing")
    acme = ProceedingParty.objects.create(proceeding=proc, party=Party.objects.create(name="Acme Holdings Ltd."), role="defendant", side="ours")
    family.party = smith
    family.save()
    version = family.versions.get()
    paras = [
        ParagraphAnchor.objects.create(family_version=version, part=part, label=label, order=i, text=text, created_by=user)
        for i, (part, label, text) in enumerate([
            ("Part 1: Statement of facts", "1", "The plaintiff lives in Vancouver."),
            ("Part 1: Statement of facts", "2", "The defendant agreed to deliver goods."),
            ("Part 1: Statement of facts", "3", "The defendant did not deliver."),
            ("Part 2: Relief sought", "1", "General damages."),
            ("Part 2: Relief sought", "2", "Costs."),
        ], start=1)
    ]
    claim = ClaimIssue.objects.create(proceeding=proc, local_id="A1", title="Breach", advanced_by=smith)
    ParagraphClaimLink.objects.create(paragraph=paras[2], claim=claim, created_by=user)
    res = api.post(f"{BASE}/pleading-drafts", {"form": "response", "answers_family_id": family.id, "party_ids": [acme.id]}, format="json")
    assert res.status_code == 201, res.json()
    return proc, family, acme, paras, claim, res.json()


def test_response_is_a_draft_linked_to_the_claim(api, response_case, served):
    proc, family, acme, paras, claim, draft = response_case
    resp = DocumentFamily.objects.get(pk=draft["family_id"])
    assert resp.related_family_id == family.id and resp.doc_type.code == "response_civil_claim"
    assert resp.filed_by == "us" and resp.party_id == acme.id
    assert resp.versions.get().status == DocumentFamilyVersion.Status.DRAFT
    assert draft["answers"]["family_id"] == family.id and draft["proposed_parties"] == []
    assert "Part 1 paragraphs not answered yet: 1–3." in draft["gaps"]
    assert {"text": "Part 1 paragraphs not answered yet: 1–3.", "to": "answers"} in draft["missing"]
    # One open response per served pleading.
    again = api.post(f"{BASE}/pleading-drafts", {"form": "response", "answers_family_id": family.id, "party_ids": [acme.id]}, format="json")
    assert again.status_code == 409


def test_response_refuses_opposing_parties_and_our_own_claim(api, served):
    proc, family = served
    other = ProceedingParty.objects.create(proceeding=proc, party=Party.objects.create(name="X"), role="defendant", side="opposing")
    res = api.post(f"{BASE}/pleading-drafts", {"form": "response", "answers_family_id": family.id, "party_ids": [other.id]}, format="json")
    assert res.status_code == 400
    family.filed_by = "us"
    family.save()
    ours = ProceedingParty.objects.create(proceeding=proc, party=Party.objects.create(name="Y"), role="defendant", side="ours")
    res = api.post(f"{BASE}/pleading-drafts", {"form": "response", "answers_family_id": family.id, "party_ids": [ours.id]}, format="json")
    assert res.status_code == 400


def test_each_paragraph_is_answered_once_and_claim_positions_follow(api, response_case):
    proc, family, acme, paras, claim, draft = response_case
    url = f"{BASE}/pleading-drafts/{draft['id']}/answers/paragraphs"
    assert api.put(url, {"paragraph_ids": [paras[0].id, paras[1].id], "stance": "admits"}, format="json").status_code == 200
    body = api.put(url, {"paragraph_ids": [paras[2].id], "stance": "denies"}, format="json").json()
    api.put(url, {"paragraph_ids": [paras[1].id], "stance": "denies"}, format="json")  # change of mind
    assert ResponseMatch.objects.filter(source_paragraph=paras[1], responding_party=acme).count() == 1
    assert body["counts"]["facts_answered"] == 3
    assert Position.objects.get(claim=claim, party=acme).stance == "denies"
    assert api.put(url, {"paragraph_ids": [paras[0].id], "stance": "consents"}, format="json").status_code == 400
    api.put(url, {"paragraph_ids": [paras[0].id], "stance": ""}, format="json")
    assert not ResponseMatch.objects.filter(source_paragraph=paras[0]).exists()


def test_relief_from_the_claim_is_answered_once_per_party_and_builds_form_2(api, response_case):
    proc, family, acme, paras, claim, draft = response_case
    base = f"{BASE}/pleading-drafts/{draft['id']}"
    body = api.post(f"{base}/answers/relief-from-paragraphs", {"paragraph_ids": [paras[3].id, paras[4].id]}, format="json").json()
    assert [r["paragraph"] for r in body["relief"]] == ["1", "2"]
    item = ReliefSought.objects.get(source_paragraph=paras[3])
    assert item.party_links.filter(relation="sought_by").first().party_id == family.party_id
    # Taking the same paragraphs again adds nothing; a fact paragraph can't become relief.
    api.post(f"{base}/answers/relief-from-paragraphs", {"paragraph_ids": [paras[3].id]}, format="json")
    assert ReliefSought.objects.filter(proceeding=proc).count() == 2
    assert api.post(f"{base}/answers/relief-from-paragraphs", {"paragraph_ids": [paras[0].id]}, format="json").status_code == 400

    api.put(f"{base}/answers/relief", {"relief_id": item.id, "stance": "opposes"}, format="json")
    api.put(f"{base}/answers/relief", {"relief_id": item.id, "stance": "no_position"}, format="json")
    assert ReliefResponse.objects.filter(relief=item, party=acme).count() == 1
    api.put(f"{base}/answers/paragraphs", {"paragraph_ids": [paras[0].id, paras[1].id], "stance": "admits"}, format="json")
    api.put(f"{base}/answers/paragraphs", {"paragraph_ids": [paras[2].id], "stance": "denies"}, format="json")

    rebuilt = api.post(f"{base}/rebuild", format="json").json()
    text = WorkingDocument.objects.get(pk=rebuilt["document_id"]).head.text
    assert "The facts in paragraphs 1 and 2 of Part 1 are admitted." in text
    assert "The facts in paragraph 3 of Part 1 are denied." in text
    assert "take no position on the relief sought in paragraph 1 of Part 2" in text
    assert "Relief not answered yet: R2." in rebuilt["gaps"]


def test_filed_response_keeps_its_answers(api, user, response_case):
    proc, family, acme, paras, claim, draft = response_case
    base = f"{BASE}/pleading-drafts/{draft['id']}"
    res = api.post(f"{base}/file", {"court_file_number": "S-261234", "filed_on": "2026-12-01"}, format="json")
    assert res.status_code == 200, res.json()
    acme.refresh_from_db()
    assert acme.status == "named"  # unchanged: a response names nobody
    assert api.put(f"{base}/answers/paragraphs", {"paragraph_ids": [paras[0].id], "stance": "admits"}, format="json").status_code == 400


def test_responding_parties_are_classified_for_sync(db):
    assert "intake.PleadingDraftParty" not in unclassified()


def test_draft_relief_uses_kept_words_and_deduplicates_the_review_request(api, response_case):
    proc, _, _, paras, _, draft = response_case
    one, two = paras[3:]
    one.marks = {"manual": True, "struck": [[0, len("General ")]]}
    one.save(update_fields=["marks"])
    two.marks = {"manual": True, "struck": [[0, len(two.text)]]}
    two.save(update_fields=["marks"])
    url = f"{BASE}/pleading-drafts/{draft['id']}/answers/relief-from-paragraphs"
    for invalid in ([two.pk], [one.pk, {}], [False], [str(one.pk)]):
        assert api.post(url, {"paragraph_ids": invalid}, format="json").status_code == 400
    saved = api.post(url, {"paragraph_ids": [one.pk, one.pk]}, format="json")
    assert saved.status_code == 200, saved.content
    assert ReliefSought.objects.get(proceeding=proc).wording == "damages."
    one.refresh_from_db()
    assert one.text == "General damages."
