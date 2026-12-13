"""Spreadsheet readers fail closed on malformed or oversized packages."""

import hashlib
import io
from zipfile import ZipFile

import pytest

from caseorg_core.documents.detect import UnsupportedFile, detect
from . import fixtures, pdf, sheets


def read(tmp_path, data, kind="xlsx", *, include_hidden=()):
    path = tmp_path / "blob"
    path.write_bytes(data)
    return sheets.extract(path, hashlib.sha256(data).hexdigest(), tmp_path, "", kind=kind,
                          include_hidden=include_hidden)


def modify(member, replace):
    output = io.BytesIO()
    with ZipFile(io.BytesIO(fixtures.statement_xlsx())) as source, ZipFile(output, "w") as edited:
        for name in source.namelist():
            data = source.read(name)
            edited.writestr(name, replace(data) if name == member else data)
    return output.getvalue()


def test_macro_and_fake_workbook(tmp_path):
    path = tmp_path / "blob"
    path.write_bytes(b"not a workbook")
    with pytest.raises(UnsupportedFile):
        detect(path, "file.xlsx")
    path.write_bytes(fixtures.statement_xlsx())
    with ZipFile(path, "a") as archive:
        archive.writestr("xl/vbaProject.bin", b"synthetic")
    with pytest.raises(UnsupportedFile):
        detect(path, "file.xlsx")


@pytest.mark.parametrize("transform", [
    lambda xml: xml.replace(b'r="2"', b'r="20001"', 1),
    lambda xml: b'<!DOCTYPE worksheet>' + xml,
    lambda xml: xml.replace(b'r="A2"', b'r="XFD2"', 1),
])
def test_unsafe_grid_or_dtd_is_not_published(tmp_path, transform):
    data = modify("xl/worksheets/sheet1.xml", transform)
    with pytest.raises(pdf.StepFailed):
        read(tmp_path, data)


def test_cached_formula_and_hidden_cells(tmp_path):
    data = modify("xl/worksheets/sheet1.xml", lambda xml: xml.replace(b"</f><v></v>", b"</f><v>15</v>"))
    result = read(tmp_path, data)
    assert result.details["hidden_sheets"] == result.details["hidden_columns"] == result.details["hidden_rows"] == 1
    assert result.details["merged_ranges"]["1"] == ["A5:B5"]
    assert result.details["hidden_locations"] == {
        "1": {"rows": [4], "columns": [7]}, "2": {"state": "hidden"},
    }
    assert result.sections[2].geometry["attributes"]["D"]["cached"] == "15"
    assert result.sections[2].geometry["attributes"]["D"]["cache_state"] == "unverified"
    assert "=10+5" in result.sections[2].text
    assert all("Excluded" not in b.text for b in result.sections)


def test_covered_values_never_become_indexable_or_citable(tmp_path):
    data = modify("xl/worksheets/sheet1.xml", lambda xml: xml.replace(b"A5:B5", b"A2:B3"))
    result = read(tmp_path, data)
    assert result.details["covered_cells"] == 3
    header, first, second = result.sections
    assert first.geometry["attributes"]["A"]["merged"] == "A2:B3"
    assert "B" not in first.geometry["attributes"]
    assert not {"A", "B"}.intersection(second.geometry["attributes"])
    assert first.text.startswith("2025-03-01\t\t10.25")
    assert second.text.startswith("\t\t\t=10+5")
    assert all(value not in str(result.sections) for value in ("Refund", "03/04/2025", fixtures.HANGUL_EMOJI))
    assert (tmp_path / "blob").read_bytes() == data


def test_overlapping_merged_ranges_are_ambiguous(tmp_path):
    data = modify("xl/worksheets/sheet1.xml", lambda xml: xml.replace(
        b'<mergeCell ref="A5:B5"/>', b'<mergeCell ref="A2:B3"/><mergeCell ref="B3:D3"/>'))
    with pytest.raises(pdf.StepFailed, match="Overlapping merged"):
        read(tmp_path, data)


