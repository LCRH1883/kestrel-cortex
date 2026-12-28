from docx import Document
from docx.oxml import OxmlElement

from .docx import sections_of


def test_table_content_controls_preserve_text_and_cell_positions(tmp_path):
    document = Document()
    table = document.add_table(rows=3, cols=3)
    table.cell(0, 0).text = "Header"
    table.cell(1, 0).text = "Controlled row"
    table.cell(1, 1).text = "Controlled cell"
    table.cell(1, 2).text = "Following cell"
    table.cell(2, 0).text = "Following row"

    def wrap(element):
        control = OxmlElement("w:sdt")
        content = OxmlElement("w:sdtContent")
        element.addprevious(control)
        control.append(content)
        content.append(element)

    wrap(table.cell(1, 1)._tc)
    wrap(table.rows[1]._tr)
    path = tmp_path / "content-controls.docx"
    document.save(path)

    sections, _ = sections_of(path)

    assert [(section.key, section.text) for section in sections] == [
        ("t1.r1.c1", "Header"),
        ("t1.r2.c1", "Controlled row"),
        ("t1.r2.c2", "Controlled cell"),
        ("t1.r2.c3", "Following cell"),
        ("t1.r3.c1", "Following row"),
    ]


def test_oversized_word_package_is_refused_before_conversion(tmp_path, monkeypatch):
    import hashlib
    import zipfile

    import pytest

    from . import docx

    source = tmp_path / "synthetic.docx"
    with zipfile.ZipFile(source, "w", zipfile.ZIP_DEFLATED) as package:
        package.writestr("word/document.xml", "<document>" + "a" * 128 + "</document>")
    original = source.read_bytes()
    monkeypatch.setattr(docx, "MAX_PART_BYTES", 120)
    monkeypatch.setattr(docx, "convert", lambda *args: pytest.fail("converter should not run"))
    with pytest.raises(docx.StepFailed, match="local reading size limits"):
        docx.extract(source, hashlib.sha256(original).hexdigest(), tmp_path)
    assert source.read_bytes() == original
    assert not (tmp_path / "input.docx").exists()


