import pytest

from caseorg_core.cases.models import ClaimIssue, ClaimParagraph, PleadingParagraph, PleadingVersion, Position
from caseorg_core.documents.models import UseGrant
from caseorg_legal.register.models import (
    DocumentClass, DocumentFamily, DocumentFamilyVersion, DocumentType, ParagraphAnchor, ParagraphClaimLink, ResponseMatch,
)
from caseorg_legal.register.tests import _make_evidence, api_client, api_user, two_proceedings  # noqa: F401

from .models import ElementProposition, FactualProposition
from .services.link_targets import read_claim_targets

pytestmark = pytest.mark.django_db


def _family(case, user, title, *, branch="main", code="nocc"):
    doc_type, _ = DocumentType.objects.get_or_create(
        code=code, defaults={"name": title, "home_class": DocumentClass.PLEADINGS, "is_pleading": True},
    )
    return DocumentFamily.objects.create(
        proceeding=case, doc_type=doc_type, home_class=doc_type.home_class, display_label=title,
        branch=branch, created_by=user,
    )


def _paragraph(version, user, label, text, *, part="Part 1", order=1, legacy=None):
    return ParagraphAnchor.objects.create(
        family_version=version, part=part, label=label, text=text, order=order,
        pleading_paragraph=legacy, created_by=user,
    )


def test_target_reads_split_repeated_parts_and_independent_answers(api_user, two_proceedings, api_client):
    case, _, claimant, respondent, another = two_proceedings
    claim = ClaimIssue.objects.create(proceeding=case, local_id="A1", title="Timing of payment", advanced_by=claimant)
    family = _family(case, api_user, "Notice of Civil Claim")
    old = DocumentFamilyVersion.objects.create(
        family=family, version_number=1, is_current=False, status="superseded", created_by=api_user,
    )
    current = DocumentFamilyVersion.objects.create(
        family=family, version_number=2, role="amended", created_by=api_user, predecessor=old,
    )
    proposed = DocumentFamilyVersion.objects.create(
        family=family, version_number=3, status="proposed", role="proposed", is_current=False, created_by=api_user,
    )
    counter = DocumentFamilyVersion.objects.create(
        family=_family(case, api_user, "Counterclaim", branch="counterclaim"),
        version_number=1, created_by=api_user,
    )
    historical = _paragraph(old, api_user, "7", "Old compound allegation")
    receipt = _paragraph(current, api_user, "8(b)", "Supplier received R-1709 before noon")
    submission = _paragraph(current, api_user, "8(a)", "Sender submitted R-1709 at 09:00", order=2)
    same_label = _paragraph(current, api_user, "8(b)", "Costs", part="Part 2", order=3)
    draft = _paragraph(proposed, api_user, "8(b)", "Proposed deadline")
    counterclaim = _paragraph(counter, api_user, "8(b)", "Counterclaim wording")
    for paragraph in (historical, receipt, submission, same_label, draft):
        ParagraphClaimLink.objects.create(claim=claim, paragraph=paragraph, created_by=api_user)
    response_version = DocumentFamilyVersion.objects.create(
        family=_family(case, api_user, "Response"), version_number=1, created_by=api_user,
    )
    response = _paragraph(response_version, api_user, "1", "Receipt before noon is denied")
    for source, party, stance, answer in (
        (historical, respondent, "admits", None),
        (receipt, respondent, "denies", response),
        (receipt, another, "no_knowledge", None),
    ):
        ResponseMatch.objects.create(
            source_paragraph=source, responding_party=party, stance=stance,
            responding_paragraph=answer, target_claim=claim, reviewed_by=api_user,
        )
    for index, text in enumerate((submission.text, receipt.text), start=1):
        proposition = FactualProposition.objects.create(
            proceeding=case, local_id=f"P{index}", text=text, created_by=api_user,
        )
        ElementProposition.objects.create(claim=claim, proposition=proposition, created_by=api_user)

    target = read_claim_targets(case, claim_local_id=claim.local_id)
    assert [row["id"] for row in target["paragraphs"]] == [receipt.id, submission.id, same_label.id]
    assert [(row["part"], row["label"]) for row in target["paragraphs"] if row["label"] == "8(b)"] == [
        ("Part 1", "8(b)"), ("Part 2", "8(b)"),
    ]
    assert {row["party"]["id"]: row["stance"] for row in target["positions"]} == {
        respondent.id: "denies", another.id: "no_knowledge",
    }
    assert all(row["answers"]["id"] == receipt.id for row in target["positions"])
    assert [row["local_id"] for row in target["propositions"]] == ["P1", "P2"]
    assert read_claim_targets(case, claim_local_id=claim.local_id, proposition_local_id="P2")["propositions"][0]["text"] == receipt.text
    assert read_claim_targets(case, claim_local_id=claim.local_id, proposition_local_id="missing") is None
    assert read_claim_targets(case, claim_local_id=claim.local_id)["digest"] == target["digest"]

    resp = api_client.get(f"/api/proceedings/{case.code}/analysis/issue-matrix?claim={claim.local_id}")
    assert resp.status_code == 200
    row = resp.json()["claims"][0]
    assert receipt.id in {paragraph["id"] for paragraph in row["register_pleaded"]}
    assert len(row["positions"]) == 2
    assert len(row["propositions"]) == 2

    ParagraphClaimLink.objects.create(claim=claim, paragraph=counterclaim, created_by=api_user)
    assert read_claim_targets(case, claim_local_id=claim.local_id) is None
    assert read_claim_targets(case, claim_local_id=claim.local_id, proposition_local_id="P2") is None
    explicit = read_claim_targets(case, claim_local_id=claim.local_id, branch="main")
    assert [row["id"] for row in explicit["paragraphs"]] == [receipt.id, submission.id, same_label.id]
    assert explicit["propositions"] == []