def test_errors_and_cached_formula_errors_stay_separate(tmp_path):
    data = modify("xl/worksheets/sheet1.xml", lambda xml: xml.replace(
        b'<c r="D3"><f>10+5</f><v></v></c>',
        b'<c r="C3" t="e"><v>#N/A</v></c><c r="D3" t="e"><f>10/0</f><v>#DIV/0!</v></c>'))
    result = read(tmp_path, data)
    row = result.sections[2]
    assert row.geometry["attributes"]["C"]["type"] == "e"
    assert row.geometry["attributes"]["D"]["cache_state"] == "error"
    assert row.geometry["attributes"]["D"]["cached"] == "#DIV/0!"
    assert "#N/A\t=10/0" in row.text and "#DIV/0!" not in row.text
    assert result.details["error_cells"] == 2
    assert result.details["missing_formula_results"] == 0


def test_mac_date_system_and_very_hidden_sheet(tmp_path):
    from datetime import date

    from openpyxl import Workbook
    from openpyxl.utils.datetime import CALENDAR_MAC_1904

    book = Workbook()
    book.epoch = CALENDAR_MAC_1904
    book.active.append([date(2026, 2, 17), "000007"])
    secret = book.create_sheet("Excluded name")
    secret.sheet_state = "veryHidden"
    secret.append(["Excluded value"])
    data = io.BytesIO()
    book.save(data)
    result = read(tmp_path, data.getvalue())
    assert result.details["epoch"].startswith("1904")
    assert result.details["hidden_locations"] == {"2": {"state": "veryHidden"}}
    assert [s.text for s in result.sections] == ["2026-02-17\t000007"]
    assert "Excluded" not in str(result.details)


@pytest.mark.parametrize("state, group, other", [
    ("hidden", "sheets", "very_hidden"),
    ("veryHidden", "very_hidden", "sheets"),
])
def test_each_intersecting_hidden_group_requires_its_own_selection(tmp_path, state, group, other):
    from openpyxl import Workbook

    book = Workbook()
    book.active.append(["Public"])
    secret = book.create_sheet("Private")
    secret.sheet_state = state
    secret.append(["Sheet only", "Column"])
    secret.append(["Row", "Both"])
    secret.row_dimensions[2].hidden = True
    secret.column_dimensions["B"].hidden = True
    data = io.BytesIO()
    book.save(data)

    for include, expected in [
        ((other, "rows", "columns"), []),
        ((group,), ["Sheet only"]),
        ((group, "rows"), ["Sheet only", "Row"]),
        ((group, "columns"), ["Sheet only\tColumn"]),
        ((group, "columns", "rows"), ["Sheet only\tColumn", "Row\tBoth"]),
    ]:
        result = read(tmp_path, data.getvalue(), include_hidden=include)
        public, *extra = result.sections
        assert public.text == "Public" and not public.geometry["attributes"]["A"].get("hidden")
        assert [row.text.rstrip("\t") for row in extra] == expected
        assert all(attr["hidden"] for row in extra for attr in row.geometry["attributes"].values())


def test_csv_upload_and_extraction_share_the_size_limit(tmp_path):
    path = tmp_path / "statement.csv"
    path.write_bytes(b"a,b\n" * (2 * 1024 * 1024))
    assert detect(path, path.name)[0] == "csv"
    with path.open("ab") as stream:
        stream.write(b"x")
    with pytest.raises(UnsupportedFile, match="8 MiB"):
        detect(path, path.name)
    with pytest.raises(ValueError, match="8 MiB"):
        sheets._csv_source(path, {})


def test_csv_unicode_quotes_and_exact_offsets(tmp_path):
    text = 'Date;Description;Amount\n2026-01-10;"거래 😀";123.40\n'
    result = read(tmp_path, text.encode("utf-8-sig"), "csv")
    assert result.details["delimiter"] == ";"
    row = result.sections[1]
    start, end = row.geometry["cells"][2]
    assert row.text[start:end] == "123.40"
    with pytest.raises(pdf.StepFailed):
        read(tmp_path, b'Date,Amount\n"unterminated', "csv")


def test_preserves_exact_values_and_missing_formula_state(tmp_path):
    data = modify("xl/worksheets/sheet1.xml", lambda xml: xml.replace(b"<v>10.25</v>", b"<v>1234567890123456.7800</v>"))
    result = read(tmp_path, data)
    _, amount, formula = result.sections
    attributes = amount.geometry["attributes"]
    assert amount.text.split("\t")[2] == attributes["C"]["raw"] == "1234567890123456.7800"
    assert amount.text.split("\t")[5] == "0007"
    assert attributes["F"]["raw"] == "7"
    assert attributes["A"]["type"] == "d"
    assert amount.text.startswith("2025-03-01\t")
    assert "G" not in attributes
    assert formula.geometry["attributes"]["D"]["cache_state"] == "missing"
    assert result.details["formulas"] == result.details["missing_formula_results"] == 1


