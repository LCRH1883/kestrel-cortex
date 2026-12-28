"""The citation check of a saved draft. Synthetic data only."""

import io
import uuid
import zipfile

import docx
import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import EvidenceItem
from caseorg_core.review.models import PrivilegeAssessment, Restriction

from . import citation_check, citation_sources, cited_text, services
from .models import WorkingDocument
from .test_source_state import PAGE, new_version, read, save, source
from .testing import client_for, revoke, setup_proceedings

SECOND = "The railing was painted green in April.\nThe paint cost 100 dollars and was not refunded."
RAIL = "The owner did not agree to the extra cost of the railing."


@pytest.fixture
def user(db, monkeypatch, isolated_vault):
    return setup_proceedings(monkeypatch)


@pytest.fixture
def client(user):
    return client_for(user)


@pytest.fixture
def item(user):
    """EV-0801 in C1: two pages."""
    return source(user, "EV-0801", PAGE, SECOND)


def draft(user, text, code="C1", links=()):
    return services.create_document(
        proceeding=Proceeding.objects.get(code=code), user=user, title="Zephyr", content=text,
        origin=WorkingDocument.Origin.BLANK, links=list(links))


def link(version, quote, page=1, position=1, **more):
    return {"position": position, "version": version, "page_start": page, "page_end": page, "origin": "embedded",
            "original_quote": quote, "run": version.extraction_runs.first(), **more}


def check(client, doc, code="C1"):
    doc_id = doc["id"] if isinstance(doc, dict) else doc.id
    resp = client.get(f"/api/proceedings/{code}/drafts/{doc_id}/citations")
    assert resp.status_code == 200, resp.content
    body = resp.json()
    if body["state"] == "ok":
        assert sum(body["counts"].values()) == body["total"] == len(body["rows"])
        assert len({r["key"] for r in body["rows"]}) == len(body["rows"])
    return body


def verdicts(body):
    return [(r["kind"], r["state"], r["reason"]) for r in body["rows"]]


# ------------------------------------------------------------------ labels, links and the marker


@pytest.mark.parametrize(("text", "expected"), [
    ("The owner refused (EV-0801 p. 1).", ("checked", "found")),
    ("The owner refused (EV-0801).", ("checked", "found")),
    (f"“{RAIL}” (EV-0801 p. 1)", ("checked", "same_words")),
    (f"“{RAIL}” (EV-0801)", ("checked", "same_words")),
    ("EV-0801 p. 1 says “the owner did not agree to the extra cost”.", ("checked", "same_words")),
    (f"> {RAIL}\n\n— EV-0801 v1, PDF p. 1", ("checked", "same_words")),
    (f"> {RAIL} (EV-0801, p. 1)", ("checked", "same_words")),
    (f"> {RAIL}\n> — EV-0801 p. 1", ("checked", "same_words")),
    ("As EV-0801 p. 1 records:\n\n> " + RAIL, ("checked", "same_words")),
    ("“The owner … agree to the extra cost” (EV-0801 p. 1)", ("to_check", "negation_left_out")),
    ("“The contractor asked … on Friday” (EV-0801 p. 1)", ("checked", "marked_changes")),
    ("“[T]he owner did not agree” (EV-0801 p. 1)", ("checked", "marked_changes")),
    ("“The owner did agree to the extra cost of the railing” (EV-0801 p. 1)", ("mismatch", "changed_words")),
    ("“The paint cost 1000 dollars” (EV-0801 p. 2)", ("mismatch", "changed_words")),
    (f"“{RAIL}” (EV-0801 p. 2)", ("mismatch", "other_page")),
    (f"“{RAIL}” (EV-0801 pp. 1–2)", ("checked", "same_words")),
    ("“The next meeting is on 12 March 2024. The railing was painted green” (EV-0801 p. 1)", ("checked", "same_words")),
    ("“the heating never worked during the whole winter” (EV-0801 p. 1)", ("to_check", "quote_not_found")),
    ("The “Railing Works” were late (EV-0801 p. 1).", ("checked", "short_words")),
    ("See EV-0801 p. 9.", ("to_check", "page_missing")),
    ("See EV-0899 p. 1.", ("to_check", "does_not_open")),
    ("The date is missing [source needed].", ("needs_source", "marker")),
])
def test_one_citation(client, user, item, text, expected):
    body = check(client, draft(user, "# Title\n\n" + text + "\n"))
    assert [(r["state"], r["reason"]) for r in body["rows"]] == [expected]


