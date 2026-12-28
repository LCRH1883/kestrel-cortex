"""Word drafts: creation, save, fidelity round trip through python-docx and LibreOffice. Synthetic data only."""

import io
import os
import re
import subprocess
import zipfile
from pathlib import Path

import docx
import pdfplumber
import pytest
from docx.enum.section import WD_SECTION
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.opc.constants import CONTENT_TYPE as CT, RELATIONSHIP_TYPE as RT
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from lxml import etree

from caseorg_core.drafts import services, wordfile
from caseorg_core.drafts.models import WorkingDocument, WorkingRevision
from caseorg_core.drafts.testing import block, client_for, seed_evidence, setup_proceedings
from caseorg_core.platform import tools

SENTENCE = "The approval request is still pending."
KOREAN = "원고는 2024년 5월 3일 승인 요청이 보류 중이었다고 주장한다."
DOCX_TYPE = wordfile.MEDIA_TYPE
FOOTNOTES = (
    "First section first footnote.",
    "First section second footnote.",
    "Second section first footnote.",
)


@pytest.fixture
def user(db, monkeypatch, isolated_vault):
    u = setup_proceedings(monkeypatch)
    seed_evidence(u)
    return u


@pytest.fixture
def client(user):
    return client_for(user)


@pytest.fixture
def word_draft(client, user):
    anchor = services.ensure_block_anchor(block=block("EV-0042", 5), quote=SENTENCE, user=user)
    resp = client.post("/api/proceedings/C1/drafts/from-source",
                       {"anchor_ids": [anchor.id], "format": "docx"}, format="json")
    assert resp.status_code == 201, resp.content
    return resp.json()


def put_docx(client, draft_id, data, parent, key, code="C1", title=None):
    body = {"file": io.BytesIO(data), "parent_revision": parent, "idempotency_key": key}
    body["file"].name = "export.docx"
    if title:
        body["title"] = title
    return client.put(f"/api/proceedings/{code}/drafts/{draft_id}/content", body, format="multipart")


def fetch(client, url) -> bytes:
    resp = client.get(url)
    assert resp.status_code == 200, getattr(resp, "content", resp)
    return b"".join(resp.streaming_content)


# ------------------------------------------------------------------ fixture


def _add_footnotes(document, paragraphs) -> None:
    notes = parse_xml(f'<w:footnotes {nsdecls("w")}/>')
    for note_id, kind in ((-1, "separator"), (0, "continuationSeparator")):
        notes.append(parse_xml(
            f'<w:footnote {nsdecls("w")} w:type="{kind}" w:id="{note_id}">'
            f'<w:p><w:r><w:{kind}/></w:r></w:p></w:footnote>'
        ))
    for note_id, (paragraph, note_text) in enumerate(zip(paragraphs, FOOTNOTES, strict=True), 1):
        paragraph.add_run()._r.append(parse_xml(
            f'<w:footnoteReference {nsdecls("w")} w:id="{note_id}"/>'
        ))
        notes.append(parse_xml(
            f'<w:footnote {nsdecls("w")} w:id="{note_id}"><w:p><w:r><w:footnoteRef/></w:r>'
            f'<w:r><w:t xml:space="preserve"> {note_text}</w:t></w:r></w:p></w:footnote>'
        ))
    part = Part(PackURI("/word/footnotes.xml"), CT.WML_FOOTNOTES, etree.tostring(notes), document.part.package)
    document.part.relate_to(part, RT.FOOTNOTES)
    document.settings.element.insert_element_before(
        parse_xml(
            f'<w:footnotePr {nsdecls("w")}><w:numRestart w:val="continuous"/>'
            '<w:footnote w:id="-1"/><w:footnote w:id="0"/></w:footnotePr>'
        ),
        "w:endnotePr", "w:compat",
    )


