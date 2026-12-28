"""Fixes from the citation check: the source's words, the page, a source. Synthetic data only."""

import io
import uuid
import zipfile

import pytest
from django.utils import timezone
from lxml import etree

from caseorg_core.cases.models import Proceeding
from caseorg_core.review.models import PrivilegeAssessment

from . import services, testing_word, wordfile
from .models import RevisionRendition, WorkingDocument
from .test_citation_check import RAIL, SECOND, check, draft, hide, link, verdicts, word_draft
from .test_source_state import PAGE, new_version, read, source
from .testing import block, client_for, setup_proceedings

W = f"{{{wordfile.W_NS}}}"
WRONG = RAIL.replace("did not", "did")


@pytest.fixture
def user(db, monkeypatch, isolated_vault):
    return setup_proceedings(monkeypatch)


@pytest.fixture
def client(user):
    return client_for(user)


@pytest.fixture
def item(user):
    return source(user, "EV-0801", PAGE, SECOND)


def post(client, doc, row, action=None, code="C1", **more):
    body = {"revision": 1, "key": row["key"], "action": action or row["fixes"][0], "idempotency_key": uuid.uuid4().hex, **more}
    return client.post(f"/api/proceedings/{code}/drafts/{doc.id}/citations/fix", body, format="json")


def fixed(client, doc, action=None, **more):
    [row] = [r for r in check(client, doc)["rows"] if r["fixes"]]
    resp = post(client, doc, row, action, **more)
    assert resp.status_code == 200, resp.content
    return resp.json()


def tracked(doc):
    doc.refresh_from_db()
    with zipfile.ZipFile(io.BytesIO(doc.head.blob.path.read_bytes())) as z:
        root = etree.fromstring(z.read("word/document.xml"))
    return [(el.tag.removeprefix(W), el.get(W + "author"), "".join(t.text for t in el.iter(W + "t", W + "delText")))
            for el in root.iter(W + "del", W + "ins")]


# ------------------------------------------------------------------ the source's words


@pytest.mark.parametrize(("text", "expected"), [
    (f"He wrote “{WRONG}” (EV-0801 p. 1).", f"He wrote “{RAIL}” (EV-0801 p. 1)."),
    ("“The paint cost 1000 dollars” (EV-0801 p. 2)", "“The paint cost 100 dollars” (EV-0801 p. 2)"),
    ("> The owner did agree\n> to the *extra* cost\n\n— EV-0801 p. 1\n\nMine.\n",
     "> The owner did not agree\n> to the *extra* cost\n\n— EV-0801 p. 1\n\nMine.\n"),
])
def test_the_words_of_the_source_go_back_into_a_markdown_draft(client, user, item, text, expected):
    doc = draft(user, "# Title\n\n" + text)
    saved = fixed(client, doc)
    assert saved["content"] == "# Title\n\n" + expected
    assert saved["head_revision"] == 2 and check(client, doc)["counts"]["checked"] == 1
    assert doc.revisions.get(number=1).text == "# Title\n\n" + text, "the revision before it is kept"


def test_a_linked_passage_gets_its_words_back(client, user, item):
    doc = draft(user, f"> {WRONG}\n", links=[link(item, RAIL)])
    assert fixed(client, doc)["links"][0]["status"] == "source-linked"


def test_in_word_it_is_a_tracked_change_of_the_quotation_check(client, user, item):
    doc = word_draft(user, lambda d: d.add_paragraph(f"He wrote “{WRONG}” (EV-0801 p. 1)."))
    first = doc.head
    RevisionRendition.objects.create(revision=first, blob=first.blob, source_sha256=first.blob.sha256, converter="x",
                                     page_count=1, created_by=user)
    before = first.blob.path.read_bytes()
    saved = fixed(client, doc)
    assert tracked(doc) == [("ins", "Quotation check", "not ")]
    assert check(client, doc)["counts"]["checked"] == 1
    assert saved["revision"]["frozen_pdf"] is None and saved["review"]["comments"] == 1
    old = doc.revisions.get(number=1)
    assert old.renditions.count() == 1 and old.blob.path.read_bytes() == before, "a frozen PDF and its file stay"


def test_the_words_of_a_source_that_does_not_open_here_are_never_put_in(client, user, item):
    for i, kind in enumerate(("trashed", "sealed", "revoked")):
        other = source(user, f"EV-082{i}", PAGE)
        label = other.evidence_item.label
        doc = draft(user, f"“{WRONG}” ({label} p. 1)")
        [row] = check(client, doc)["rows"]
        assert row["fixes"] == ["use_source_words"]
        hide(kind, user, other)
        assert check(client, doc)["rows"][0]["fixes"] == []
        resp = post(client, doc, row)
        assert resp.status_code == 409 and "railing" not in str(resp.content), kind
        assert doc.revisions.count() == 1