@pytest.mark.parametrize(("branch", "response_type"), [
    (DocumentFamily.Branch.COUNTERCLAIM, PleadingVersion.DocType.RESPONSE_TO_COUNTERCLAIM),
    (DocumentFamily.Branch.PETITION, PleadingVersion.DocType.RESPONSE_TO_PETITION),
])
def test_matching_infers_counterclaim_and_petition_from_operative_sources(api_user, two_proceedings, branch, response_type):
    case, _, _, respondent, another = two_proceedings
    claim = ClaimIssue.objects.create(proceeding=case, local_id="A1", title="Transfer timing")
    family = _family(case, api_user, branch.label, branch=branch, code=branch)
    version = DocumentFamilyVersion.objects.create(family=family, version_number=1, created_by=api_user)
    receipt = _paragraph(version, api_user, "7", "Recipient received the transfer")
    dispatch = _paragraph(version, api_user, "7", "Sender dispatched the transfer", part="Part 2")
    for paragraph in (receipt, dispatch):
        ParagraphClaimLink.objects.create(claim=claim, paragraph=paragraph, created_by=api_user)
    response_version = DocumentFamilyVersion.objects.create(
        family=_family(case, api_user, "Response", branch=branch, code=response_type),
        version_number=1, created_by=api_user,
    )
    denied = _paragraph(response_version, api_user, "7", "Recipient denies receipt")
    admitted = _paragraph(response_version, api_user, "7", "Sender admits dispatch", part="Part 2")
    other_version = DocumentFamilyVersion.objects.create(
        family=_family(case, api_user, "Main claim"), version_number=1, created_by=api_user,
    )
    cross_branch = _paragraph(other_version, api_user, "7", "Main claim answer")
    for source, party, answer, stance in (
        (receipt, respondent, denied, "denies"),
        (dispatch, respondent, admitted, "admits"),
        (receipt, another, cross_branch, "admits"),
    ):
        ResponseMatch.objects.create(
            source_paragraph=source, responding_party=party, responding_paragraph=answer,
            stance=stance, target_claim=claim, reviewed_by=api_user,
        )
    legacy_version = PleadingVersion.objects.create(
        proceeding=case, title="Response", author=respondent, doc_type=response_type,
    )
    legacy = PleadingParagraph.objects.create(version=legacy_version, label="7", order=1, text="Dispatch admitted")
    ClaimParagraph.objects.create(claim=claim, paragraph=legacy)
    legacy_claim = ClaimIssue.objects.create(proceeding=case, local_id="A2", title="Dispatch admitted")
    ClaimParagraph.objects.create(claim=legacy_claim, paragraph=legacy)
    prop = FactualProposition.objects.create(
        proceeding=case, local_id="P1", text=legacy.text, paragraph=legacy, created_by=api_user,
    )
    ElementProposition.objects.create(claim=claim, proposition=prop, created_by=api_user)

    target = read_claim_targets(case, claim_local_id=claim.local_id)
    assert target["branch"] == branch
    legacy_target = read_claim_targets(case, claim_local_id=legacy_claim.local_id)
    assert legacy_target["branch"] == branch
    assert [(row["kind"], row["id"]) for row in legacy_target["paragraphs"]] == [("legacy", legacy.id)]
    assert {row["id"] for row in target["paragraphs"] if row["kind"] == "register"} == {receipt.id, dispatch.id}
    assert {
        (row["answers"]["id"], row["paragraph"]["id"], row["party"]["id"], row["stance"])
        for row in target["positions"]
    } == {(receipt.id, denied.id, respondent.id, "denies"), (dispatch.id, admitted.id, respondent.id, "admits")}
    assert read_claim_targets(case, claim_local_id=claim.local_id, branch="main") is None
    ParagraphClaimLink.objects.create(claim=claim, paragraph=cross_branch, created_by=api_user)
    assert read_claim_targets(case, claim_local_id=claim.local_id) is None
    selected = read_claim_targets(case, claim_local_id=claim.local_id, proposition_local_id=prop.local_id)
    assert selected["branch"] == branch
    assert selected["propositions"][0]["paragraph"]["id"] == legacy.id