def test_a_changed_quotation_shows_both_wordings_and_where(client, user, item):
    [row] = check(client, draft(user, "“The owner did agree to the extra cost” (EV-0801 p. 1)"))["rows"]
    assert row["negation"] is True and row["label"] == "EV-0801" and row["page_label"] == "PDF p. 1"
    assert row["source_words"] == "The owner did not agree to the extra cost"
    assert {"kind": "source", "text": "not"} in row["diff"]
    assert row["open_url"] == "/c/C1/read/EV-0801?v=1&page=1"
    [row] = check(client, draft(user, f"“{RAIL}” (EV-0801 p. 2)"))["rows"]
    assert row["found_page"] == 1


def test_a_link_and_the_words_around_it_are_one_citation(client, user, item):
    text = ("Refused [EV-0801 p.1 · Minutes](/c/C1/read/EV-0801?v=1&page=1), "
            "painted [the paint note](/c/C1/evidence/EV-0801) p. 2 and [a page](https://x.invalid/a).")
    body = check(client, draft(user, text))
    assert verdicts(body) == [("link", "checked", "found")] * 2
    assert [r["page_label"] for r in body["rows"]] == ["PDF p. 1", "PDF p. 2"]


def test_two_quotations_go_to_their_own_reference(client, user, item):
    source(user, "EV-0802", "The gardener planted seven oak trees near the gate.")
    after = "“The railing was painted green” (EV-0801 p. 2) and “planted seven oak trees” (EV-0802 p. 1)."
    before = "EV-0801 p. 2 says “the railing was painted green in April”. EV-0802 p. 1 says “planted seven oak trees”."
    for text in (after, before):
        assert verdicts(check(client, draft(user, text))) == [("label", "checked", "same_words")] * 2, text


def test_the_worst_of_two_quotations_counts_once(client, user, item):
    text = "“The railing was painted green” and “the paint cost 200 dollars” (EV-0801 p. 2)"
    [row] = check(client, draft(user, text))["rows"]
    assert row["state"] == "mismatch" and "200" in row["draft_words"]


def test_a_quotation_without_a_source(client, user, item):
    lone = "“the balcony was never inspected by anyone at all”"
    assert check(client, draft(user, f"He says {lone}."))["total"] == 0, "a list of questions is left alone"
    body = check(client, draft(user, f"He says {lone}.\n\nThe owner refused (EV-0801 p. 1)."))
    assert verdicts(body) == [("quotation", "needs_source", "no_source"), ("label", "checked", "found")]
    beside_link = f"He says {lone} ([a page](https://x.invalid/a)).\n\nThe owner refused (EV-0801 p. 1)."
    assert verdicts(check(client, draft(user, beside_link))) == [("label", "checked", "found")]


def test_headings_code_and_look_alikes_are_not_citations(client, user, item):
    text = ("## EV-0801 · Minutes · PDF p. 1\n\nISO-9001 and COVID-19 and P-0001 apply; see http://x.invalid/EV-0801.\n\n"
            "```\nEV-0801\n```\n")
    assert check(client, draft(user, text)) == {
        "revision": 1, "state": "ok", "total": 0, "scanned": 0, "rows": [], "unused": [], "truncated": False,
        "counts": {"checked": 0, "to_check": 0, "needs_source": 0, "mismatch": 0}}


def test_an_earlier_number_still_opens_the_file(client, user, item):
    item.evidence_item.label_aliases.create(proceeding=item.evidence_item.proceeding, label="EV-0701")
    [row] = check(client, draft(user, f"“{RAIL}” (EV-0701 p. 1)"))["rows"]
    assert (row["state"], row["label"]) == ("checked", "EV-0801")


def test_words_read_from_a_scan_are_pointed_out(client, user):
    source(user, "EV-0803", PAGE, origin="ocr")
    body = check(client, draft(user, f"“{RAIL}” (EV-0803 p. 1) and “{RAIL}” (EV-0803)"))
    assert [r["scanned"] for r in body["rows"]] == [True, True] and body["scanned"] == 2
    assert body["counts"]["checked"] == 2


