"""Suggested edits written into a Word draft as tracked changes with comments. Synthetic data only."""

import io
import zipfile
from datetime import datetime, timezone

import docx
import pytest
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from lxml import etree

from caseorg_core.ai.models import Proposal
from caseorg_core.ai.services.proposals import ProposalError, accept_proposal, create_proposal
from caseorg_core.cases.models import Proceeding
from caseorg_core.drafts import services, tracked_edits, wordfile
from caseorg_core.drafts.models import WorkingDocument
from caseorg_core.drafts.testing import setup_proceedings
from caseorg_core.drafts.tracked_edits import Edit, apply, changed_span

WHEN = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)
W = wordfile.W_NS


def _docx() -> bytes:
    d = docx.Document()
    p = d.add_paragraph("The respondent ")
    p.add_run("failed").bold = True
    p.add_run(" to pay the invoice on 3 May.")
    d.add_paragraph("Northgate sent the notice. Northgate sent the notice.")
    tracked = d.add_paragraph("Already: ")
    tracked._p.append(parse_xml(
        f'<w:ins {nsdecls("w")} w:id="7" w:author="Someone" w:date="2026-01-01T00:00:00Z">'
        '<w:r><w:t xml:space="preserve">reviewed words</w:t></w:r></w:ins>'))
    field = d.add_paragraph("Page ")
    field._p.append(parse_xml(f'<w:r {nsdecls("w")}><w:fldChar w:fldCharType="begin"/></w:r>'))
    field._p.append(parse_xml(f'<w:r {nsdecls("w")}><w:instrText> PAGE </w:instrText></w:r>'))
    field._p.append(parse_xml(f'<w:r {nsdecls("w")}><w:fldChar w:fldCharType="separate"/></w:r>'))
    field._p.append(parse_xml(f'<w:r {nsdecls("w")}><w:t>12</w:t></w:r>'))
    field._p.append(parse_xml(f'<w:r {nsdecls("w")}><w:fldChar w:fldCharType="end"/></w:r>'))
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _part(data: bytes, name: str):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return etree.fromstring(z.read(name)) if name in z.namelist() else None


def test_changed_span_keeps_whole_words():
    assert changed_span("the respondent failed", "the respondent repeatedly failed") == (15, 15, "repeatedly ")
    assert changed_span("the cat sat", "the cats sat") == (4, 7, "cats")
    assert changed_span("failed to pay", "did not pay") == (0, 9, "did not")
    assert changed_span("on 3 May.", "on 3 May 2024.") == (8, 8, " 2024")
    assert changed_span("respondent", "respondents") == (0, 10, "respondents")
    assert changed_span("same", "same") == (4, 4, "")


def test_edits_become_tracked_changes_with_comments_and_keep_formatting():
    data = _docx()
    result = apply(data, [
        Edit("respondent failed to pay", "respondent did not pay", "Plainer."),
        Edit("on 3 May.", "on 3 May 2024.", "Give the year."),
        Edit("Northgate sent the notice.", "Northgate posted the notice.", "Appears twice: skipped."),
        Edit("reviewed words", "other words", "Inside a tracked change: skipped."),
        Edit("Page 12", "Page 13", "Inside a field: skipped."),
        Edit("not in the draft", "x", "Skipped."),
    ], WHEN)
    assert result.applied == [0, 1]
    why = {s["index"]: s["why"] for s in result.skipped}
    assert why == {2: tracked_edits.NOT_UNIQUE, 3: tracked_edits.NOT_PLAIN, 4: tracked_edits.NOT_PLAIN,
                   5: tracked_edits.NOT_FOUND}
    wordfile.validate(result.data)

    root = _part(result.data, "word/document.xml")
    ns = {"w": W}
    dels = [d for d in root.iterfind(".//w:del", ns) if d.get(f"{{{W}}}author") == tracked_edits.AUTHOR]
    inss = [i for i in root.iterfind(".//w:ins", ns) if i.get(f"{{{W}}}author") == tracked_edits.AUTHOR]
    assert ["".join(d.itertext()) for d in dels] == ["failed to"]
    assert ["".join(i.itertext()) for i in inss] == ["did not", " 2024"]
    # The replaced words were bold; the inserted words take that formatting.
    assert inss[0].find(".//w:rPr/w:b", ns) is not None
    # Word's current view has the edits; accepting everything gives the same text.
    text = wordfile.extract_text(result.data)
    assert "The respondent did not pay the invoice on 3 May 2024." in text
    assert "The respondent did not pay the invoice on 3 May 2024." in wordfile.extract_text(
        wordfile.accept_all_changes(result.data))
    # The original keeps its words once every suggestion is rejected (deleted text is still there).
    assert "failed" in "".join(t.text for t in root.iter(f"{{{W}}}delText"))
    # One comment per edit, by the AI author, with the reason; the comments part is registered.
    comments = _part(result.data, "word/comments.xml")
    found = [("".join(c.itertext()).strip(), c.get(f"{{{W}}}author")) for c in comments]
    assert found == [("Plainer.", "AI suggestion"), ("Give the year.", "AI suggestion")]
    ids = {c.get(f"{{{W}}}id") for c in comments}
    refs = {r.get(f"{{{W}}}id") for r in root.iter(f"{{{W}}}commentReference")}
    assert ids == refs and "7" not in ids
    types = _part(result.data, "[Content_Types].xml")
    assert any(o.get("PartName") == "/word/comments.xml" for o in types)
    assert wordfile.structure(result.data)["comments"] == 2


