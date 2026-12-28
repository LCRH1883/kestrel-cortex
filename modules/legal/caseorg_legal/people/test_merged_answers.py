"""One person, one answer: an answer to a pleading held under any of a person's merged records is the one shown and the
one changed, and a second record's own answer stays. Made-up data only."""

import pytest

from caseorg_core.cases import merge
from caseorg_core.cases.models import ClaimIssue, Party, Position, Proceeding, ProceedingParty
from caseorg_core.documents.models import UseGrant
from caseorg_legal.intake import response
from caseorg_legal.intake.models import PleadingDraft
from caseorg_legal.register import services as register
from caseorg_legal.register.models import (
    DocumentFamily,
    DocumentFamilyVersion,
    DocumentType,
    ParagraphAnchor,
    ParagraphClaimLink,
    ResponseMatch,
)
from caseorg_legal.relief.models import ReliefResponse, ReliefSought

from .summary_world import World

pytestmark = pytest.mark.django_db


@pytest.fixture
def w():
    """Three records of one person, each our defendant, merged in two steps; their claim has two facts and one relief."""
    register.ensure_catalogue()
    w = World()
    people = [Party.objects.create(name=n, kind="person") for n in ("Q. Vale", "Quinn Vale", "Quinn Marlow Vale")]
    w.first, w.middle, w.kept = (
        ProceedingParty.objects.create(proceeding=w.case, party=p, role="defendant", side="ours") for p in people)
    w.family, version = filed(w, "Notice of civil claim")
    w.one, w.two, w.relief_para = (
        paragraph(w, version, part, label, order) for order, (part, label) in enumerate(
            [("Part 1: Statement of facts", "1"), ("Part 1: Statement of facts", "2"), ("Part 2: Relief sought", "1")], 1))
    w.claim = ClaimIssue.objects.create(proceeding=w.case, local_id="A1", title="Claim A1")
    ParagraphClaimLink.objects.create(paragraph=w.one, claim=w.claim, created_by=w.user)
    w.relief = ReliefSought.objects.create(proceeding=w.case, wording="Damages", source_paragraph=w.relief_para)
    merge.merge(merged=people[0], kept=people[1], user=w.user)
    merge.merge(merged=people[1], kept=people[2], user=w.user)
    return w


def filed(w, title, document_version=None, case=None):
    family = DocumentFamily.objects.create(proceeding=case or w.case, display_label=title, home_class=1,
                                           doc_type=DocumentType.objects.first(), created_by=w.user)
    return family, DocumentFamilyVersion.objects.create(
        family=family, version_number=1, is_current=True, created_by=w.user, document_version=document_version)


def paragraph(w, version, part, label, order):
    return ParagraphAnchor.objects.create(family_version=version, part=part, label=label, order=order,
                                          text=f"Text {label}", created_by=w.user)


def answered(w, role, stance, para=None, **extra):
    return ResponseMatch.objects.create(source_paragraph=para or w.one, responding_party=role, stance=stance,
                                        **{"basis_kind": "express", "reviewed_by": w.user, **extra})


def answer(w, role, stance, **extra):
    register.match_response_to_paragraphs(w.case, w.user, {
        "source_paragraph_ids": [w.one.id], "responding_party_id": role.id, "stance": stance, "basis_kind": "express",
        **extra})


def held(w, para=None):
    rows = ResponseMatch.objects.filter(source_paragraph=para or w.one)
    return dict(rows.values_list("responding_party_id", "stance"))


def sheet(w, *roles):
    body = response.answers_for(w.case.pk, w.family, list(roles or [w.kept]))
    rows = {r["id"]: (r["stance"], r["merged_differ"]) for r in body["paragraphs"]}
    return rows, (body["relief"][0]["stance"], body["relief"][0]["merged_differ"]), body["counts"]


@pytest.mark.parametrize("holder", ["first", "middle"])
def test_an_answer_held_under_another_record_is_the_one_changed(w, holder):
    role = getattr(w, holder)
    _, filed_response = filed(w, "Filed response")
    para = paragraph(w, filed_response, "Part 1", "7", 1)
    row = answered(w, role, "admits", responding_paragraph=para, summary="As pleaded")
    Position.objects.create(claim=w.claim, party=role, stance="admits")
    answer(w, w.kept, "denies")
    assert held(w) == {role.pk: "denies"}
    assert dict(Position.objects.filter(claim=w.claim).values_list("party_id", "stance")) == {role.pk: "denies"}
    row.refresh_from_db()
    para.refresh_from_db()
    assert (row.responding_paragraph_id, row.summary, para.text) == (para.pk, "As pleaded", "Text 7")