def test_a_file_whose_text_was_not_read_yet(client, user, item):
    item.extraction_runs.all().delete()
    body = check(client, draft(user, f"“{RAIL}” (EV-0801 p. 1). Later (EV-0801)."))
    assert [(r["state"], r["reason"]) for r in body["rows"]] == [("to_check", "no_text"), ("checked", "found")]


# ------------------------------------------------------------------ linked passages


def test_a_passage_and_the_label_beside_it_are_one_citation(client, user, item):
    text = f"> {RAIL}\n\n— EV-0801 v1, PDF p. 1\n\nThe paint (EV-0801 p. 2)."
    body = check(client, draft(user, text, links=[link(item, RAIL)]))
    assert verdicts(body) == [("passage", "checked", "same_words"), ("label", "checked", "found")]


def test_other_words_beside_the_same_label_are_still_compared(client, user, item):
    text = "“The contractor asked for payment on Friday” and “the owner did agree to the extra cost” (EV-0801 p. 1)"
    body = check(client, draft(user, text, links=[link(item, "The contractor asked for payment on Friday.")]))
    assert verdicts(body) == [("passage", "checked", "same_words"), ("label", "mismatch", "changed_words")]


def test_deleted_trimmed_and_changed_passages(client, user, item):
    links = [link(item, PAGE), link(item, SECOND, page=2, position=2)]
    trimmed = check(client, draft(user, f"> {RAIL}\n", links=links))
    assert verdicts(trimmed) == [("passage", "checked", "same_words")]
    assert [u["page_label"] for u in trimmed["unused"]] == ["PDF p. 2"]
    changed = check(client, draft(user, f"> {RAIL.replace('did not', 'did')}\n", links=links))
    assert verdicts(changed) == [("passage", "mismatch", "changed_words")] and changed["rows"][0]["negation"]
    gone = check(client, draft(user, "The owner refused to pay more.\n", links=links))
    assert gone["total"] == 0 and len(gone["unused"]) == 2


def test_a_page_quoted_twice_with_one_quotation_changed(client, user, item):
    """The part that is still right must not hide the part that is not."""
    source(user, "EV-0812", "Something else.")
    wrong = RAIL.replace("did not", "did")
    first = "> The contractor asked for payment on Friday.\n\nMy own words.\n\n"
    both = draft(user, f"{first}> {wrong}\n", links=[link(item, PAGE)])
    assert verdicts(check(client, both)) == [("passage", "mismatch", "changed_words")]
    twice = draft(user, f"{first}> {wrong}\n", links=[link(item, PAGE), link(item, PAGE, position=2)])
    assert check(client, twice)["counts"]["mismatch"] == 1, "one changed quotation, one mismatch"
    # A changed copy that names another file is that file's quotation.
    other = draft(user, f"{first}> {wrong}\n\n— EV-0812 p. 1\n", links=[link(item, PAGE)])
    assert verdicts(check(client, other))[0] == ("passage", "checked", "same_words")


def test_more_of_the_page_than_the_passage_held_is_still_the_source(client, user, item):
    links = [link(item, "The owner did not agree to the extra cost")]
    wider = f"> {RAIL} The next meeting is on 12 March 2024.\n"
    assert verdicts(check(client, draft(user, wider, links=links))) == [("passage", "checked", "same_words")]


def test_two_passages_run_together(client, user, item):
    links = [link(item, PAGE), link(item, SECOND, page=2, position=2)]
    text = f"> {PAGE}\n>\n> The railing was painted green in April.\n".replace("\n", "\n> ").replace("> > ", "> ")
    body = check(client, draft(user, text, links=links))
    assert {r["state"] for r in body["rows"]} == {"checked"}, body["rows"]


def test_text_read_again(client, user, item):
    links = [link(item, PAGE)]
    doc = draft(user, f"> {RAIL}\n", links=links)
    read(item, PAGE.upper(), SECOND)
    assert verdicts(check(client, doc)) == [("passage", "checked", "same_words")], "the same words still stand there"
    read(item, PAGE.replace("did not agree", "did nol agree"), SECOND)
    assert verdicts(check(client, doc)) == [("passage", "to_check", "read_again")]