def fidelity_fixture() -> bytes:
    """Invented legal-format document with the structures the importer handles (python-docx 1.2)."""
    d = docx.Document()
    styles = d.styles
    body_style = styles.add_style("Pleading Body", WD_STYLE_TYPE.PARAGRAPH)
    body_style.base_style = styles["Normal"]
    body_style.font.size = docx.shared.Pt(12)

    sec = d.sections[0]
    sec.header.paragraphs[0].text = "HEADER Synthetic v Example (C1)"
    sec.footer.paragraphs[0].text = "FOOTER Private working draft"

    d.add_heading("Statement of facts (synthetic)", level=1)
    first_note = d.add_paragraph("Background paragraph in a custom style.", style="Pleading Body")
    for text in ("Alpha item one", "Alpha item two", "Alpha item three"):
        d.add_paragraph(text, style="List Number")

    # Restart numbering: a second w:num on the same abstract list with startOverride=1.
    list_num_id = styles["List Number"].element.pPr.numPr.numId.val
    numbering = d.part.numbering_part.element
    abstract_id = next(n for n in numbering.num_lst if n.numId == list_num_id).abstractNumId.val
    restart = numbering.add_num(abstract_id)
    restart.add_lvlOverride(ilvl=0).add_startOverride(1)
    for text in ("Restart item one", "Restart item two"):
        p = d.add_paragraph(text, style="List Number")
        num_pr = p._p.get_or_add_pPr().get_or_add_numPr()
        num_pr.get_or_add_ilvl().val = 0
        num_pr.get_or_add_numId().val = restart.numId

    table = d.add_table(rows=2, cols=2)
    table.style = "Table Grid"
    table.cell(0, 0).text, table.cell(0, 1).text = "Date", "Event"
    table.cell(1, 0).text, table.cell(1, 1).text = "2024-05-03", "승인 요청 보류"

    second_note = d.add_paragraph(KOREAN, style="Pleading Body")
    commented = d.add_paragraph("Paragraph with a reviewer comment.", style="Pleading Body")
    d.add_comment(commented.runs, text="Check the date against EV-0042.", author="Reviewer", initials="RV")

    # Tracked changes: one insertion and one deletion (Word revision markup).
    tracked = d.add_paragraph("Tracked: ", style="Pleading Body")
    tracked._p.append(parse_xml(
        f'<w:ins {nsdecls("w")} w:id="901" w:author="Reviewer" w:date="2026-12-01T10:00:00Z">'
        "<w:r><w:t xml:space=\"preserve\">inserted words </w:t></w:r></w:ins>"
    ))
    tracked._p.append(parse_xml(
        f'<w:del {nsdecls("w")} w:id="902" w:author="Reviewer" w:date="2026-12-01T10:01:00Z">'
        "<w:r><w:delText xml:space=\"preserve\">deleted words</w:delText></w:r></w:del>"
    ))

    d.add_section(WD_SECTION.NEW_PAGE)
    third_note = d.add_paragraph("Second section after a section break.", style="Pleading Body")
    _add_footnotes(d, (first_note, second_note, third_note))
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _xml(data: bytes, part: str = "word/document.xml") -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return z.read(part).decode("utf-8")


def assert_structure_survives(data: bytes) -> None:
    d = docx.Document(io.BytesIO(data))
    styled = {(p.style.name, p.text) for p in d.paragraphs}
    assert ("Heading 1", "Statement of facts (synthetic)") in styled
    assert ("Pleading Body", "Background paragraph in a custom style.") in styled
    assert ("List Number", "Alpha item one") in styled
    # Restart: the restarted paragraphs use another w:num whose level 0 starts again at 1.
    num_of = {p.text: p._p.pPr.numPr.numId.val for p in d.paragraphs
              if p._p.pPr is not None and p._p.pPr.numPr is not None}
    assert num_of["Restart item one"] == num_of["Restart item two"]
    numbering = d.part.numbering_part.element
    restart = next(n for n in numbering.num_lst if n.numId == num_of["Restart item one"])
    override = restart.find(qn("w:lvlOverride"))
    assert override is not None and override.find(qn("w:startOverride")).get(qn("w:val")) == "1"
    # Header, footer, table, sections, Korean.
    assert d.sections[0].header.paragraphs[0].text == "HEADER Synthetic v Example (C1)"
    assert d.sections[0].footer.paragraphs[0].text == "FOOTER Private working draft"
    assert len(d.tables) == 1 and d.tables[0].cell(1, 1).text == "승인 요청 보류"
    assert len(d.sections) == 2
    assert any(KOREAN == p.text for p in d.paragraphs)
    _assert_footnotes(d)
    # Comment and tracked changes are kept, not accepted.
    assert [c.text for c in d.comments] == ["Check the date against EV-0042."]
    xml = _xml(data)
    assert "<w:ins " in xml and "<w:del " in xml and "deleted words" in xml