def test_referenced_footnotes_are_separate_accepted_view_sections(tmp_path):
    from docx.opc.packuri import PackURI
    from docx.opc.part import Part
    from docx.oxml.ns import qn

    document = Document()
    body = document.add_paragraph("Visible paragraph.")
    reference = OxmlElement("w:footnoteReference")
    reference.set(qn("w:id"), "2")
    body.add_run()._r.append(reference)
    duplicate_reference = OxmlElement("w:footnoteReference")
    duplicate_reference.set(qn("w:id"), "4")
    body.add_run()._r.append(duplicate_reference)
    part = Part(
        PackURI("/word/footnotes.xml"),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml",
        b'<w:footnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        b'<w:footnote w:id="2"><w:p><w:r><w:t>Referenced note.</w:t></w:r>'
        b'<w:del><w:r><w:delText>Deleted text.</w:delText></w:r></w:del></w:p></w:footnote>'
        b'<w:footnote w:id="3"><w:p><w:r><w:t>Orphan note.</w:t></w:r></w:p></w:footnote>'
        b'<w:footnote w:id="4"><w:p><w:r><w:t>Ambiguous A.</w:t></w:r></w:p></w:footnote>'
        b'<w:footnote w:id="4"><w:p><w:r><w:t>Ambiguous B.</w:t></w:r></w:p></w:footnote>'
        b'</w:footnotes>',
        document.part.package,
    )
    document.part.relate_to(part, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes")
    source = tmp_path / "synthetic-notes.docx"
    document.save(source)

    sections, stats = sections_of(source)
    assert [(s.key, s.type, s.text) for s in sections] == [
        ("p1", "paragraph", "Visible paragraph."),
        ("footnote:2.p1", "footnote", "Referenced note."),
    ]
    assert stats["deleted_runs"] == 1
    assert stats["footnotes_recovered"] == 1
    assert stats["footnotes_unavailable"] == 1


def test_review_annotations_and_nested_tables_keep_distinct_sources(tmp_path):
    from docx.opc.packuri import PackURI
    from docx.opc.part import Part
    from docx.oxml.ns import qn

    document = Document()
    body = document.add_paragraph("Body text.")
    for tag, identifier in (("endnoteReference", "7"), ("commentReference", "7"), ("endnoteReference", "8")):
        ref = OxmlElement(f"w:{tag}")
        ref.set(qn("w:id"), identifier)
        body.add_run()._r.append(ref)
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    parts = {
        "endnotes": f'''<w:endnotes {ns}>
          <w:endnote w:id="7"><w:p><w:r><w:t>Endnote.</w:t></w:r></w:p>
            <w:tbl><w:tr><w:tc><w:p><w:r><w:t>Kept cell.</w:t></w:r></w:p>
              <w:tbl><w:tr><w:tc><w:p><w:r><w:t>Nested cell.</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
            </w:tc><w:tc><w:tcPr><w:cellDel w:id="19"/></w:tcPr>
              <w:p><w:r><w:t>Deleted cell.</w:t></w:r></w:p></w:tc></w:tr>
              <w:tr><w:trPr><w:del w:id="20"/></w:trPr>
                <w:tc><w:p><w:r><w:t>Deleted row.</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
          </w:endnote></w:endnotes>''',
        "comments": f'''<w:comments {ns}>
          <w:comment w:id="7"><w:ins w:id="23"><w:p><w:r><w:t>Inserted comment.</w:t></w:r></w:p></w:ins>
            <w:moveFrom w:id="24"><w:p><w:r><w:t>Moved away.</w:t></w:r></w:p></w:moveFrom>
            <w:moveTo w:id="25"><w:p><w:r><w:t>Moved here.</w:t></w:r></w:p></w:moveTo>
          </w:comment>
          <w:comment w:id="99"><w:p><w:r><w:t>Orphan.</w:t></w:r></w:p></w:comment>
          </w:comments>''',
    }
    for name, xml in parts.items():
        part = Part(PackURI(f"/word/{name}.xml"), f"application/vnd.openxmlformats-officedocument.wordprocessingml.{name}+xml",
                    xml.encode(), document.part.package)
        document.part.relate_to(part, f"http://schemas.openxmlformats.org/officeDocument/2006/relationships/{name}")

    source = tmp_path / "synthetic-review-annotations.docx"
    document.save(source)
    sections, stats = sections_of(source)
    assert [(s.key, s.type, s.text) for s in sections] == [
        ("p1", "paragraph", "Body text."),
        ("endnote:7.p1", "endnote", "Endnote."),
        ("endnote:7.t1.r1.c1/t1.r1.c1", "endnote", "Nested cell."),
        ("endnote:7.t1.r1.c1", "endnote", "Kept cell."),
        ("comment:7.p1", "comment", "Inserted comment."),
        ("comment:7.p2", "comment", "Moved here."),
    ]
    assert stats["endnotes_recovered"] == 1
    assert stats["endnotes_unavailable"] == 1
    assert stats["comments_recovered"] == 1
    assert stats["comments_unavailable"] == 0
    assert stats["inserted_runs"] == 2
    assert stats["deleted_runs"] == 3


def test_note_text_is_not_placed_on_a_matching_body_page():
    from types import SimpleNamespace

    from .docx import assign_page_hints
    from .pdf import SectionText

    text = "The same passage appears in the rendered body."
    body = SectionText(key="p1", type="paragraph", text=text)
    comment = SectionText(key="comment:7.p1", type="comment", text=text)
    assign_page_hints([body, comment], [SimpleNamespace(text=text)])
    assert body.page_hint == 1
    assert comment.page_hint is None


def test_inherited_hidden_text_and_its_note_do_not_enter_the_accepted_view(tmp_path):
    from docx.enum.style import WD_STYLE_TYPE
    from docx.oxml.ns import qn

    document = Document()
    hidden = document.styles.add_style("Hidden note", WD_STYLE_TYPE.CHARACTER)
    hidden.font.hidden = True
    inherited = document.styles.add_style("Inherited hidden", WD_STYLE_TYPE.CHARACTER)
    inherited.base_style = hidden
    suppressed = document.styles.add_style("Hidden paragraph", WD_STYLE_TYPE.PARAGRAPH)
    suppressed.font.hidden = True
    p = document.add_paragraph("영수증 ")
    concealed = p.add_run("Private draft. ", style=inherited)
    ref = OxmlElement("w:footnoteReference")
    ref.set(qn("w:id"), "42")
    concealed._r.append(ref)
    p.add_run("Received.", style=inherited).font.hidden = False
    document.add_paragraph("Removed text", style=suppressed)
    cell = document.add_table(rows=1, cols=1).cell(0, 0)
    cell.paragraphs[0].add_run("Internal only.", style=inherited)
    cell.paragraphs[0].add_run("Visible table value.")
    path = tmp_path / "mixed.docx"
    document.save(path)
    sections, stats = sections_of(path)
    assert [(s.key, s.text) for s in sections] == [
        ("p1", "영수증 Received."), ("t1.r1.c1", "Visible table value.")]
    assert stats["hidden_runs"] == 3
    assert not stats.get("footnotes_unavailable")


def test_grid_spans_and_omitted_leading_cells_keep_their_word_column(tmp_path):
    from docx.oxml.ns import qn

    document = Document()
    table = document.add_table(rows=2, cols=3)
    table.cell(0, 0).merge(table.cell(0, 1)).text = "Two columns"
    table.cell(0, 2).text = "C1 amount"
    table.cell(1, 1).text = "B2 date"
    table.cell(1, 2).text = "C2 amount"
    row = table.rows[1]._tr
    row.remove(row.tc_lst[0])
    before = OxmlElement("w:gridBefore")
    before.set(qn("w:val"), "1")
    row.get_or_add_trPr().append(before)
    path = tmp_path / "layout.docx"
    document.save(path)
    sections, _ = sections_of(path)
    assert [(s.key, s.text) for s in sections] == [
        ("t1.r1.c1", "Two columns"), ("t1.r1.c3", "C1 amount"),
        ("t1.r2.c2", "B2 date"), ("t1.r2.c3", "C2 amount")]


def test_block_level_custom_xml_keeps_live_words_only(tmp_path):
    document = Document()
    p = document.add_paragraph("Delivery ")
    discard = OxmlElement("w:del")
    discard.append(p.add_run("cancelled")._r)
    p._p.append(discard)
    p.add_run("completed.")
    wrapper = OxmlElement("w:customXml")
    p._p.addprevious(wrapper)
    wrapper.append(p._p)
    path = tmp_path / "custom.docx"
    document.save(path)
    sections, stats = sections_of(path)
    assert [(s.key, s.text) for s in sections] == [("p1", "Delivery completed.")]
    assert stats["deleted_runs"] == 1


def test_document_defaults_and_direct_visibility_override(tmp_path):
    from docx.oxml.ns import qn

    document = Document()
    props = document.styles.element.find(qn("w:docDefaults")).find(qn("w:rPrDefault")).find(qn("w:rPr"))
    props.append(OxmlElement("w:vanish"))
    p = document.add_paragraph("Hidden default.")
    p.add_run("Visible.").font.hidden = False
    path = tmp_path / "defaults.docx"
    document.save(path)
    sections, stats = sections_of(path)
    assert [(s.key, s.text) for s in sections] == [("p1", "Visible.")]
    assert stats["hidden_runs"] == 1


def test_broken_style_and_bad_table_layout_require_review(tmp_path):
    import pytest
    from docx.enum.style import WD_STYLE_TYPE
    from docx.oxml.ns import qn

    from .sections import StepFailed

    document = Document()
    one = document.styles.add_style("Loop one", WD_STYLE_TYPE.PARAGRAPH)
    two = document.styles.add_style("Loop two", WD_STYLE_TYPE.PARAGRAPH)
    one.base_style, two.base_style = two, one
    document.add_paragraph("Do not infer visible text", style=one)
    path = tmp_path / "cycle.docx"
    document.save(path)
    with pytest.raises(StepFailed, match="cycle") as err:
        sections_of(path)
    assert err.value.needs_review

    document = Document()
    t = document.add_table(rows=1, cols=2)
    span = OxmlElement("w:gridSpan")
    span.set(qn("w:val"), "0")
    t.cell(0, 0)._tc.get_or_add_tcPr().append(span)
    document.save(path)
    with pytest.raises(StepFailed, match="column") as err:
        sections_of(path)
    assert err.value.needs_review


def test_hidden_table_style_and_a_local_exception(tmp_path):
    from docx.enum.style import WD_STYLE_TYPE

    document = Document()
    hidden = document.styles.add_style("Hidden grid", WD_STYLE_TYPE.TABLE)
    hidden.font.hidden = True
    based = document.styles.add_style("Based on hidden", WD_STYLE_TYPE.TABLE)
    based.base_style = hidden
    cell = document.add_table(rows=1, cols=1, style=based).cell(0, 0)
    cell.text = "Draft"
    cell.paragraphs[0].add_run("Final").font.hidden = False
    document.add_paragraph("Body")
    path = tmp_path / "table-style.docx"
    document.save(path)
    sections, stats = sections_of(path)
    assert [(s.key, s.text) for s in sections] == [("t1.r1.c1", "Final"), ("p1", "Body")]
    assert stats["hidden_runs"] == 1


def test_unresolved_visibility_or_grid_is_reviewed_before_conversion(tmp_path, monkeypatch):
    import hashlib

    import pytest
    from docx.enum.style import WD_STYLE_TYPE
    from docx.oxml.ns import qn

    from . import docx

    monkeypatch.setattr(docx, "convert", lambda *args: pytest.fail("converter should not run"))
    document = Document()
    special = document.styles.add_style("Special grid", WD_STYLE_TYPE.TABLE)
    conditional = OxmlElement("w:tblStylePr")
    conditional.set(qn("w:type"), "firstRow")
    props = OxmlElement("w:rPr")
    props.append(OxmlElement("w:vanish"))
    conditional.append(props)
    special.element.append(conditional)
    table = document.add_table(rows=1, cols=2, style=special)
    table.cell(0, 0).text = "Possibly hidden."
    path = tmp_path / "review.docx"

    def review(reason):
        document.save(path)
        original = path.read_bytes()
        with pytest.raises(docx.StepFailed, match=reason) as err:
            docx.extract(path, hashlib.sha256(original).hexdigest(), tmp_path)
        assert err.value.needs_review
        assert path.read_bytes() == original

    review("visibility")
    table.style = None  # the conditional style is no longer used
    column = OxmlElement("w:gridBefore")
    column.set(qn("w:val"), "999999999")
    table.rows[0]._tr.get_or_add_trPr().append(column)
    review("column")