def test_a_saved_passage_read_again_agrees_with_the_reader(client, user, item):
    from caseorg_core.citations import review_state

    from .testing import block

    anchor = services.ensure_block_anchor(block=block("EV-0801", 1), quote=RAIL, user=user)
    doc = draft(user, f"> {RAIL}\n", links=[link(item, RAIL, anchor=anchor)])
    c1 = Proceeding.objects.get(code="C1")
    assert review_state.waiting(c1, anchor) is None and review_state.read_again(c1, [anchor]) == set()
    assert verdicts(check(client, doc)) == [("passage", "checked", "same_words")]
    read(item, PAGE, SECOND)
    assert review_state.waiting(c1, anchor)["why"] == "new_reading"
    assert review_state.read_again(c1, [anchor]) == {anchor.id}
    assert verdicts(check(client, doc)) == [("passage", "to_check", "read_again")]


def test_marks_in_the_source_text_itself(client, user):
    """Addresses, code marks and brackets of a source must not be read as marks of the draft."""
    page = "From: Kim <kim@example.invalid>\nRun `rm x` on [the list](now)\n1 < 2 and 3 > 2\n* first\n# 4 Main Street"
    source(user, "EV-0808", page)
    for fmt in ("markdown", "docx"):
        made = client.post("/api/proceedings/C1/drafts/from-source", {
            "sources": [{"label": "EV-0808", "version": 1, "pages": [1]}], "format": fmt}, format="json").json()
        assert made["links"][0]["status"] == "source-linked", fmt
        assert verdicts(check(client, made)) == [("passage", "checked", "same_words")], fmt


def test_a_quotation_found_far_into_a_long_file(client, user):
    pages = [f"Page {i} speaks of ordinary things and of the owner and the railing number {i}." for i in range(1, 60)]
    pages[40] += " The gardener planted seven oak"
    pages[41] = "trees near the gate. " + pages[41]
    source(user, "EV-0809", *pages)
    body = check(client, draft(user, (
        "“gardener planted seven oak trees near the gate” (EV-0809).\n\n"
        "“gardener planted seven oak trees near the gate” (EV-0809 p. 3).\n\n"
        "“railing number 7 … railing number 30” (EV-0809).\n\n"
        "“the railing number 59. Page 1 speaks of ordinary things” (EV-0809).")))
    assert [(r["reason"], r["found_page"]) for r in body["rows"]][:3] == [
        ("same_words", None), ("other_page", 41), ("marked_changes", None)]
    assert body["rows"][3]["state"] != "checked", "the last page does not run on into the first"


# ------------------------------------------------------------------ newer versions and permissions


def test_a_newer_version_is_pointed_out_and_never_followed(client, user, item):
    doc = draft(user, f"> {RAIL}\n\nThe paint (EV-0801 v1 p. 2). Later “the railing was painted green” (EV-0801 p. 2).",
                links=[link(item, RAIL)])
    new_version(user, item, PAGE, "The railing was painted blue.")
    body = check(client, doc)
    assert [(r["reason"], r["version"]) for r in body["rows"]] == [
        ("newer_version", 1), ("newer_version", 1), ("changed_words", 2)]
    assert body["rows"][0]["newer"] == {"version": 2, "same_words": True, "open_url": "/c/C1/read/EV-0801?v=2"}


def test_a_newer_version_not_allowed_here_is_not_hinted_at(client, user, item):
    doc = draft(user, f"> {RAIL}\n", links=[link(item, RAIL)])
    new_version(user, item, PAGE, granted=False)
    assert verdicts(check(client, doc)) == [("passage", "checked", "same_words")]
    assert verdicts(check(client, draft(user, "See EV-0801 v2 p. 1."))) == [("label", "to_check", "does_not_open")]


def hide(kind, user, version):
    item = version.evidence_item
    if kind == "trashed":
        EvidenceItem.objects.filter(pk=item.pk).update(trashed_at=timezone.now())
    elif kind == "sealed":
        Restriction.objects.create(item=item, category=Restriction.Category.SEALED, created_by=user)
    else:
        revoke(item.label, "C1")


@pytest.mark.parametrize("kind", ["trashed", "sealed", "revoked"])
def test_a_hidden_source_leaves_no_row_number_or_name(client, user, item, kind):
    linked = draft(user, f"> {RAIL}\n\nSee (EV-0801 p. 1).", links=[link(item, RAIL)])
    named = draft(user, f"“{RAIL}” (EV-0801 p. 1)")
    unknown = draft(user, f"“{RAIL}” (EV-0898 p. 1)")
    hide(kind, user, item)
    assert check(client, linked) == {"revision": 1, "state": "withheld", "total": None, "counts": None, "scanned": None,
                                     "rows": [], "unused": [], "truncated": False}
    a, b = check(client, named), check(client, unknown)
    assert str(a).replace("EV-0801", "EV-0898") == str(b), "a hidden file and one that does not exist look the same"
    assert a["rows"][0]["title"] == "" and a["rows"][0]["open_url"] is None