def test_revoked_register_source_cannot_reappear_as_legacy_wording(api_user, two_proceedings, api_client):
    case, _, claimant, respondent, _ = two_proceedings
    claim = ClaimIssue.objects.create(proceeding=case, local_id="A1", title="Payment")
    legacy_version = PleadingVersion.objects.create(proceeding=case, title="Claim", author=claimant, doc_type="nocc")
    legacy = PleadingParagraph.objects.create(version=legacy_version, label="7", order=1, text="Private R-1709")
    ClaimParagraph.objects.create(claim=claim, paragraph=legacy)
    Position.objects.create(claim=claim, party=respondent, stance=Position.Stance.NOT_ANSWERED,
                            paragraph=legacy, summary="Private position")
    historic_version = PleadingVersion.objects.create(
        proceeding=case, title="Earlier permitted pleading", author=claimant, doc_type="nocc",
    )
    PleadingVersion.objects.create(
        proceeding=case, title="Later pleading unrelated to the secret source",
        author=claimant, doc_type="nocc", supersedes=historic_version,
    )
    historic = PleadingParagraph.objects.create(
        version=historic_version, label="3", order=1, text="Permitted earlier wording",
    )
    ClaimParagraph.objects.create(claim=claim, paragraph=historic)
    item, document = _make_evidence(api_user, case, "CD-9831", "Claim", area="court_documents")
    family = _family(case, api_user, "Claim")
    version = DocumentFamilyVersion.objects.create(
        family=family, version_number=1, document_version=document, pleading_version=legacy_version, created_by=api_user,
    )
    paragraph = _paragraph(version, api_user, "7", legacy.text, legacy=legacy)
    ParagraphClaimLink.objects.create(claim=claim, paragraph=paragraph, created_by=api_user)
    prop = FactualProposition.objects.create(
        proceeding=case, local_id="P1", text=legacy.text, paragraph=legacy, created_by=api_user,
    )
    ElementProposition.objects.create(claim=claim, proposition=prop, created_by=api_user)
    target = read_claim_targets(case, claim_local_id=claim.local_id)
    assert [(row["kind"], row["id"]) for row in target["paragraphs"]] == [("register", paragraph.id)]
    assert target["propositions"][0]["paragraph"]["id"] == paragraph.id
    case_url = f"/api/proceedings/{case.code}"
    brief_url = f"{case_url}/claims/{claim.local_id}/brief"
    matrix_url = f"{case_url}/analysis/issue-matrix?claim={claim.local_id}"
    assert legacy.text in api_client.get(brief_url).content.decode()
    assert legacy.text in api_client.get(matrix_url).content.decode()
    assert api_client.get(f"{case_url}/claims").json()[0]["pleaded_at"].endswith("¶ 7")

    UseGrant.objects.filter(acquisition__evidence_item=item).update(status=UseGrant.Status.REVOKED)
    revoked = read_claim_targets(case, claim_local_id=claim.local_id)
    assert revoked["digest"] != target["digest"]
    assert revoked["paragraphs"] == revoked["positions"] == revoked["propositions"] == []
    assert read_claim_targets(case, claim_local_id=claim.local_id, proposition_local_id="P1") is None

    from caseorg_core.citations.testing import make_source
    from caseorg_core.citations.services import Segment, create_text_anchor
    from caseorg_legal.arguments.services import UseError, create_use
    from .services.propositions import search_provider

    _, source, copy = make_source(api_user, case, "EV-9831", [("R-1709", "embedded")])
    anchor = create_text_anchor(version=source, user=api_user, segments=[Segment(page=1, end=6)])
    with pytest.raises(UseError, match="unavailable"):
        create_use(proceeding=case, proposition=prop, anchor=anchor, direction="context",
                   explanation="", user=api_user, acquisition_id=copy.pk)
    assert not search_provider(user=api_user, proceeding=case, query="Private", normalized="private", limit=10)
    assert api_client.get(f"{case_url}/analysis/propositions/P1").status_code == 404
    assert api_client.get(f"{case_url}/analysis/graph?root=prop:{prop.pk}").status_code == 404
    for url in (brief_url, matrix_url, f"{case_url}/claims", f"{case_url}/analysis/propositions"):
        response = api_client.get(url)
        assert response.status_code == 200
        assert legacy.text not in response.content.decode()
        assert "Private position" not in response.content.decode()
    brief = api_client.get(brief_url).json()
    assert [(row["id"], row["is_current"]) for row in brief["pleaded"]] == [(historic.id, False)]
    assert brief["positions"] == brief["register_pleaded"] == brief["evidence_targets"] == []
    assert "A party has not answered this allegation" not in brief["gaps"]
    row = api_client.get(matrix_url).json()["claims"][0]
    assert row["positions"] == row["pleaded"] == row["register_pleaded"] == row["propositions"] == []
    listed = api_client.get(f"{case_url}/claims").json()[0]
    assert listed["pleaded_at"] is None and listed["positions"] == []


