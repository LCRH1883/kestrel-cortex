"""The decision text endpoint and citing a paragraph of it: scope, states, paging, and real files (made up)."""

import io
import json

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from caseorg_legal.arguments.legal_fixtures import world  # noqa: F401 - pytest fixture
from caseorg_core.citations.testing import grant, make_source
from caseorg_core.documents.models import DocumentVersion, UseGrant
from caseorg_core.extraction.fixtures import text_image
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.extraction.tests import ingest, process
from caseorg_core.review.models import Restriction

from . import decision_text
from .models import Authority, AuthorityPinpoint

SECRET = "the tenant kept the brass key"


@pytest.fixture(autouse=True)
def fresh_cache():
    decision_text._cache.clear()


def body(n, words="The parties disagree about the lease and what was said about it in the spring."):
    return f"[{n}] {words}"


def decision(world, pages, label="EV-9300", **fields):
    item, version, _ = make_source(world["user"], world["C1"], label, [(p, "embedded") for p in pages])
    authority = Authority.objects.create(
        style_of_cause="Ames v. Birch (synthetic)", neutral_citation="2031 BCSC 9931", evidence_item=item,
        created_by=world["user"], is_synthetic=True, **fields)
    return authority, version


def get(world, authority, code="C1", query=""):
    resp = world["client"].get(f"/api/proceedings/{code}/authorities/{authority.id}/text{query}")
    assert resp.status_code == 200, resp.content
    return resp.json()


def numbers(out):
    return [p["number"] for p in out["paragraphs"] if p["state"] == "read"]


# ------------------------------------------------------------------ what is shown


def test_paragraphs_text_and_pins(world):
    pages = ["Ames v. Birch\n" + "\n".join(body(n) for n in range(1, 4)), "\n".join(body(n) for n in range(4, 7))]
    authority, _ = decision(world, pages)
    pin = AuthorityPinpoint.objects.create(authority=authority, start="3", end="4", proposition="x",
                                           created_by=world["user"])
    out = get(world, authority)
    assert (out["state"], out["counts"], out["last_number"]) == ("numbered", {"read": 6, "check": 0}, 6)
    assert out["copy"] == {"label": "EV-9300", "version": 1, "latest_version": 1, "kind": "pdf", "ocr": False,
                           "unofficial": False}
    before, *rest = out["paragraphs"]
    assert before["state"] == "text" and before["parts"][0]["text"].strip() == "Ames v. Birch"
    assert numbers(out) == list("123456") and rest[3]["page"] == 2
    part = rest[0]["parts"][0]
    assert part["text"].startswith("The parties") and pages[0][part["start"]:part["end"]] == part["text"]
    assert out["pins"] == [{"id": pin.id, "keys": [rest[2]["key"], rest[3]["key"]]}]


def test_an_unsure_number_is_never_sent_as_a_number(world):
    authority, _ = decision(world, ["\n".join([*(body(n) for n in range(1, 5)), "Its number was lost.",
                                               *(body(n) for n in range(6, 20))])])
    out = get(world, authority)
    assert out["state"] == "partly" and out["counts"] == {"read": 17, "check": 1}
    unsure = next(p for p in out["paragraphs"] if p["state"] == "check")
    assert (unsure["number"], unsure["reason"], unsure["read_as"]) == ("", "gap", "4")


def test_a_copy_without_numbers_comes_page_by_page(world):
    authority, _ = decision(world, ["The defendant had the letter.", "The damages are another matter."])
    out = get(world, authority)
    assert out["state"] == "none" and out["pins"] == []
    assert [(p["state"], p["number"], p["page"]) for p in out["paragraphs"]] == [("text", "", 1), ("text", "", 2)]


def test_no_copy(world):
    authority = Authority.objects.get(neutral_citation="2008 SCC 8")
    out = get(world, authority)
    assert out["state"] == "no_copy" and out["copy"] is None and out["paragraphs"] == []


@pytest.mark.parametrize("status, reading", [("pending", "waiting"), ("running", "waiting"), ("failed", "failed"),
                                             ("needs_review", "failed")])
def test_text_not_ready(world, status, reading):
    authority, version = decision(world, [body(1)])
    version.extraction_runs.update(status=status)
    out = get(world, authority)
    assert (out["state"], out["reading"], out["paragraphs"]) == ("not_ready", reading, [])


def test_a_new_reading_is_used_and_a_waiting_one_is_not(world):
    authority, version = decision(world, ["\n".join(body(n) for n in range(1, 5))])
    first = get(world, authority)["run_id"]
    ExtractionRun.objects.create(version=version, generation=2, profile="test", status="pending")
    assert get(world, authority)["run_id"] == first
    make_source(world["user"], world["C1"], "EV-9300", [("\n".join(body(n) for n in range(1, 8)), "embedded")])
    out = get(world, authority)
    assert out["run_id"] != first and len(numbers(out)) == 7