def test_zero_height_and_width_are_hidden(tmp_path):
    def transform(xml):
        return xml.replace(b'hidden="1" width="13"', b'width="0"').replace(b'hidden="1"', b'ht="0"')

    result = read(tmp_path, modify("xl/worksheets/sheet1.xml", transform))
    assert result.details["hidden_columns"] == result.details["hidden_rows"] == 1
    assert all("Excluded" not in str((b.geometry, b.text)) for b in result.sections)


@pytest.mark.parametrize(("member", "transform"), [
    ("xl/worksheets/sheet1.xml", lambda xml: xml.replace(b'r="A2"', b'r="A4"')),
    ("xl/worksheets/sheet1.xml", lambda xml: xml.replace(b'r="B2"', b'r="A2"')),
    ("xl/worksheets/sheet1.xml", lambda xml: xml.replace(b'A5:B5', b'A5:XFD5')),
    ("xl/worksheets/sheet1.xml", lambda xml: xml.replace(b'hidden="1"', b'hidden="maybe"')),
    ("xl/worksheets/sheet1.xml", lambda xml: xml.replace(b'<v>10.25</v>', b'<v>NaN</v>')),
    ("xl/worksheets/sheet1.xml", lambda xml: xml.replace(b'<sheetFormatPr ', b'<sheetFormatPr zeroHeight="1" ')),
    ("xl/worksheets/sheet1.xml", lambda xml: xml.replace(b'defaultRowHeight="15"', b'defaultRowHeight="0"')),
    ("xl/worksheets/sheet1.xml", lambda xml: xml.replace(b'<sheetFormatPr ', b'<sheetFormatPr defaultColWidth="0" ')),
    ("_rels/.rels", lambda xml: xml.replace(b"<Relationship ", b'<Relationship TargetMode="External" ', 1)),
])
def test_bad_workbook_metadata_needs_review(tmp_path, member, transform):
    with pytest.raises(pdf.StepFailed) as error:
        read(tmp_path, modify(member, transform))
    assert error.value.needs_review


@pytest.mark.parametrize("member", ["XL/workbook.xml", "../worksheet.xml", "xl/embeddings/item.xml"])
def test_ambiguous_or_unsafe_package_members(tmp_path, member):
    path = tmp_path / "blob"
    path.write_bytes(fixtures.statement_xlsx())
    with ZipFile(path, "a") as archive:
        archive.writestr(member, b"synthetic")
    with pytest.raises(UnsupportedFile):
        detect(path, "test.xlsx")


def test_macro_content_type_is_rejected_even_with_plain_filename(tmp_path):
    path = tmp_path / "blob"
    path.write_bytes(modify("[Content_Types].xml", lambda xml: xml.replace(b"styles+xml", b"vbaProject")))
    with pytest.raises(UnsupportedFile):
        detect(path, "test.xlsx")


def test_worker_time_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(sheets, "TIME_LIMIT", -1)
    with pytest.raises(pdf.StepFailed, match="too long"):
        read(tmp_path, fixtures.statement_xlsx())


@pytest.mark.parametrize(("codec", "label"), [
    ("utf-16", "거래"), ("cp949", "거래"), ("cp1252", "Coût"), ("utf-8", "거래 😀"),
])
def test_preview_and_override_match_citable_csv_lines(tmp_path, codec, label):
    options = {"delimiter": "|", "encoding": codec}
    path = tmp_path / "blob"
    data = f'Name|Amount\r\n\r\n"{label}\r\nitem, ""A"""|12.3400\r\n'.encode(codec)
    path.write_bytes(data)
    assert detect(path, "data.csv")[0] == "csv"
    preview = sheets.csv_preview(path, options)
    assert preview["encoding"] == codec
    assert preview["delimiter"] == "|"
    assert preview["rows"] == [["Name", "Amount"], [f'{label}\r\nitem, "A"', "12.3400"]]
    assert preview["line_ranges"] == [(1, 1), (3, 4)]
    assert preview["record_numbers"] == [1, 3]
    assert not preview["truncated"]
    result = sheets.extract(path, hashlib.sha256(data).hexdigest(), tmp_path, "", kind="csv", csv_options=options)
    row = result.sections[1]
    assert result.details["csv_options"] == options
    assert (row.line_start, row.line_end) == (3, 4)
    assert row.text == "\t".join(preview["rows"][1])
    assert row.geometry["row"] == 3
    assert path.read_bytes() == data


