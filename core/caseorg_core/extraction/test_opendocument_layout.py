"""OpenDocument table wrappers must not drop visible cells or expose folded ones."""

import hashlib

import pytest

from . import vendor_formats
from .sections import StepFailed
from .test_vendor_formats import ODF_NS, ODS_MEDIA, ODT_MEDIA, _build_odf


def read(tmp_path, content, *, sheet=True, styles=""):
    path = tmp_path / ("ledger.ods" if sheet else "note.odt")
    media, body = (ODS_MEDIA, "spreadsheet") if sheet else (ODT_MEDIA, "text")
    payload = _build_odf(
        media,
        f'<office:document-content {ODF_NS}><office:body><office:{body}>'
        f'{content}</office:{body}></office:body></office:document-content>',
        {"styles.xml": styles.encode()} if styles else None,
    )
    path.write_bytes(payload)
    return vendor_formats.extract(path, hashlib.sha256(payload).hexdigest(), tmp_path, media_type=media)


def row(*values, repeat=1):
    cells = "".join(f"<table:table-cell><text:p>{v}</text:p></table:table-cell>" for v in values)
    return f'<table:table-row table:number-rows-repeated="{repeat}">{cells}</table:table-row>'


@pytest.mark.parametrize("sheet", [False, True])
def test_grouped_tables_keep_the_visible_columns_and_suppress_folded_text(tmp_path, sheet):
    table = f"""<table:table table:name="거래">
      <table:table-columns><table:table-column/></table:table-columns>
      <table:table-column-group table:display="false">
        <table:table-column-group><table:table-column table:number-columns-repeated="2"/></table:table-column-group>
      </table:table-column-group>
      <table:table-columns><table:table-column/></table:table-columns>
      <table:table-header-rows>{row("Date", "Internal", "Note", "Amount")}</table:table-header-rows>
      <table:table-row-group table:display="false">
        <table:table-row-group>{row("Private", repeat=2)}</table:table-row-group>
      </table:table-row-group>
      <table:table-rows>{row("2026-09-22", "Reserved", "Memo", "500")}</table:table-rows>
    </table:table>"""
    reading = read(tmp_path, table, sheet=sheet)
    visible = ["Date\t\t\tAmount", "2026-09-22\t\t\t500"]
    if sheet:
        assert [s.key for s in reading.sections] == ["s1:r1", "s1:r4"]
        assert [s.text for s in reading.sections] == visible
        assert reading.details["hidden_columns"] == reading.details["hidden_rows"] == 2
        assert set(reading.sections[1].geometry["attributes"]) == {"A", "D"}
    else:
        section, = reading.sections
        assert section.text == "\n".join(visible)
        assert section.geometry == {"rows": 2, "columns": 4}


def test_sheet_style_from_styles_xml_is_applied_before_row_extraction(tmp_path):
    styles = f"""<office:document-styles {ODF_NS}><office:styles>
      <style:style style:name="Hidden" style:family="table">
        <style:table-properties table:display="false"/>
      </style:style>
    </office:styles></office:document-styles>"""
    tables = (f'<table:table table:style-name="Hidden">{row("Removed")}</table:table>'
              f'<table:table>{row("Filed")}</table:table>')
    result = read(tmp_path, tables, styles=styles)
    assert [(s.key, s.text) for s in result.sections] == [("s2:r1", "Filed")]
    assert result.details["hidden_sheets"] == 1


def test_text_hidden_sections_and_nested_lists_in_a_cell(tmp_path):
    content = """<text:section text:name="Skip" text:display="none"><text:p>Old draft</text:p></text:section>
    <table:table><table:table-row><table:table-cell>
       <text:p>Schedule</text:p><text:list><text:list-item><text:p>납부 완료</text:p></text:list-item></text:list>
    </table:table-cell></table:table-row></table:table>"""
    reading = read(tmp_path, content, sheet=False)
    assert [(s.type, s.text) for s in reading.sections] == [("table", "Schedule 납부 완료")]


def test_invalid_visibility_needs_review(tmp_path):
    table = f'<table:table><table:table-row-group table:display="bad">{row("Check")}</table:table-row-group></table:table>'
    with pytest.raises(StepFailed) as error:
        read(tmp_path, table)
    assert error.value.needs_review


def test_odt_repeated_cells_are_limited_before_expansion(tmp_path, monkeypatch):
    monkeypatch.setattr(vendor_formats, "MAX_ROW_CHARS", 12)
    repeated = """<table:table><table:table-row><table:table-cell table:number-columns-repeated="5">
      <text:p>Area</text:p></table:table-cell></table:table-row></table:table>"""
    with pytest.raises(StepFailed) as error:
        read(tmp_path, repeated, sheet=False)
    assert error.value.needs_review


def ledger():
    content = f"""<office:document-content {ODF_NS}><office:body><office:spreadsheet>
    <table:table table:name="거래">
      <table:table-column/><table:table-column table:visibility="collapse"/><table:table-column/>
      <table:table-rows>
        {row("Date", "Internal", "Debit")}
        {row("2026-04-02", "private", "10.25")}
      </table:table-rows>
    </table:table></office:spreadsheet></office:body></office:document-content>"""
    return _build_odf(ODS_MEDIA, content)
