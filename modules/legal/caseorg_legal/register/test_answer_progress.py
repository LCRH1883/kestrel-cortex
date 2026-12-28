"""What counts as answered: each row of the rule, sub-paragraphs, several parties, no Part 1, and hidden responses."""

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from caseorg_core.cases.models import Party, Proceeding, ProceedingParty
from caseorg_legal.intake.response import answers_for
from caseorg_legal.register.models import DocumentFamily, DocumentFamilyVersion, ParagraphAnchor, ResponseMatch
from caseorg_legal.register.tests import _make_evidence

pytestmark = pytest.mark.django_db

FACTS = "Part 1: Statement of facts"
RELIEF = "Part 2: Relief sought"


class Case:
    """One pleading filed by the other side, with paragraphs and answers added as each test needs them."""

    def __init__(self):
        self.user = get_user_model().objects.create_user("answers", password="pw")
        self.api = APIClient()
        self.api.force_authenticate(user=self.user)
        self.proc = Proceeding.objects.create(label="Made-up case", code="ans")
        self.filer = self.party("Jordan Lee", "plaintiff", "opposing")
        self.acme = self.party("Acme Holdings", "defendant", "ours")
        res = self.api.post(
            "/api/proceedings/ans/documents",
            {"title": "Notice of civil claim", "doc_type_code": "nocc", "filed_by": "other"}, format="json",
        )
        assert res.status_code == 201, res.json()
        self.family = DocumentFamily.objects.get(pk=res.json()["id"])
        self.version = self.family.versions.first() or DocumentFamilyVersion.objects.create(
            family=self.family, version_number=1, is_current=True, created_by=self.user
        )
        self.order = 0

    def party(self, name, role, side):
        return ProceedingParty.objects.create(
            proceeding=self.proc, party=Party.objects.create(name=name), role=role, side=side
        )

    def para(self, label, part=FACTS, level=0, kind="paragraph"):
        self.order += 1
        return ParagraphAnchor.objects.create(
            family_version=self.version, part=part, label=label, level=level, kind=kind, order=self.order,
            text=f"Text {label}", created_by=self.user,
        )

    def answer(self, para, stance="admits", basis="express", party=None, **extra):
        return ResponseMatch.objects.create(
            source_paragraph=para, responding_party=party or self.acme, stance=stance, basis_kind=basis,
            reviewed_by=self.user, **extra,
        )

    def page(self):
        res = self.api.get(f"/api/proceedings/ans/documents/{self.family.id}/versions/{self.version.id}/paragraphs")
        assert res.status_code == 200, res.content
        return res.json()

    def sheet(self, *parties):
        return answers_for(self.proc.id, self.family, list(parties) or [self.acme])


@pytest.fixture
def case():
    return Case()


NOT_COUNTED = [
    ("admits", "unreviewed", "to_check"),
    ("no_knowledge", "deemed_rule", "by_rule"),
    ("denies", "not_located", "none"),
    ("consents", "express", "relief"),
]
COUNTED = ["admits", "denies", "partly", "no_knowledge"]


@pytest.mark.parametrize(("stance", "basis", "counts_as"), NOT_COUNTED)
def test_worksheet_counts_only_answers_the_party_gave(case, stance, basis, counts_as):
    case.answer(case.para("1"), "denies")
    case.answer(case.para("2"), stance, basis)
    counts = case.sheet()["counts"]
    assert (counts["facts"], counts["facts_answered"]) == (2, 1)


def test_worksheet_counts_main_paragraphs_and_needs_every_sub_paragraph(case):
    case.para("1")
    case.answer(case.para("1(a)", level=1))
    case.answer(case.para("1(b)", level=1), "denies")
    case.para("2")
    case.answer(case.para("2(a)", level=1))
    case.para("2(b)", level=1)
    counts = case.sheet()["counts"]
    assert (counts["facts"], counts["facts_answered"]) == (2, 1)