def _assert_footnotes(document) -> None:
    notes = etree.fromstring(document.part.part_related_by(RT.FOOTNOTES).blob)
    text_by_id = {
        note.get(qn("w:id")): "".join(node.text or "" for node in note.iter(qn("w:t"))).strip()
        for note in notes
    }
    linked = [
        (paragraph.text, text_by_id[ref.get(qn("w:id"))])
        for paragraph in document.paragraphs
        for ref in paragraph._p.iter(qn("w:footnoteReference"))
    ]
    assert linked == [
        ("Background paragraph in a custom style.", FOOTNOTES[0]),
        (KOREAN, FOOTNOTES[1]),
        ("Second section after a section break.", FOOTNOTES[2]),
    ]


def _assert_pdf_numbering(pages: list[str]) -> None:
    assert re.search(r"(?m)^\s*1\.\s*Alpha item one", pages[0])
    assert re.search(r"(?m)^\s*3\.\s*Alpha item three", pages[0])
    assert re.search(r"(?m)^\s*1\.\s*Restart item one", pages[0])
    assert re.search(r"(?m)^\s*2\.\s*Restart item two", pages[0])
    assert re.search(r"(?m)^\s*1\s*First section first footnote\.", pages[0])
    assert re.search(r"(?m)^\s*2\s*First section second footnote\.", pages[0])
    assert re.search(r"(?m)^\s*3\s*Second section first footnote\.", pages[-1])


# ------------------------------------------------------------------ tests


def test_fixture_round_trip_python_docx_and_libreoffice(client, word_draft):
    draft_id = word_draft["id"]
    fixture = fidelity_fixture()
    assert_structure_survives(fixture)

    # The browser editor's export arrives as bytes: rev 2.
    saved = put_docx(client, draft_id, fixture, 1, "fixture-save-01")
    assert saved.status_code == 200, saved.content
    body = saved.json()
    assert body["revision"]["number"] == 2 and body["revision"]["media_type"] == DOCX_TYPE
    assert body["review"]["tracked_insertions"] >= 1 and body["review"]["tracked_deletions"] >= 1
    assert body["review"]["comments"] == 1
    # Text for search: insertions in, deletions out, Korean kept.
    assert "inserted words" in body["content"] and "deleted words" not in body["content"]
    assert KOREAN in body["content"] and "Restart item two" in body["content"]

    # Simulate an edited export: open rev 2, change it with python-docx, save rev 3.
    rev2 = fetch(client, body["file_url"])
    assert rev2 == fixture, "the exact bytes are stored"
    d = docx.Document(io.BytesIO(rev2))
    d.add_paragraph("Edited after export.")
    buf = io.BytesIO()
    d.save(buf)
    third = put_docx(client, draft_id, buf.getvalue(), 2, "fixture-save-02").json()
    assert third["revision"]["number"] == 3 and "Edited after export." in third["content"]

    # Reopen the stored bytes with python-docx.
    rev3 = fetch(client, f"/api/proceedings/C1/drafts/{draft_id}/revisions/3/download")
    assert rev3 == buf.getvalue()
    assert_structure_survives(rev3)

    # Convert the exact saved revision with LibreOffice and compare critical structure.
    frozen = client.post(f"/api/proceedings/C1/drafts/{draft_id}/revisions/3/pdf")
    assert frozen.status_code == 201, frozen.content
    info = frozen.json()["frozen_pdf"]
    assert info["page_count"] >= 2 and info["source_sha256"] == frozen.json()["sha256"]
    assert client.post(f"/api/proceedings/C1/drafts/{draft_id}/revisions/3/pdf").status_code == 200, "frozen once"
    pdf = fetch(client, f"/api/proceedings/C1/drafts/{draft_id}/revisions/3/pdf")
    assert pdf.startswith(b"%PDF-")
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        pages = [p.extract_text() or "" for p in doc.pages]
    text = "\n".join(pages)
    assert len(pages) >= 2 and "Second section after a section break." in pages[-1]
    assert "HEADER Synthetic v Example (C1)" in pages[0] and "FOOTER Private working draft" in pages[0]
    _assert_pdf_numbering(pages)
    assert "승인 요청 보류" in text and "보류 중이었다고" in text
    assert "2024-05-03" in text