def test_a_draft_that_moved_on_is_refused_and_keeps_no_branch(client, user, item):
    doc = draft(user, f"“{WRONG}” (EV-0801 p. 1)")
    [row] = check(client, doc)["rows"]
    services.save_content(document_id=doc.id, user=user, content="Something else.", parent_number=1,
                          idempotency_key=uuid.uuid4().hex)
    resp = post(client, doc, row)
    assert resp.status_code == 409 and "changed" in resp.json()["detail"]
    assert doc.revisions.count() == 2


def test_the_same_request_twice_changes_once(client, user, item):
    doc = draft(user, f"“{WRONG}” (EV-0801 p. 1)")
    [row] = check(client, doc)["rows"]
    key = uuid.uuid4().hex
    a, b = (post(client, doc, row, idempotency_key=key) for _ in range(2))
    assert (a.status_code, b.status_code) == (200, 200) and b.json()["replayed"] is True
    assert doc.revisions.count() == 2


def test_refusals_say_why(client, user, item):
    doc = draft(user, f"“{WRONG}” (EV-0801 p. 1)")
    [row] = check(client, doc)["rows"]
    assert post(client, doc, row, "set_source", source={"label": "EV-0801", "version": 1}).status_code == 409
    assert post(client, doc, row, "something").status_code == 400
    assert post(client, doc, row, code="C2").status_code == 404
    WorkingDocument.objects.filter(pk=doc.pk).update(archived_at=timezone.now())
    assert "archived" in post(client, doc, row).json()["detail"]
    client.logout()
    assert post(client, doc, row).status_code in (401, 403)


def test_formatting_inside_the_change_is_not_cut(client, user, item):
    text = "“The owner did certainly *really agree* to the extra cost of the railing” (EV-0801 p. 1)"
    doc = draft(user, text)
    resp = post(client, doc, check(client, doc)["rows"][0])
    assert resp.status_code == 422 and "yourself" in resp.json()["detail"]
    assert doc.revisions.count() == 1


def test_a_quotation_in_a_word_footnote_is_refused_in_plain_words(client, user, item):
    data = testing_word.build()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    note = testing_word.FOOTNOTES[0].encode()
    parts["word/footnotes.xml"] = parts["word/footnotes.xml"].replace(note, f"“{WRONG}” (EV-0801 p. 1)".encode())
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, part in parts.items():
            z.writestr(name, part)
    doc = services.create_document(
        proceeding=Proceeding.objects.get(code="C1"), user=user, title="Zephyr", document_format="docx",
        content=wordfile.extract_text(buf.getvalue()), origin=WorkingDocument.Origin.BLANK, data=buf.getvalue())
    [row] = [r for r in check(client, doc)["rows"] if r["reason"] == "changed_words"]
    resp = post(client, doc, row)
    assert resp.status_code == 422 and "footnote" in resp.json()["detail"]


# ------------------------------------------------------------------ the page


@pytest.mark.parametrize(("text", "expected"), [
    (f"“{RAIL}” (EV-0801 p. 2)", f"“{RAIL}” (EV-0801 p. 1)"),
    (f"“{RAIL}” (EV-0801 v1, PDF page 2)", f"“{RAIL}” (EV-0801 v1, PDF page 1)"),
    (f"See EV-0801 p. 2. “{RAIL}” (EV-0801 p. 2)", f"See EV-0801 p. 2. “{RAIL}” (EV-0801 p. 1)"),
    (f"“{RAIL}” ([EV-0801 p. 2](/c/C1/read/EV-0801?v=1&page=2))", f"“{RAIL}” ([EV-0801 p. 1](/c/C1/read/EV-0801?v=1&page=1))"),
    (f"“{RAIL}” ([the minutes](/c/C1/read/EV-0801?v=1&page=2&anchor=9))",
     f"“{RAIL}” ([the minutes](/c/C1/read/EV-0801?v=1&page=1))"),
])
def test_the_page_is_changed_to_where_the_words_are(client, user, item, text, expected):
    doc = draft(user, text)
    assert fixed(client, doc, "use_page")["content"] == expected
    assert check(client, doc)["counts"]["mismatch"] == 0


def test_words_over_two_pages(client, user):
    source(user, "EV-0811", "One.", "The gardener planted seven", "oak trees near the gate.")
    doc = draft(user, "“gardener planted seven oak trees near the gate” (EV-0811 p. 1)")
    assert fixed(client, doc, "use_page")["content"].endswith("(EV-0811 pp. 2–3)")
    assert check(client, doc)["counts"]["checked"] == 1


def test_the_page_in_a_word_draft(client, user, item):
    doc = word_draft(user, lambda d: d.add_paragraph(f"“{RAIL}” (EV-0801 p. 2)."))
    fixed(client, doc, "use_page")
    assert tracked(doc) == [("del", "Quotation check", "2"), ("ins", "Quotation check", "1")]