def test_versions(world):
    authority, _ = decision(world, ["\n".join(body(n) for n in range(1, 5))])
    make_source(world["user"], world["C1"], "EV-9300",
                [("\n".join(body(n) for n in range(1, 9)), "embedded")], blob_seed="second")
    newest, older = get(world, authority), get(world, authority, query="?version=1")
    assert (newest["copy"]["version"], len(numbers(newest))) == (2, 8)
    assert (older["copy"]["version"], older["copy"]["latest_version"], len(numbers(older))) == (1, 2, 4)
    assert get(world, authority, query="?version=7")["state"] == "hidden"
    assert world["client"].get(f"/api/proceedings/C1/authorities/{authority.id}/text?version=x").status_code == 404


# ------------------------------------------------------------------ who may read it


def assert_nothing_told(out):
    assert out["state"] == "hidden"
    assert out["copy"] is out["counts"] is out["run_id"] is out["last_number"] is None
    assert out["paragraphs"] == out["pins"] == [] and out["has_more"] is False
    assert "EV-9300" not in json.dumps(out) and SECRET not in json.dumps(out)


def secret_decision(world):
    authority, version = decision(world, ["\n".join([*(body(n) for n in range(1, 5)), body(5, SECRET)])])
    AuthorityPinpoint.objects.create(authority=authority, start="5", proposition="x", created_by=world["user"])
    assert SECRET in json.dumps(get(world, authority))  # and it is now in the cache
    return authority, version


def test_another_case_is_told_nothing(world):
    authority, _ = secret_decision(world)
    assert_nothing_told(get(world, authority, code="C2"))
    assert_nothing_told(get(world, authority, code="C2", query="?version=1"))


def test_a_case_it_is_also_used_in_reads_it(world):
    authority, version = secret_decision(world)
    grant(world["user"], world["C2"], version.evidence_item, version.blob)
    assert SECRET in json.dumps(get(world, authority, code="C2"))


@pytest.mark.parametrize("how", ["seal", "revoke"])
def test_a_copy_hidden_later_is_hidden_at_once(world, how):
    authority, version = secret_decision(world)
    if how == "seal":
        Restriction.objects.create(item=version.evidence_item, category=Restriction.Category.SEALED,
                                   created_by=world["user"])
    else:
        UseGrant.objects.filter(acquisition__evidence_item=version.evidence_item).update(
            status=UseGrant.Status.REVOKED)
    assert_nothing_told(get(world, authority))


def test_signed_out(world):
    authority, _ = secret_decision(world)
    world["client"].logout()
    resp = world["client"].get(f"/api/proceedings/C1/authorities/{authority.id}/text")
    assert resp.status_code in (401, 403) and SECRET.encode() not in resp.content


# ------------------------------------------------------------------ long decisions


def test_paging_covers_everything_once(world, monkeypatch):
    monkeypatch.setattr(decision_text, "PAGE_SIZE", 10)
    authority, _ = decision(world, ["Ames v. Birch\n" + "\n".join(body(n) for n in range(1, 26))])
    seen, after = [], ""
    for _ in range(9):
        out = get(world, authority, query=f"?after={after}")
        assert out["counts"] == {"read": 25, "check": 0} and out["last_number"] == 25
        seen += numbers(out)
        after = out["paragraphs"][-1]["key"]
        if not out["has_more"]:
            break
    assert seen == [str(n) for n in range(1, 26)]


def test_the_number_of_queries_does_not_grow(world):
    small, _ = decision(world, ["\n".join(body(n) for n in range(1, 5))])
    item, *_ = make_source(world["user"], world["C1"], "EV-9301", [
        ("\n".join(body(n) for n in range(a, a + 20)), "embedded") for a in range(1, 401, 20)])
    big = Authority.objects.create(style_of_cause="Long v. Short (synthetic)", neutral_citation="2031 BCSC 9932",
                                   evidence_item=item, created_by=world["user"], is_synthetic=True)
    for n in range(1, 30):
        AuthorityPinpoint.objects.create(authority=big, start=str(n), proposition="x", created_by=world["user"])
    counts = []
    for authority in (small, big, big):
        with CaptureQueriesContext(connection) as q:
            get(world, authority)
        counts.append(len(q))
    assert counts[0] == counts[1] == counts[2]


# ------------------------------------------------------------------ files a person imports