def test_libreoffice_docx_resave_retains_notes_and_numbering(tmp_path):
    source = tmp_path / "source.docx"
    # The browser acceptance check can feed its downloaded revision into this same round trip.
    browser_export = os.environ.get("CASEORG_WORD_BROWSER_EXPORT")
    source.write_bytes(Path(browser_export).read_bytes() if browser_export else fidelity_fixture())
    out = tmp_path / "resaved"
    out.mkdir()
    result = subprocess.run(
        [
            tools.require("soffice"),
            f"-env:UserInstallation={(tmp_path / 'libreoffice').as_uri()}",
            "--headless", "--convert-to", "docx:Office Open XML Text",
            "--outdir", str(out), str(source),
        ],
        capture_output=True, text=True, timeout=60, check=False,
    )
    resaved = out / source.name
    assert result.returncode == 0 and resaved.is_file(), (result.stdout, result.stderr)
    reopened = resaved.read_bytes()
    document = docx.Document(io.BytesIO(reopened))
    if browser_export:
        assert document.paragraphs[0].text == "Statement of facts (synthetic) (Browser edit)"
    assert len(document.sections) == 2
    _assert_footnotes(document)
    with pdfplumber.open(io.BytesIO(wordfile.freeze_pdf(reopened))) as pdf:
        pages = [page.extract_text() or "" for page in pdf.pages]
    assert len(pages) >= 2 and "Second section after a section break." in pages[-1]
    _assert_pdf_numbering(pages)


def test_clean_copy_is_a_recorded_derivative_never_the_default(client, user, word_draft):
    draft_id = word_draft["id"]
    put_docx(client, draft_id, fidelity_fixture(), 1, "fixture-save-03")
    base = f"/api/proceedings/C1/drafts/{draft_id}/revisions/2/clean-copy"
    assert client.post(base, {"comments": "keep"}, format="json").status_code == 400
    assert client.post(base, {"comments": "keep", "accept_all_changes": False}, format="json").status_code == 400
    resp = client.post(base, {"comments": "remove", "accept_all_changes": True}, format="json")
    assert resp.status_code == 201, resp.content
    copy = resp.json()
    assert copy["origin"] == "clean_copy" and copy["id"] != draft_id
    assert copy["derivation"]["tracked_changes"] == "accepted" and copy["derivation"]["comments"] == "removed"
    assert copy["derivation"]["source_revision"] == 2 and copy["derived_from"]["document"] == draft_id
    assert copy["links"][0]["label"] == "EV-0042", "backlinks travel with the derivative"
    data = fetch(client, copy["file_url"])
    xml = _xml(data)
    assert "<w:ins " not in xml and "<w:del " not in xml and "deleted words" not in xml
    assert "inserted words" in xml
    assert len(docx.Document(io.BytesIO(data)).comments) == 0
    # The original revision keeps its review markup.
    original = fetch(client, f"/api/proceedings/C1/drafts/{draft_id}/revisions/2/download")
    assert "<w:del " in _xml(original)
    kept = client.post(base, {"comments": "keep", "accept_all_changes": True}, format="json").json()
    assert len(docx.Document(io.BytesIO(fetch(client, kept["file_url"]))).comments) == 1


def test_docx_conflict_and_replay_reuse_the_revision_machinery(client, word_draft):
    draft_id = word_draft["id"]
    a = wordfile.from_markdown("A", "first edit").data
    b = wordfile.from_markdown("B", "offline edit").data
    assert put_docx(client, draft_id, a, 1, "docx-key-a001").status_code == 200
    again = put_docx(client, draft_id, a, 1, "docx-key-a001")
    assert again.status_code == 200 and again.json()["replayed"] is True
    stale = put_docx(client, draft_id, b, 1, "docx-key-b001")
    assert stale.status_code == 409
    assert stale.json()["head_revision"] == 2 and stale.json()["saved_revision"] == 3
    head = client.get(f"/api/proceedings/C1/drafts/{draft_id}").json()
    assert "first edit" in head["content"] and [c["number"] for c in head["conflicts"]] == [3]
    mine = fetch(client, f"/api/proceedings/C1/drafts/{draft_id}/revisions/3/download")
    assert mine == b
    copy = client.post(f"/api/proceedings/C1/drafts/{draft_id}/revisions/3/copy", {}, format="json").json()
    assert copy["format"] == "docx" and fetch(client, copy["file_url"]) == b


@pytest.mark.parametrize("payload", [
    b"plain text pretending to be Word",
    b"",
    "zip-without-word",
    "macro",
])
def test_invalid_docx_is_rejected_and_nothing_saved(client, word_draft, payload):
    if payload == "zip-without-word":
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("hello.txt", "hi")
        payload = buf.getvalue()
    elif payload == "macro":
        src = zipfile.ZipFile(io.BytesIO(wordfile.blank("x").data))
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for info in src.infolist():
                z.writestr(info, src.read(info.filename))
            z.writestr("word/vbaProject.bin", b"\0" * 10)
        payload = buf.getvalue()
    resp = put_docx(client, word_draft["id"], payload, 1, "bad-docx-0001")
    assert resp.status_code == 400, resp.content
    assert WorkingRevision.objects.filter(document_id=word_draft["id"]).count() == 1