def test_worksheet_does_not_show_an_unchecked_answer_as_given(case):
    case.answer(case.para("1"), "admits", "unreviewed")
    row = case.sheet()["paragraphs"][0]
    assert row["stance"] == "" and row["to_check"] is True


def test_worksheet_leaves_out_an_answer_read_from_a_hidden_response(case):
    _hidden_answer(case, case.para("1"))
    sheet = case.sheet()
    assert sheet["counts"]["facts_answered"] == 0 and sheet["paragraphs"][0]["stance"] == ""


def test_worksheet_counts_a_fact_only_when_every_responding_party_answered(case):
    beta = case.party("Beta Ltd", "defendant", "ours")
    one, two = case.para("1"), case.para("2")
    case.answer(one, "admits")
    case.answer(two, "admits")
    case.answer(two, "denies", party=beta)
    sheet = case.sheet(case.acme, beta)
    assert sheet["counts"]["facts_answered"] == 1
    assert [r["stance"] for r in sheet["paragraphs"]] == ["mixed", "mixed"]


@pytest.mark.parametrize(("stance", "basis", "counts_as"), NOT_COUNTED)
def test_page_says_what_each_uncounted_answer_is(case, stance, basis, counts_as):
    case.answer(case.para("1"), stance, basis)
    body = case.page()
    row, party = body["paragraphs"][0], body["answers"]["parties"][0]
    state = "none" if counts_as == "relief" else counts_as
    assert row["responses"][0]["counts_as"] == counts_as
    assert row["standing"] == [{"party_id": case.acme.id, "state": state, "stances": []}]
    assert (party["answered"], party[state]) == (0, 1)


@pytest.mark.parametrize("stance", COUNTED)
def test_page_counts_each_answer_the_party_gave(case, stance):
    case.answer(case.para("1"), stance)
    body = case.page()
    party = body["answers"]["parties"][0]
    assert body["paragraphs"][0]["responses"][0]["counts_as"] == "answered"
    assert party["answered"] == 1 and party["by_stance"] == {s: int(s == stance) for s in COUNTED}


def test_page_counts_facts_only_and_each_main_paragraph_once(case):
    case.para("", kind="heading")
    case.answer(case.para("1"))
    case.para("2")
    case.answer(case.para("2(a)", level=1))
    case.answer(case.para("2(b)", level=1), "denies")
    case.para("3")
    case.answer(case.para("3(a)", level=1))
    case.answer(case.para("3(b)", level=1), "admits", "unreviewed")
    case.answer(case.para("1", part=RELIEF), "opposes")
    body = case.page()
    party = body["answers"]["parties"][0]
    assert (body["answers"]["unit"], body["answers"]["total"]) == ("facts", 3)
    assert (party["answered"], party["to_check"], party["none"]) == (2, 1, 0)
    assert party["by_stance"]["denies"] == 1 and party["by_stance"]["admits"] == 2
    assert [p["label"] for p in body["paragraphs"] if p["counted"]] == ["1", "2", "3"]


def test_a_sub_paragraph_needs_its_own_parts_answered(case):
    case.para("1")
    case.para("1(a)", level=1)
    case.answer(case.para("1(a)(i)", level=2))
    last = case.para("1(a)(ii)", level=2)
    assert case.page()["answers"]["parties"][0]["answered"] == 0
    case.answer(last)
    assert case.page()["answers"]["parties"][0]["answered"] == 1


def test_each_party_is_counted_on_its_own(case):
    beta = case.party("Beta Ltd", "defendant", "ours")
    one, two = case.para("1"), case.para("2")
    case.answer(one, "admits")
    case.answer(two, "denies")
    case.answer(one, "no_knowledge", party=beta)
    parties = case.page()["answers"]["parties"]
    assert [(p["name"], p["answered"], p["none"]) for p in parties] == [("Acme Holdings", 2, 0), ("Beta Ltd", 1, 1)]


def test_without_a_part_that_states_facts_every_main_paragraph_is_counted(case):
    case.answer(case.para("1", part=""))
    case.para("2", part="")
    answers = case.page()["answers"]
    assert (answers["unit"], answers["total"], answers["parties"][0]["answered"]) == ("paragraphs", 2, 1)


