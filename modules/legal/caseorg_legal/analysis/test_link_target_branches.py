"""Links to a paragraph resolve to the version in force in every branch, for the pleading and for its answers."""

import pytest

from caseorg_core.cases.models import ClaimIssue
from caseorg_legal.register.models import (
    DocumentFamily, DocumentFamilyVersion, ParagraphClaimLink, ParagraphMapping, ResponseMatch,
)
from caseorg_legal.register.services import confirm_paragraph_comparison, create_family
from caseorg_legal.register.tests import api_client, api_user, two_proceedings  # noqa: F401

from .services.link_targets import read_claim_targets
from .test_link_targets import _family, _paragraph

pytestmark = pytest.mark.django_db

BRANCHES = [
    ("main", "nocc", "response_civil_claim"), ("main", "response_civil_claim", "reply_pleading"),
    ("counterclaim", "counterclaim", "response_counterclaim"),
    ("third_party", "third_party_notice", "response_third_party"), ("petition", "petition", "response_petition"),
]


def _version(family, user, number, *, current=True, **extra):
    extra.setdefault("status", "active" if current else "superseded")
    return DocumentFamilyVersion.objects.create(
        family=family, version_number=number, is_current=current, created_by=user,
        role=extra.pop("role", "amended" if number > 1 else "primary_text"), **extra)


def _positions(target):
    return [(p["answers"]["id"], p["paragraph"]["id"], p["stance"]) for p in target["positions"]]


def _matrix(api, case):
    res = api.get(f"/api/proceedings/{case.code}/analysis/issue-matrix?claim=A1")
    assert res.status_code == 200
    return res.json()["claims"][0]


@pytest.mark.parametrize(("branch", "code", "answer_code"), BRANCHES)
def test_amended_pleading_and_twice_amended_answer(
    api_user, two_proceedings, api_client, branch, code, answer_code,  # noqa: F811
):
    case, _, _, respondent, _ = two_proceedings
    claim = ClaimIssue.objects.create(proceeding=case, local_id="A1", title="Receipt")
    family = _family(case, api_user, "Pleading", branch=branch, code=code)
    old = _version(family, api_user, 1)
    new = _version(family, api_user, 2, current=False, status="proposed", predecessor=old)
    was = _paragraph(old, api_user, "7", "Supplier received R-1709 before noon")
    now = _paragraph(new, api_user, "9", "Supplier received R-1709 before noon")
    ParagraphClaimLink.objects.create(claim=claim, paragraph=was, created_by=api_user)
    # The answer is filed under "main" by mistake or by default; its type still says which branch it belongs to.
    answer = _family(case, api_user, "Answer", code=answer_code)
    first = _version(answer, api_user, 1)
    said = _paragraph(first, api_user, "3", "Receipt before noon is denied")
    match = ResponseMatch.objects.create(
        source_paragraph=was, responding_party=respondent, stance="denies", responding_paragraph=said,
        reviewed_by=api_user)
    assert _positions(read_claim_targets(case, claim_local_id="A1")) == [(was.id, said.id, "denies")]

    confirm_paragraph_comparison(family, old, new, [
        {"kind": "renumbered", "old_paragraph_id": was.id, "new_paragraph_id": now.id}], api_user, activate_version=True)
    target = read_claim_targets(case, claim_local_id="A1")
    assert target["branch"] == branch
    assert [p["id"] for p in target["paragraphs"]] == [now.id]
    assert _positions(target) == [(now.id, said.id, "denies")]

    # Amended answer, same words under another number: the answer now stands at the new paragraph.
    second = _version(answer, api_user, 2, current=False, status="proposed", predecessor=first)
    moved = _paragraph(second, api_user, "4", said.text)
    confirm_paragraph_comparison(answer, first, second, [
        {"kind": "renumbered", "old_paragraph_id": said.id, "new_paragraph_id": moved.id}], api_user,
        activate_version=True)
    assert _positions(read_claim_targets(case, claim_local_id="A1")) == [(now.id, moved.id, "denies")]

    # Further amended, not compared yet: no operative answer is claimed, and the matrix keeps the exact old one.
    third = _version(answer, api_user, 3, current=False, status="proposed", predecessor=second)
    reworded = _paragraph(third, api_user, "4", "Receipt is admitted, but only after noon")
    DocumentFamilyVersion.objects.filter(id=second.id).update(is_current=False, status="superseded")
    DocumentFamilyVersion.objects.filter(id=third.id).update(is_current=True, status="active")
    assert _positions(read_claim_targets(case, claim_local_id="A1")) == []
    position, = _matrix(api_client, case)["positions"]
    assert (position["paragraph"]["id"], position["paragraph"]["is_current"]) == (said.id, False)
    assert position["amended_since"]["state"] == "not_compared"
    assert position["amended_since"]["version_number"] == 3

    confirm_paragraph_comparison(answer, second, third, [
        {"kind": "changed", "old_paragraph_id": moved.id, "new_paragraph_id": reworded.id}], api_user)
    position, = _matrix(api_client, case)["positions"]
    assert (position["amended_since"]["state"], position["amended_since"]["labels"]) == ("changed", ["4"])
    assert _positions(read_claim_targets(case, claim_local_id="A1")) == []
    match.refresh_from_db()
    assert match.responding_paragraph_id == said.id