def test_markdown_save_is_refused_on_a_word_draft(client, word_draft):
    resp = client.put(f"/api/proceedings/C1/drafts/{word_draft['id']}/content",
                      {"content": "x", "parent_revision": 1, "idempotency_key": "md-on-docx-01"}, format="json")
    assert resp.status_code == 400


def test_pages_whole_source_blank_import_and_ocr_marking(client, user):
    whole = client.post("/api/proceedings/C1/drafts/from-source",
                        {"label": "EV-0042", "version": 1, "whole": True, "format": "docx",
                         "include_headings": False}, format="json").json()
    assert [l["page_start"] for l in whole["links"]] == [1, 2, 3, 4, 5]
    d = docx.Document(io.BytesIO(fetch(client, whole["file_url"])))
    assert not any(p.style.name == "Heading 2" for p in d.paragraphs), "headings switched off"
    assert any("— EV-0042 v1, PDF p. 4" in p.text for p in d.paragraphs), "citation always kept"
    assert whole["links"][0]["section_ref"].startswith("paragraphs ")

    blank = client.post("/api/proceedings/C1/drafts", {"title": "Outline", "format": "docx"}, format="json")
    assert blank.status_code == 201 and blank.json()["format"] == "docx" and blank.json()["origin"] == "blank"

    upload = io.BytesIO(fidelity_fixture())
    upload.name = "my outline.docx"
    imported = client.post("/api/proceedings/C1/drafts", {"format": "docx", "file": upload}, format="multipart")
    assert imported.status_code == 201, imported.content
    assert imported.json()["title"] == "my outline" and imported.json()["origin"] == "imported"
    assert KOREAN in imported.json()["content"]

    # OCR-derived text is marked as such in the Word file.
    from caseorg_core.drafts.testing import make_text_source  # noqa: PLC0415
    from caseorg_core.cases.models import Proceeding  # noqa: PLC0415

    make_text_source(user, Proceeding.objects.get(code="C1"), "EV-0950", ["Scanned 215 widgets"], origin="ocr")
    ocr = client.post("/api/proceedings/C1/drafts/from-source",
                      {"label": "EV-0950", "version": 1, "pages": [1], "format": "docx"}, format="json").json()
    d = docx.Document(io.BytesIO(fetch(client, ocr["file_url"])))
    assert any("OCR text" in p.text and p.style.name == "Heading 2" for p in d.paragraphs)
    assert any(p.text.endswith("(OCR text)") for p in d.paragraphs)
    assert ocr["links"][0]["origin"] == "ocr"


def test_word_text_is_searchable_including_korean(client, word_draft):
    put_docx(client, word_draft["id"], fidelity_fixture(), 1, "search-docx-01")
    for q in ("보류", "restart item", '"inserted words"'):
        body = client.get("/api/proceedings/C1/search", {"q": q}).json()
        hits = [r for r in body["results"] if r["kind"] == "draft"]
        assert [h["id"] for h in hits] == [word_draft["id"]], q
        assert hits[0]["format"] == "docx"
    body = client.get("/api/proceedings/C1/search", {"q": '"deleted words"'}).json()
    assert [r for r in body["results"] if r["kind"] == "draft"] == []
    assert client.get("/api/proceedings/C2/search", {"q": "보류"}).json()["counts"].get("draft", 0) == 0


def test_convert_markdown_note_to_word(client, user):
    anchor = services.ensure_block_anchor(block=block("EV-0042", 5), quote=SENTENCE, user=user)
    note = client.post("/api/proceedings/C1/drafts/from-source", {"anchor_ids": [anchor.id]}, format="json").json()
    resp = client.post(f"/api/proceedings/C1/drafts/{note['id']}/revisions/1/convert", {}, format="json")
    assert resp.status_code == 201
    word = resp.json()
    assert word["format"] == "docx" and word["origin"] == "converted"
    assert word["links"][0]["status"] == "source-linked"
    d = docx.Document(io.BytesIO(fetch(client, word["file_url"])))
    assert ("Quote", SENTENCE) in {(p.style.name, p.text) for p in d.paragraphs}
    assert WorkingDocument.objects.get(pk=note["id"]).format == "markdown", "the note itself is untouched"