def test_a_made_up_pdf(world):
    """Set like a judgment: a header and page number on each page, wrapped lines, an indented quotation."""
    from fpdf import FPDF

    class Judgment(FPDF):
        def header(self):
            self.set_font("Times", size=9)
            self.cell(0, 8, text="2031 BCSC 9940 (synthetic)", new_x="LMARGIN", new_y="NEXT")

        def footer(self):
            self.set_y(-15)
            self.cell(0, 8, text=str(self.page_no()), align="C")

    doc = Judgment(format="Letter")
    doc.add_page()
    doc.set_font("Times", size=12)
    long = ("The owner wrote on 3 May and again on 17 May. Neither letter was answered before the work was stopped, "
            "and the manager's own records show that both of them arrived at the office. ") * 2
    for n in range(1, 21):
        doc.multi_cell(0, 6, text=f"[{n}]  {long}", new_x="LMARGIN", new_y="NEXT")
        doc.ln(3)
        if n == 8:  # another decision's paragraph 9, quoted between our 8 and our 9
            doc.set_x(45)
            doc.multi_cell(130, 6, text="[9]  A manager who says nothing leaves the question where it was.",
                           new_x="LMARGIN", new_y="NEXT")
            doc.ln(3)
    version = ingest(world["user"], bytes(doc.output()), "ames-v-birch.pdf")
    assert process(version).status == ExtractionRun.Status.READY
    authority = Authority.objects.create(style_of_cause="Ames v. Birch (synthetic)", evidence_item=version.evidence_item,
                                         created_by=world["user"], is_synthetic=True)
    out = get(world, authority)
    assert out["copy"]["kind"] == "pdf" and not out["copy"]["ocr"]
    words = {p["number"]: p["parts"][0]["text"] for p in out["paragraphs"] if p["state"] == "read"}
    assert all(text.startswith("The owner wrote") for text in words.values())  # never the quoted one
    assert set(words) == {str(n) for n in range(1, 21)}


def test_a_made_up_scan(world):
    """Pictures of pages, read by OCR. What is sure must be right; the rest may be unsure."""
    from fpdf import FPDF

    said = {n: word for n, word in enumerate(
        ["harbour", "kettle", "ladder", "marble", "needle", "orchard", "pencil", "quarry", "ribbon", "saddle",
         "timber", "umbrella"], 1)}
    doc = FPDF(unit="pt", format=(612, 792))
    for first in (1, 5, 9):
        lines = [x for n in range(first, first + 4)
                 for x in (f"[{n}] The witness spoke of the {said[n]} and", "of nothing else on that day.", "")]
        doc.add_page()
        doc.image(io.BytesIO(text_image(lines, size=(1275, 1650), dpi=(150, 150))), x=0, y=0, w=612)
    version = ingest(world["user"], bytes(doc.output()), "scan-of-a-judgment.pdf")
    assert version.kind == DocumentVersion.Kind.PDF
    assert process(version).status == ExtractionRun.Status.READY
    authority = Authority.objects.create(style_of_cause="Scan v. Birch (synthetic)", evidence_item=version.evidence_item,
                                         created_by=world["user"], is_synthetic=True)
    out = get(world, authority)
    assert out["copy"]["ocr"] is True
    sure = [p for p in out["paragraphs"] if p["state"] == "read"]
    assert len(sure) >= 8
    assert all(said[int(p["number"])] in p["parts"][0]["text"] for p in sure)


# ------------------------------------------------------------------ a citation without a saved pinpoint


def cite(world, authority, query, code="C1"):
    return world["client"].get(f"/api/proceedings/{code}/cite/format?authority={authority.id}&{query}")


def test_cite_a_paragraph_without_saving(world):
    authority, _ = decision(world, ["\n".join([*(body(n) for n in range(1, 5)), "Its number was lost.",
                                               *(body(n) for n in range(6, 20))])])
    one = cite(world, authority, "pin_start=7").json()
    assert one["text"] == "Ames v Birch (synthetic), 2031 BCSC 9931 at para 7"
    assert one["url"] == f"/c/C1/authorities?id={authority.id}&para=7"
    both = cite(world, authority, "pin_start=7&pin_end=9").json()
    assert both["text"].endswith("at paras 7–9") and both["url"].endswith("&para=7-9")
    # 4 may hold two paragraphs and 5 is not printed: refused until the person types the number.
    for query in ("pin_start=4", "pin_start=5", "pin_start=3&pin_end=4", "pin_start=99"):
        assert cite(world, authority, query).status_code == 409, query
    assert cite(world, authority, "pin_start=4&typed=1").json()["text"].endswith("at para 4")
    assert not authority.pinpoints.exists()


def test_a_page_is_always_typed(world):
    authority, _ = decision(world, ["The defendant had the letter."], reporter_citation="(1961), 99 X.R. 410")
    assert cite(world, authority, "pin_kind=page&pin_start=1").status_code == 409
    assert cite(world, authority, "pin_kind=page&pin_start=412&typed=1").json()["text"].endswith("at 412")


def test_a_number_read_in_a_hidden_copy_is_not_confirmed(world):
    """C2 must not learn which numbers the copy in C1 has."""
    authority, _ = secret_decision(world)
    here, nowhere = (cite(world, authority, f"pin_start={n}", code="C2") for n in (2, 77))
    assert here.status_code == nowhere.status_code == 409 and here.json() == nowhere.json()


@pytest.mark.parametrize("query", ["pin_start=7%20and%208&typed=1", "pin_start=<b>&typed=1", "pin_start=9&pin_end=7",
                                   "pin_kind=line&pin_start=7"])
def test_bad_numbers(world, query):
    authority, _ = decision(world, ["\n".join(body(n) for n in range(1, 12))])
    assert cite(world, authority, query).status_code == 400