def test_a_removed_answer_and_an_unfiled_answer(api_user, two_proceedings, api_client):  # noqa: F811
    case, _, _, respondent, another = two_proceedings
    claim = ClaimIssue.objects.create(proceeding=case, local_id="A1", title="Receipt")
    source = _paragraph(_version(_family(case, api_user, "Claim"), api_user, 1), api_user, "7", "Received R-1709")
    ParagraphClaimLink.objects.create(claim=claim, paragraph=source, created_by=api_user)
    answer = _family(case, api_user, "Response", code="response_civil_claim")
    first = _version(answer, api_user, 1, current=False)
    second = _version(answer, api_user, 2)
    draft = _version(answer, api_user, 3, current=False, status="proposed", role="proposed")
    said, planned = _paragraph(first, api_user, "3", "Denied"), _paragraph(draft, api_user, "3", "Admitted")
    ParagraphMapping.objects.create(family=answer, from_version=first, to_version=second, old_paragraph=said,
                                    kind="removed", status="confirmed")
    for party, paragraph in ((respondent, said), (another, planned)):
        ResponseMatch.objects.create(source_paragraph=source, responding_party=party, stance="denies",
                                     responding_paragraph=paragraph, reviewed_by=api_user)
    position, = _matrix(api_client, case)["positions"]
    assert position["party"]["id"] == respondent.id and position["amended_since"]["state"] == "removed"
    assert read_claim_targets(case, claim_local_id="A1")["positions"] == []


@pytest.mark.parametrize(("role", "status"), [("stamped_copy", "active"), ("amended", "returned")])
def test_a_copy_or_a_returned_filing_leaves_the_wording_in_force(
    api_user, two_proceedings, api_client, role, status,  # noqa: F811
):
    case, *_ = two_proceedings
    claim = ClaimIssue.objects.create(proceeding=case, local_id="A1", title="Receipt")
    family = _family(case, api_user, "Third party notice", branch="third_party", code="third_party_notice")
    old = _version(family, api_user, 1, current=False, status="historical")
    paragraph = _paragraph(old, api_user, "7", "Received R-1709")
    ParagraphClaimLink.objects.create(claim=claim, paragraph=paragraph, created_by=api_user)
    later = _version(family, api_user, 2, role=role, status=status, predecessor=old)
    if status == "returned":
        _paragraph(later, api_user, "7", "Wording the registry refused")
    target = read_claim_targets(case, claim_local_id="A1")
    assert (target["branch"], [(p["id"], p["is_current"]) for p in target["paragraphs"]]) == (
        "third_party", [(paragraph.id, True)])
    assert [p["id"] for p in _matrix(api_client, case)["register_pleaded"]] == [paragraph.id]
    DocumentFamilyVersion.objects.filter(id=later.id).update(status="withdrawn")
    assert read_claim_targets(case, claim_local_id="A1")["paragraphs"] == []


def test_new_documents_are_filed_under_the_branch_their_type_or_target_says(api_user, two_proceedings):  # noqa: F811
    case, *_ = two_proceedings
    notice = create_family(case, api_user, {"doc_type_code": "third_party_notice"})
    assert notice.branch == DocumentFamily.Branch.THIRD_PARTY
    reply = create_family(case, api_user, {"doc_type_code": "reply_pleading", "related_family_id": notice.id})
    assert reply.branch == DocumentFamily.Branch.THIRD_PARTY
    assert create_family(case, api_user, {"doc_type_code": "response_counterclaim"}).branch == "counterclaim"
    assert create_family(case, api_user, {"doc_type_code": "reply_pleading"}).branch == "main"
    assert create_family(case, api_user, {"doc_type_code": "counterclaim", "branch": "other"}).branch == "other"