def test_an_approved_use_says_once_that_a_source_is_gone(client, user, item):
    other = source(user, "EV-0802", "The gardener planted seven oak trees near the gate.")
    text = f"> {RAIL}\n\n— EV-0801 v1, PDF p. 1\n\n> {SECOND.splitlines()[0]}\n\n“planted seven oak trees” (EV-0802 p. 1)"
    doc = draft(user, text, links=[link(item, RAIL), link(item, SECOND, page=2, position=2),
                                   link(other, "nothing of it", position=3)])
    revoke("EV-0801", "C1")
    assert check(client, doc)["state"] == "withheld"
    resp = client.post(f"/api/proceedings/C1/drafts/{doc.id}/approvals", {"destination": "ui", "reason": "Reviewed"},
                       format="json")
    assert resp.status_code == 201, resp.content
    body = check(client, doc)
    assert verdicts(body) == [("label", "checked", "same_words"), ("unavailable", "to_check", "source_unavailable")]
    assert "EV-0801" not in str(body) and "railing" not in str(body)
    assert [u["label"] for u in body["unused"]] == ["EV-0802"]


def test_not_for_court_is_compared_and_marked(client, user, item):
    PrivilegeAssessment.objects.create(item=item.evidence_item, state="asserted", reviewer=user,
                                       reviewed_at=timezone.now())
    body = check(client, draft(user, f"> {RAIL}\n\nSee (EV-0801 p. 2).", links=[link(item, RAIL)]))
    assert [(r["state"], r["not_for_court"]) for r in body["rows"]] == [("checked", True)] * 2


def test_another_case(client, user, item):
    other = source(user, "EV-0810", "Private words of the other case about seven oak trees.", code="C2")
    [row] = check(client, draft(user, "“seven oak trees” (EV-0810 p. 1)"))["rows"]
    assert (row["reason"], row["title"], row["open_url"]) == ("does_not_open", "", None)
    [row] = check(client, draft(user, "See [EV-0810](/c/C2/read/EV-0810?v=1&page=1)."))["rows"]
    assert row["reason"] == "does_not_open" and other.evidence_item.title not in str(row)
    doc = draft(user, "See EV-0801.")
    assert client.get(f"/api/proceedings/C2/drafts/{doc.id}/citations").status_code == 404
    assert client_for(user).get("/api/proceedings/C1/drafts/999999/citations").status_code == 404
    client.logout()
    assert client.get(f"/api/proceedings/C1/drafts/{doc.id}/citations").status_code in (401, 403)


# ------------------------------------------------------------------ Word


def word_draft(user, build, links=()):
    document = docx.Document()
    build(document)
    buf = io.BytesIO()
    document.save(buf)
    from . import wordfile

    return services.create_document(
        proceeding=Proceeding.objects.get(code="C1"), user=user, title="Zephyr", content=wordfile.extract_text(buf.getvalue()),
        origin=WorkingDocument.Origin.BLANK, document_format="docx", data=buf.getvalue(), links=list(links))


def test_word_quote_style_headings_and_labels(client, user, item):
    def build(d):
        d.add_heading("EV-0801 · Minutes", level=2)
        d.add_paragraph(RAIL.replace("did not", "did"), style="Quote")
        d.add_paragraph("— EV-0801 v1, PDF p. 1")
        d.add_paragraph("The words " + RAIL.replace("did not", "did") + " are mine (EV-0801 p. 1).")

    body = check(client, word_draft(user, build))
    assert verdicts(body) == [("label", "mismatch", "changed_words"), ("label", "checked", "found")]


def test_word_draft_from_a_page_trimmed_to_two_paragraphs(client, user, item):
    resp = client.post("/api/proceedings/C1/drafts/from-source", {
        "sources": [{"label": "EV-0801", "version": 1, "pages": [1]}], "format": "docx"}, format="json").json()
    assert verdicts(check(client, resp)) == [("passage", "checked", "same_words")]
    lines = PAGE.splitlines()

    def build(d):
        d.add_paragraph(lines[0], style="Quote")
        d.add_paragraph(lines[2], style="Quote")

    body = check(client, word_draft(user, build, [link(item, PAGE)]))
    assert verdicts(body) == [("passage", "checked", "marked_changes")]
    assert body["rows"][0]["left_out"] == [lines[1]]