def test_two_records_with_their_own_answers_keep_both(w):
    answered(w, w.first, "admits")
    answered(w, w.kept, "admits")
    answer(w, w.kept, "denies")
    assert held(w) == {w.first.pk: "admits", w.kept.pk: "denies"}
    answer(w, w.first, "no_knowledge")
    assert held(w) == {w.first.pk: "no_knowledge", w.kept.pk: "denies"}
    answer(w, w.middle, "admits")  # none of its own: the kept record's
    assert held(w) == {w.first.pk: "no_knowledge", w.kept.pk: "admits"}


def test_the_first_answer_is_added_once_and_other_people_are_left_alone(w):
    someone = ProceedingParty.objects.create(proceeding=w.case, party=Party.objects.create(name="Sam Reed"),
                                             role="defendant", side="ours")
    answered(w, someone, "admits")
    answer(w, w.kept, "denies")
    answer(w, w.first, "admits")
    assert held(w) == {someone.pk: "admits", w.kept.pk: "admits"}


def test_an_answer_from_a_response_out_of_sight_is_not_shown_or_changed(w):
    hidden = w.file()
    _, version = filed(w, "Unseen response", hidden)
    answered(w, w.first, "admits", responding_paragraph=paragraph(w, version, "Part 1", "1", 1))
    UseGrant.objects.filter(acquisition=hidden.acquisition).update(status=UseGrant.Status.REVOKED)
    assert sheet(w)[0][w.one.id] == ("", False)
    answer(w, w.kept, "denies")
    assert held(w) == {w.first.pk: "admits", w.kept.pk: "denies"}


@pytest.mark.parametrize("asked", ["kept", "first"])
def test_a_new_response_starts_from_all_of_the_persons_answers(w, asked):
    answered(w, w.first, "admits")
    answered(w, w.middle, "denies", para=w.two)
    ReliefResponse.objects.create(relief=w.relief, party=w.first, stance="opposes")
    rows, relief, counts = sheet(w, getattr(w, asked))
    assert rows[w.one.id] == ("admits", False) and rows[w.two.id] == ("denies", False)
    assert relief == ("opposes", False) and counts["facts_answered"] == 2
    assert held(w) == {w.first.pk: "admits"}


def test_where_two_differ_the_kept_answer_stands_and_the_screen_says_so(w):
    answered(w, w.first, "admits")
    answered(w, w.kept, "denies")
    answered(w, w.first, "admits", para=w.two)
    answered(w, w.kept, "admits", para=w.two)
    ReliefResponse.objects.create(relief=w.relief, party=w.first, stance="consents")
    ReliefResponse.objects.create(relief=w.relief, party=w.kept, stance="opposes")
    rows, relief, _ = sheet(w, w.first, w.kept)
    assert rows[w.one.id] == ("denies", True) and rows[w.two.id] == ("admits", False)
    assert relief == ("opposes", True)


def test_answering_in_the_draft_changes_or_clears_the_one_shown(w, monkeypatch):
    monkeypatch.setattr(response, "responding_parties", lambda d: [w.first, w.kept])
    d = PleadingDraft(proceeding=w.case, answers=w.family, form="response")
    answered(w, w.first, "admits")
    ReliefResponse.objects.create(relief=w.relief, party=w.first, stance="consents")
    response.set_paragraph_stance(d, [w.one.id], "denies", w.user)
    response.set_relief_stance(d, w.relief.id, "opposes")
    assert held(w) == {w.first.pk: "denies"}
    assert list(w.relief.responses.values_list("party_id", "stance")) == [(w.first.pk, "opposes")]
    answered(w, w.kept, "admits")
    response.set_paragraph_stance(d, [w.one.id], "", w.user)
    assert held(w) == {w.first.pk: "denies"} and sheet(w)[0][w.one.id] == ("denies", False)
    response.set_paragraph_stance(d, [w.one.id], "", w.user)
    response.set_relief_stance(d, w.relief.id, "")
    assert held(w) == {} and not w.relief.responses.exists()


def test_the_same_persons_answer_in_another_case_is_left_alone(w):
    other = Proceeding.objects.create(code="other", label="Another case")
    role = ProceedingParty.objects.create(proceeding=other, party=w.first.party, role="defendant", side="ours")
    _, version = filed(w, "Another claim", case=other)
    para = paragraph(w, version, "Part 1: Statement of facts", "1", 1)
    answered(w, role, "admits", para=para)
    answer(w, w.kept, "denies")
    assert held(w) == {w.kept.pk: "denies"} and held(w, para) == {role.pk: "admits"}