def test_preview_limits_and_auto_detection(tmp_path):
    path = tmp_path / "blob"
    path.write_bytes(("one\ttwo\n" * 20).encode("utf-16"))
    preview = sheets.csv_preview(path)
    assert (preview["encoding"], preview["delimiter"], preview["bom"]) == ("utf-16", "\t", True)
    assert len(preview["rows"]) == 10
    assert preview["truncated"]


def test_csv_single_quotes_multiline_blank_records_and_date_warnings(tmp_path):
    path = tmp_path / "blob"
    data = (b"Date;Memo;Posting\r\n\r\n01/02/2026;'Travel;\r\ncity''s rail';03.04.26\r\n"
            b"2-2-2026;13/01/2026;2026-01-02\r\n 12/1/2026 ;00/01/2026;01/02/0000\r\n")
    path.write_bytes(data)
    options = {"encoding": "auto", "delimiter": ";", "quoting": "single"}
    sample = sheets.csv_preview(path, options)
    assert sample["quotechar"] == "'"
    assert sample["record_numbers"] == [1, 3, 4, 5]
    assert sample["line_ranges"] == [(1, 1), (3, 4), (5, 5), (6, 6)]
    assert sample["ambiguous_date_columns"] == [[], [1, 3], [], [1]]
    assert sample["rows"][1] == ["01/02/2026", "Travel;\r\ncity's rail", "03.04.26"]
    result = sheets.extract(path, hashlib.sha256(data).hexdigest(), tmp_path, "", kind="csv", csv_options=options)
    assert result.details["csv_options"] == options
    assert result.details["quotechar"] == "'"
    assert [row.key for row in result.sections] == ["s1:r1", "s1:r3", "s1:r4", "s1:r5"]
    assert [row.text for row in result.sections] == ["\t".join(row) for row in sample["rows"]]
    assert path.read_bytes() == data


def test_csv_no_quoting_preserves_literal_quotes(tmp_path):
    path = tmp_path / "blob"
    path.write_bytes(b'Name,Amount\n"unclosed,12.34\n')
    with pytest.raises(ValueError, match="quoting"):
        sheets.csv_preview(path)
    sample = sheets.csv_preview(path, {"quoting": "none"})
    assert sample["quotechar"] is None
    assert sample["rows"][1] == ['"unclosed', "12.34"]
    assert sheets.csv_options({"quoting": "double"}) == sheets.csv_options()


@pytest.mark.parametrize("options", [
    [], {"encoding": "unicode_escape"}, {"encoding": []}, {"delimiter": "||"}, {"quotechar": "'"},
    {"quoting": None}, {"quoting": []}, {"quoting": "auto"}, {"quoting": "escape"},
])
def test_unsupported_csv_options(options):
    with pytest.raises(ValueError):
        sheets.csv_options(options)


@pytest.mark.parametrize("data", [
    b"a,b\x00c", b"\xef\xbb\xbfa,b\xff", b"a" * 32769, b"," * 256, b"," * 100_000,
])
def test_csv_preview_and_extraction_reject_bad_records(tmp_path, data):
    path = tmp_path / "blob"
    path.write_bytes(data)
    with pytest.raises(ValueError):
        sheets.csv_preview(path)
    with pytest.raises(pdf.StepFailed):
        read(tmp_path, data, "csv")


def test_csv_counts_even_blank_cells_and_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(sheets, "MAX_CELLS", 4)
    with pytest.raises(pdf.StepFailed):
        read(tmp_path, b",,\na,b", "csv")
    monkeypatch.setattr(sheets, "MAX_ROWS", 2)
    with pytest.raises(pdf.StepFailed):
        read(tmp_path, b"\n\n1", "csv")