def test_a_source_named_in_a_footnote(client, user, item):
    """The reference stands in a real Word footnote; the quotation above it is compared with it."""
    from . import testing_word

    data = testing_word.build()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    note = testing_word.FOOTNOTES[0].encode()
    assert note in parts["word/footnotes.xml"]
    parts["word/footnotes.xml"] = parts["word/footnotes.xml"].replace(note, b"EV-0801 p. 1")
    draft_text = cited_text.from_word(_zipped(parts))
    [n] = [i for i, p in enumerate(draft_text.paragraphs) if "EV-0801 p. 1" in p.text]
    citing = [p for p in draft_text.paragraphs if n in p.notes]
    assert len(citing) == 1 and [m.pages for m in draft_text.mentions if m.paragraph == n] == [(1,)]
    # The same paragraph with a quotation in it: the note is its source.
    citing[0].text += f" He wrote “{RAIL}”"
    again = cited_text._assemble(draft_text.paragraphs)
    doc = draft(user, "x")
    checker = citation_check._Check(user, doc.proceeding, doc.head, [])
    checker.draft = again
    beside = checker._pair(again.mentions)
    [i] = [i for i, q in enumerate(again.quotations) if q.parts == [RAIL]]
    assert beside[i][0].label == "EV-0801"


def _zipped(parts):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in parts.items():
            z.writestr(name, data)
    return buf.getvalue()


# ------------------------------------------------------------------ size


def long_text(user, n):
    links, parts = [], []
    for i in range(n):
        words = f"Entry {i} says that lot {i} of the railing was not delivered on day {i} of the works."
        version = source(user, f"EV-{5000 + i}", words + "\nNothing else happened.", SECOND)
        links.append(link(version, words, position=i + 1))
        parts += [f"> {words if i % 3 else words.replace('was not', 'was')}", f"— EV-{5000 + i} v1, PDF p. 1",
                  f"“the railing was painted green” (EV-{5000 + i} p. {1 + i % 2})."]
    return "\n\n".join(parts), links


def test_queries_do_not_grow_with_the_draft(client, user):
    seen = {}
    text, links = long_text(user, 25)
    for n in (2, 25):
        doc = draft(user, "\n\n".join(text.split("\n\n")[:n * 3]), links=links[:n])
        cited_text._KEPT.clear()
        with CaptureQueriesContext(connection) as queries:
            body = check(client, doc)
        seen[n] = len(queries)
        assert body["total"] == n * 2
        assert body["counts"]["mismatch"]
    assert seen[2] == seen[25], seen


def test_saving_keeps_the_panel_and_the_check_in_step(client, user, item):
    doc = draft(user, f"> {RAIL}\n", links=[link(item, RAIL)])
    shown = {"id": doc.id, "head_revision": 1}
    for text, status, state in (
        (f"> {RAIL}", "source-linked", "checked"),
        (f"> {RAIL.replace('extra', 'added')}", "source-linked, edited", "mismatch"),
        ("My own words. " + uuid.uuid4().hex, "source-linked, not used", None),
    ):
        shown = save(client, shown, text)
        body = check(client, shown)
        assert shown["links"][0]["status"] == status
        assert [r["state"] for r in body["rows"]] == ([state] if state else [])
        assert body["revision"] == shown["head_revision"]


def test_the_limits_are_said(client, user, item, monkeypatch):
    doc = draft(user, " ".join(["See EV-0801 p. 1."] * 5) + f"\n\n“{RAIL}” (EV-0801 p. 2)")
    monkeypatch.setattr(citation_check, "MAX_CITATIONS", 3)
    body = check(client, doc)
    assert body["total"] == 3 and body["truncated"] is True
    monkeypatch.undo()
    monkeypatch.setattr(citation_sources, "MAX_CHARS", len(PAGE) + len(SECOND) + 5)
    body = check(client, doc)
    assert body["truncated"] is True
    assert verdicts(body)[-1] == ("label", "to_check", "not_compared"), "never a verdict on words it did not read"