def test_orders_sought_in_part_1_are_not_facts(case):
    case.para("1", part="Part 1: Orders sought")
    case.answer(case.para("1", part="Part 2: Factual basis"))
    answers = case.page()["answers"]
    assert (answers["unit"], answers["total"], answers["parties"][0]["answered"]) == ("facts", 1, 1)


def test_no_recorded_answer_gives_no_count(case):
    case.para("1")
    body = case.page()
    assert body["answers"] is None
    assert body["paragraphs"][0]["counted"] is True and body["paragraphs"][0]["standing"] == []


def test_page_gives_no_hint_of_an_answer_read_from_a_hidden_response(case):
    one = case.para("1")
    _hidden_answer(case, one)
    body = case.page()
    assert body["answers"] is None and body["paragraphs"][0]["responses"] == []
    case.answer(case.para("2"), party=case.party("Beta Ltd", "defendant", "ours"))
    assert [p["name"] for p in case.page()["answers"]["parties"]] == ["Beta Ltd"]


def test_the_count_takes_the_same_number_of_queries_for_a_long_pleading(case, django_assert_num_queries):
    case.answer(case.para("1"))
    with CaptureQueriesContext(connection) as short:
        case.page()
    for n in range(2, 30):
        case.answer(case.para(str(n)))
    with django_assert_num_queries(len(short)):
        case.page()


def _listed(case):
    res = case.api.get("/api/proceedings/ans/documents")
    assert res.status_code == 200, res.content
    return {row["id"]: row["answers"] for row in res.json()["items"]}


def test_the_documents_list_shows_the_same_count_as_the_page(case):
    beta = case.party("Beta Ltd", "defendant", "ours")
    one = case.para("1")
    case.answer(one)
    case.answer(case.para("2"), "denies", "unreviewed")
    case.answer(one, "denies", party=beta)
    case.para("1", part=RELIEF)
    listed = _listed(case)[case.family.id]
    assert listed == case.page()["answers"]
    assert (listed["total"], listed["parties"][0]["answered"], listed["parties"][0]["to_check"]) == (2, 1, 1)


def test_the_documents_list_shows_no_count_without_an_answer_this_case_may_see(case):
    _hidden_answer(case, case.para("1"))
    assert set(_listed(case).values()) == {None}


def test_the_documents_list_counts_many_pleadings_in_the_same_number_of_queries(case):
    def another(n):
        family = DocumentFamily.objects.create(
            proceeding=case.proc, display_label=f"Claim {n}", doc_type=case.family.doc_type,
            home_class=case.family.home_class, created_by=case.user,
        )
        version = DocumentFamilyVersion.objects.create(
            family=family, version_number=1, is_current=True, created_by=case.user
        )
        para = ParagraphAnchor.objects.create(
            family_version=version, part=FACTS, label="1", order=1, text="Text", created_by=case.user
        )
        case.answer(para)

    another(0)
    with CaptureQueriesContext(connection) as few:
        _listed(case)
    for n in range(1, 12):
        another(n)
    with CaptureQueriesContext(connection) as many:
        listed = _listed(case)
    assert sum(1 for a in listed.values() if a) == 12
    assert len(many) == len(few)


def _hidden_answer(case, para):
    """An answer whose own paragraph sits in a response held only by another case."""
    other = Proceeding.objects.create(label="Another case", code="other")
    _item, file = _make_evidence(case.user, other, "EV-9001", "Hidden response")
    family = DocumentFamily.objects.create(
        proceeding=case.proc, display_label="Hidden response", doc_type=case.family.doc_type,
        home_class=case.family.home_class, created_by=case.user,
    )
    version = DocumentFamilyVersion.objects.create(
        family=family, version_number=1, created_by=case.user,
        document_version=file,
    )
    source = ParagraphAnchor.objects.create(
        family_version=version, part=FACTS, label="4", order=1, text="Hidden", created_by=case.user
    )
    return case.answer(para, responding_paragraph=source)