def test_a_label_that_two_quotations_share_is_left_to_the_person(client, user, item):
    [row] = check(client, draft(user, f"“{RAIL}” and “the railing was painted green” (EV-0801 p. 2)"))["rows"]
    assert row["reason"] == "other_page" and row["fixes"] == []


# ------------------------------------------------------------------ a source


@pytest.mark.parametrize(("text", "expected"), [
    ("He paid [source needed].", "He paid ([EV-0801 p. 2](/c/C1/read/EV-0801?v=1&page=2))."),
    ("He paid (\\[source needed\\]).", "He paid ([EV-0801 p. 2](/c/C1/read/EV-0801?v=1&page=2))."),
])
def test_a_source_in_place_of_the_marker_is_linked(client, user, item, text, expected):
    doc = draft(user, text)
    saved = fixed(client, doc, source={"label": "EV-0801", "version": 1, "page": 2})
    assert saved["content"] == expected
    assert [(x["label"], x["page_start"], x["original_quote"]) for x in saved["links"]] == [("EV-0801", 2, "")]
    body = check(client, doc)
    assert verdicts(body) == [("link", "checked", "found")] and body["unused"] == []


def test_a_source_for_a_quotation_is_compared_and_kept(client, user, item):
    source(user, "EV-0802", "Other words.")
    lone = "the railing was *painted* green in April"
    doc = draft(user, f"See EV-0802.\n\nHe says “{lone}”, and so on.")
    saved = fixed(client, doc, source={"label": "EV-0801", "version": 1, "page": 2})
    assert "April” ([EV-0801 p. 2](/c/C1/read/EV-0801?v=1&page=2)), and so on." in saved["content"]
    assert saved["links"][0]["original_quote"] == "The railing was painted green in April"
    assert check(client, doc)["counts"] == {"checked": 2, "to_check": 0, "needs_source": 0, "mismatch": 0}


def test_a_source_in_a_word_draft_and_a_saved_passage_of_an_earlier_version(client, user, item):
    anchor = services.ensure_block_anchor(block=block("EV-0801", 1), quote=RAIL, user=user)
    new_version(user, item, PAGE)
    doc = word_draft(user, lambda d: d.add_paragraph("He refused [source needed]."))
    saved = fixed(client, doc, source={"anchor_id": anchor.id})
    assert tracked(doc) == [("del", "Quotation check", "[source needed]"), ("ins", "Quotation check", "(EV-0801 v1 p. 1)")]
    assert (saved["links"][0]["anchor_id"], saved["links"][0]["version"]) == (anchor.id, 1)


def test_a_source_not_for_court_then_blocks_sharing(client, user, item):
    PrivilegeAssessment.objects.create(item=item.evidence_item, state="asserted", reviewer=user, reviewed_at=timezone.now())
    doc = draft(user, "He paid [source needed].")
    assert client.get(f"/api/proceedings/C1/drafts/{doc.id}").json()["uses"]["export_shared"]["allowed"] is True
    saved = fixed(client, doc, source={"label": "EV-0801", "version": 1})
    assert saved["uses"]["export_shared"]["allowed"] is False


def test_a_source_not_allowed_here_and_an_unknown_one_get_the_same_answer(client, user, item):
    source(user, "EV-0810", PAGE, code="C2")
    anchor = services.ensure_block_anchor(block=block("EV-0810", 1, "C2"), quote=RAIL, user=user)
    doc = draft(user, "He paid [source needed].")
    [row] = check(client, doc)["rows"]
    answers = [post(client, doc, row, source=s) for s in (
        {"label": "EV-0810", "version": 1}, {"label": "EV-0899", "version": 1}, {"anchor_id": anchor.id},
        {"anchor_id": 999999}, {"label": "EV-0801", "version": 7})]
    assert {(a.status_code, a.json()["detail"]) for a in answers} == {(404, "That source does not open from this case.")}
    assert post(client, doc, row, source={"label": "EV-0801", "version": 1, "page": 9}).json()["detail"] == "EV-0801 has 2 pages."
    assert post(client, doc, row).status_code == 400
    assert doc.revisions.count() == 1


def test_a_source_already_linked_is_not_linked_twice(client, user, item):
    doc = draft(user, f"> {RAIL}\n\nHe paid [source needed].", links=[link(item, RAIL)])
    assert len(fixed(client, doc, source={"label": "EV-0801", "version": 1, "page": 1})["links"]) == 1


def test_text_read_again_does_not_offer_a_fix(client, user, item):
    doc = draft(user, f"> {RAIL}\n", links=[link(item, PAGE)])
    read(item, PAGE.replace("did not agree", "did nol agree"), SECOND)
    assert check(client, doc)["rows"][0]["fixes"] == []