def test_confirmed_amendment_refreshes_targets_and_keeps_historical_rows(api_user, two_proceedings, api_client):
    from caseorg_legal.register.models import ParagraphMapping, ReviewQueueItem
    from caseorg_legal.register.services import confirm_paragraph_comparison

    case, _, _, respondent, _ = two_proceedings
    claim = ClaimIssue.objects.create(proceeding=case, local_id="A1", title="Receipt deadline")
    family = _family(case, api_user, "Claim")
    item, document = _make_evidence(api_user, case, "CD-9832", "Original filing", area="court_documents")
    old = DocumentFamilyVersion.objects.create(
        family=family, version_number=1, document_version=document, created_by=api_user,
    )
    current = DocumentFamilyVersion.objects.create(
        family=family, version_number=2, role="amended", is_current=False, predecessor=old, created_by=api_user,
    )
    prior = _paragraph(old, api_user, "7", "Supplier received R-1709 before noon")
    amended = _paragraph(current, api_user, "8(b)", "Supplier received R-1709 by 10:00")
    ParagraphClaimLink.objects.create(claim=claim, paragraph=prior, created_by=api_user)
    response = ResponseMatch.objects.create(
        source_paragraph=prior, responding_party=respondent, stance="denies", reviewed_by=api_user,
    )
    before = read_claim_targets(case, claim_local_id=claim.local_id)
    payload = [{
        "kind": ParagraphMapping.Kind.CHANGED,
        "old_paragraph_id": prior.id,
        "new_paragraph_id": amended.id,
        "carry_links": True,
    }]
    mappings, items = confirm_paragraph_comparison(family, old, current, payload, api_user, activate_version=True)
    replay, replay_items = confirm_paragraph_comparison(family, old, current, payload, api_user, activate_version=True)
    assert [mapping.id for mapping in mappings] == [mapping.id for mapping in replay]
    assert {item.category for item in items} == {ReviewQueueItem.Category.ALLEGATION, ReviewQueueItem.Category.RESPONSE}
    assert replay_items == []
    after = read_claim_targets(case, claim_local_id=claim.local_id)
    assert [row["text"] for row in after["paragraphs"]] == [amended.text]
    assert before["digest"] != after["digest"]
    assert after["positions"] == []
    assert ParagraphClaimLink.objects.filter(claim=claim, paragraph=prior).exists()
    response.refresh_from_db()
    assert response.source_paragraph_id == prior.id

    url = f"/api/proceedings/{case.code}/review-queue"
    assert api_client.get(url).json()["counts"]["open"] == 2
    UseGrant.objects.filter(acquisition__evidence_item=item).update(status=UseGrant.Status.REVOKED)
    result = api_client.get(url).json()
    assert result["counts"]["open"] == 0
    assert result["items"] == []
    assert api_client.post(f"{url}/{items[0].id}/resolve", {"status": "confirmed"}, format="json").status_code == 404