def test_nothing_matches_leaves_the_bytes_alone():
    data = _docx()
    result = apply(data, [Edit("absent words", "x")], WHEN)
    assert result.applied == [] and result.data == data


# ------------------------------------------------------------------ the proposal


@pytest.fixture
def world(db, monkeypatch, isolated_vault):
    user = setup_proceedings(monkeypatch)
    proceeding = Proceeding.objects.get(code="C1")
    data = _docx()
    doc = services.create_document(
        proceeding=proceeding, user=user, title="Reply to Northgate", content=wordfile.extract_text(data),
        origin=WorkingDocument.Origin.BLANK, document_format=WorkingDocument.Format.DOCX, data=data,
        kind=WorkingDocument.Kind.DRAFT,
    )
    return {"user": user, "proceeding": proceeding, "doc": doc}


def _propose(world, edits):
    return create_proposal(
        world["user"], world["proceeding"], kind=Proposal.Kind.DRAFT_EDITS, title="2 suggested edits",
        payload={"draft": world["doc"].id, "revision": 1, "edits": edits},
    )


def test_accepting_adds_a_revision_with_tracked_changes_and_reports_what_was_left_out(world):
    p = _propose(world, [
        {"find": "respondent failed to pay", "replace": "respondent did not pay", "reason": "Plainer."},
        {"find": "Northgate sent the notice.", "replace": "Northgate posted it.", "reason": "Twice: skipped."},
    ])
    assert p.payload["draft_title"] == "Reply to Northgate"
    accepted, created = accept_proposal(p, world["user"])
    doc = WorkingDocument.objects.get(pk=world["doc"].id)
    assert doc.head.number == 2 and doc.head.parent.number == 1
    assert accepted.created_object_type == "drafts.WorkingDocument" and created["applied"] == 1
    assert "1 edit no longer matched" in created["note"]
    assert "did not pay" in doc.head.text
    structure = wordfile.structure(doc.head.blob.path.read_bytes())
    assert structure["tracked_insertions"] >= 2 and structure["comments"] == 1


def test_markdown_notes_and_stale_edits_are_refused(world):
    note = services.create_document(proceeding=world["proceeding"], user=world["user"], title="Note",
                                    content="Some text.", origin=WorkingDocument.Origin.BLANK)
    with pytest.raises(ProposalError, match="Word draft"):
        create_proposal(world["user"], world["proceeding"], kind=Proposal.Kind.DRAFT_EDITS, title="x",
                        payload={"draft": note.id, "edits": [{"find": "Some", "replace": "All"}]})
    p = _propose(world, [{"find": "invoice on 3 May", "replace": "invoice dated 3 May", "reason": "r"}])
    # The person changed those words before accepting: nothing is saved and the proposal stays pending.
    head = world["doc"].head
    changed = apply(head.blob.path.read_bytes(), [Edit("invoice on 3 May", "bill on 3 May")], WHEN).data
    services.save_docx(document_id=world["doc"].id, user=world["user"], data=wordfile.accept_all_changes(changed),
                       parent_number=1, idempotency_key="person-edit")
    with pytest.raises(ProposalError, match="The draft changed since the AI read it") as stale:
        accept_proposal(p, world["user"])
    assert stale.value.status == 409
    assert Proposal.objects.get(pk=p.id).status == Proposal.Status.PENDING
    assert WorkingDocument.objects.get(pk=world["doc"].id).head.number == 2
