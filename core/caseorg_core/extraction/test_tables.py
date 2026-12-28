"""Synthetic table grids must retain the displayed reading's words and geometry."""

import hashlib
from types import SimpleNamespace

import pdfplumber
import pytest
from fpdf import FPDF

from . import fixtures, pdf, tables


def reading(tmp_path, data):
    path = tmp_path / "displayed.pdf"
    path.write_bytes(data)
    blob = SimpleNamespace(path=path, sha256=hashlib.sha256(data).hexdigest())
    run = SimpleNamespace(rendition_id=None, version=SimpleNamespace(blob=blob))
    with pdfplumber.open(path) as doc:
        blocks = [pdf.page_text(p, p.page_number, "embedded") for p in doc.pages]
    return run, blocks


def values(rows):
    return [[cell["value"] for cell in cells] for _, _, _, cells in rows]


@pytest.mark.parametrize("ruled", [True, False])
def test_sparse_rows_and_provenance(tmp_path, ruled):
    run, blocks = reading(tmp_path, fixtures.statement_pdf(ruled=ruled, pages=2))
    rows = list(tables.pdf_rows(run, blocks[1:]))
    assert len(rows) == 5
    assert values(rows)[:3] == [
        ["Date", "Description", "Debit", "Credit"],
        ["2025-02-10", "Deposit", "", "500.00"],
        ["2025-02-11", "Repair", "210.00", ""],
    ]
    for n, (block, key, locator, cells) in enumerate(rows, 1):
        assert key == "p2:t1" and locator == f"p2:t1:r{n}"
        for cell in cells:
            if cell["value"]:
                assert block.text[cell["start"]:cell["end"]] == cell["value"]
            else:
                assert "start" not in cell and "end" not in cell
            left, top, right, bottom = cell["box"]
            assert 0 <= left < right <= 1 and 0 <= top < bottom <= 1


@pytest.mark.parametrize("options", [
    [], {"crop": []}, {"crop": [0, 0, 0, 1]}, {"crop": [0, -1, 1, 1]},
    {"crop": [0, 0, 1, float("nan")]}, {"columns": "0.5"}, {"columns": [False]},
    {"columns": [float("inf")]}, {"columns": [0.3, 0.3]}, {"columns": [0.5, 0.2]},
    {"columns": [i / 100 for i in range(1, 65)]},
    {"crop": [0.2, 0, 0.8, 1], "columns": [0.2]},
])
def test_options_reject_invalid_boxes_and_boundaries(options):
    with pytest.raises(ValueError):
        tables.validate_pdf_options(options)


def mixed_page():
    doc = FPDF()
    doc.set_font("Helvetica", size=11)
    doc.add_page()
    for border in (1, 0):
        for a, b, c in [("Label", "Details", "Count"), ("Product", "Short description", "1,250")]:
            doc.cell(45, 9, text=a, border=border)
            doc.cell(65, 9, text=b, border=border)
            doc.cell(32, 9, text=c, align="R", border=border)
            doc.ln(9)
        doc.ln(70)
    return bytes(doc.output())


def test_ruled_and_borderless_on_same_page_and_crop(tmp_path):
    run, blocks = reading(tmp_path, mixed_page())
    rows = list(tables.pdf_rows(run, blocks))
    assert [key for _, key, *_ in rows] == ["p1:t1"] * 2 + ["p1:t2"] * 2
    assert values(rows) == [["Label", "Details", "Count"], ["Product", "Short description", "1,250"]] * 2
    options = {"crop": [0.02, 0.25, 0.8, 0.6]}
    cropped = list(tables.pdf_rows(run, blocks, options=options))
    assert values(cropped) == values(rows)[2:]


def test_manual_columns_absolute_to_displayed_page(tmp_path):
    run, blocks = reading(tmp_path, fixtures.statement_pdf())
    options = {"crop": [0.2, 0, 0.9, 0.2], "columns": [0.5, 0.7]}
    rows = list(tables.pdf_rows(run, blocks, options=options))
    assert len(rows) == 5
    assert values(rows)[1:3] == [["Deposit", "", "500.00"], ["Repair", "210.00", ""]]
    assert [cell["box"][::2] for cell in rows[0][3]] == [[0.2, 0.5], [0.5, 0.7], [0.7, 0.9]]


def test_merged_grid_and_interleaved_quotes(tmp_path):
    doc = FPDF()
    doc.add_page()
    doc.set_font("Helvetica", size=11)
    doc.rect(10, 10, 120, 36)
    doc.line(10, 19, 130, 19)
    doc.line(50, 19, 50, 46)
    doc.line(90, 19, 90, 46)
    doc.line(50, 32, 130, 32)
    doc.text(12, 16, "All columns")
    doc.text(12, 25, "Top")
    doc.text(53, 25, "Other")
    doc.text(12, 38, "Bottom")
    doc.text(92, 38, "End")
    run, blocks = reading(tmp_path, bytes(doc.output()))
    rows = list(tables.pdf_rows(run, blocks))
    assert values(rows) == [["All columns", "", ""], ["Top Bottom", "Other", ""], ["", "", "End"]]
    assert rows[0][3][0]["column_span"] == 3
    wrapped = rows[1][3][0]
    assert wrapped["row_span"] == 2 and "start" not in wrapped and "end" not in wrapped
    assert [blocks[0].text[a:b] for a, b in wrapped["word_spans"]] == ["Top", "Bottom"]


def test_rendition_hash_verified_before_and_after(tmp_path):
    run, blocks = reading(tmp_path, fixtures.statement_pdf())
    run.rendition_id, run.rendition, run.version = 1, run.version, None
    rows = tables.pdf_rows(run, blocks)
    next(rows)
    run.rendition.blob.path.write_bytes(b"changed")
    with pytest.raises(pdf.StepFailed, match="changed"):
        list(rows)
    with pytest.raises(pdf.StepFailed, match="recorded hash"):
        list(tables.pdf_rows(run, blocks))


def test_invalid_or_repeated_page_and_limits(tmp_path):
    run, blocks = reading(tmp_path, fixtures.statement_pdf())
    with pytest.raises(ValueError, match="Duplicate"):
        list(tables.pdf_rows(run, blocks * 2))
    blocks[0].page = 3
    with pytest.raises(ValueError, match="Missing"):
        list(tables.pdf_rows(run, blocks))
    blocks[0].page = 1
    blocks[0].words *= 5001
    with pytest.raises(ValueError, match="complex"):
        list(tables.pdf_rows(run, blocks))


@pytest.mark.parametrize("options", [None, {"columns": [0.16, 0.45, 0.7]}])
def test_timed_parser_uses_only_geometry_and_verifies_rendition(tmp_path, options, monkeypatch):
    run, blocks = reading(tmp_path, mixed_page())
    run.rendition_id, run.rendition, run.version = 1, run.version, None
    invoke = tables.subprocess.run

    def check_request(command, **kwargs):
        assert "-I" in command and str(tmp_path) not in " ".join(command)
        assert "DJANGO_SETTINGS_MODULE" not in kwargs["env"]
        assert b"Product" not in kwargs["input"]
        result = invoke(command, **kwargs)
        assert b"Product" not in result.stdout
        return result

    monkeypatch.setattr(tables.subprocess, "run", check_request)
    assert list(tables.timed_pdf_rows(run, blocks, options=options)) == list(
        tables.pdf_rows(run, blocks, options=options))
    run.rendition.blob.path.write_bytes(b"changed")
    with pytest.raises(pdf.StepFailed, match="recorded hash"):
        list(tables.timed_pdf_rows(run, blocks))
    run.rendition.blob.path.unlink()
    with pytest.raises(FileNotFoundError):
        list(tables.timed_pdf_rows(run, blocks))


def test_timed_parser_killed_on_deadline(tmp_path, monkeypatch):
    run, blocks = reading(tmp_path, mixed_page())
    monkeypatch.setattr(tables, "PDF_TIMEOUT_S", 0.001)
    with pytest.raises(TimeoutError, match="timed out"):
        list(tables.timed_pdf_rows(run, blocks))


def test_fail_closed_on_mismatched_pinned_reading(tmp_path):
    run, blocks = reading(tmp_path, mixed_page())
    blocks[0].run_id = 123
    with pytest.raises(ValueError, match="different reading"):
        list(tables.timed_pdf_rows(run, blocks))
    run.pk = 123
    blocks[0].rotation = 90
    with pytest.raises(ValueError, match="geometry"):
        list(tables.pdf_rows(run, blocks))
    blocks[0].rotation = 0
    blocks[0].words[1][0] = 0
    with pytest.raises(ValueError, match="word offsets"):
        list(tables.pdf_rows(run, blocks))


def test_preflight_intersection_and_grid_budgets(tmp_path, monkeypatch):
    doc = FPDF()
    doc.add_page()
    for offset in range(10, 160, 2):
        doc.line(10, offset, 160, offset)
        doc.line(offset, 10, offset, 160)
    run, blocks = reading(tmp_path, bytes(doc.output()))
    with pytest.raises(ValueError, match="intersections"):
        list(tables.pdf_rows(run, blocks))
    run, blocks = reading(tmp_path, fixtures.statement_pdf())
    monkeypatch.setattr(tables, "_MAX_CELLS", 10)
    for options in ({}, {"columns": [0.2, 0.5, 0.7]}):
        with pytest.raises(ValueError, match="Too many cells"):
            list(tables.pdf_rows(run, blocks, options=options))


def test_offset_cropbox_coordinates(tmp_path):
    import io

    import pikepdf

    output = io.BytesIO()
    with pikepdf.Pdf.open(io.BytesIO(fixtures.statement_pdf())) as doc:
        doc.pages[0].CropBox = [15, 550, 550, 830]
        doc.save(output)
    run, blocks = reading(tmp_path, output.getvalue())
    rows = list(tables.timed_pdf_rows(run, blocks))
    assert len(rows) == 5
    left, top, *_ = rows[0][3][0]["box"]
    assert left == pytest.approx((28.35 - 15) / 535, abs=0.001)
    assert top == pytest.approx((28.35 - (841.89 - 830)) / 280, abs=0.001)


@pytest.mark.parametrize("sparse", [False, True])
def test_short_right_aligned_amounts_under_left_aligned_headers(tmp_path, sparse):
    doc = FPDF()
    doc.add_page()
    doc.set_font("Helvetica", size=11)
    rows = [("Date", "Debit", "Credit"), ("2025-02-10", "1", ""), ("2025-02-11", "", "3.00")]
    for i, row in enumerate(rows):
        doc.cell(42, 9, text=row[0])
        doc.cell(32, 9, text=row[1], align="R" if i else "L")
        if sparse:
            doc.cell(32, 9, text=row[2], align="R" if i else "L")
        doc.ln(9)
    run, blocks = reading(tmp_path, bytes(doc.output()))
    assert values(tables.pdf_rows(run, blocks))[:2] == [list(r[:3 if sparse else 2]) for r in rows[:2]]


def test_repeated_headers_across_mixed_page_and_batch_boundaries(tmp_path):
    run, blocks = reading(tmp_path, fixtures.paginated_statement_pdf())
    rows = list(tables.timed_pdf_rows(run, blocks[:5])) + list(tables.timed_pdf_rows(run, blocks[5:]))
    assert len({locator for _, _, locator, _ in rows}) == len(rows)
    header = ["Posting Date", "Details", "Withdrawals", "Deposits"]
    for page in range(1, 7):
        page_rows = values(row for row in rows if row[0].page == page)
        assert [row for row in page_rows if row[0] != "Activity summary"] == [
            header, [f"2026-04-{page:02d}", "Service fee", "2.70", ""],
            header, [f"2026-04-{page+10:02d}", "Adjustment", "", "1,027.06"],
        ]
    with pytest.raises(ValueError, match="five pages"):
        list(tables.timed_pdf_rows(run, blocks))


@pytest.mark.parametrize("ruled", [True, False])
def test_context_is_separate_from_the_original_grid_and_respects_crop(tmp_path, ruled):
    run, blocks = reading(tmp_path, fixtures.statement_pdf(ruled=ruled, pages=2))
    grid = list(tables.pdf_rows(run, blocks))
    sample = list(tables.timed_pdf_rows(run, blocks, include_context=True))
    assert [row for row in sample if not row[1].endswith(":text")] == grid
    outside = [row for row in sample if row[1].endswith(":text")]
    assert len(outside) == 2
    for page, (block, key, _, cells) in enumerate(outside, 1):
        cell, = cells
        assert key == f"p{page}:text" and cell["page_context"] == "below"
        assert cell["value"] == "Please check your statement and report any errors."
        assert block.text[cell["start"]:cell["end"]] == cell["value"]
    crop = {"crop": [0, 0, 1, 0.20]}
    cropped = list(tables.timed_pdf_rows(run, blocks, options=crop, include_context=True))
    assert cropped and all("report any errors" not in c["value"] for *_, cells in cropped for c in cells)


def test_manual_divider_through_word_keeps_offsets_and_warns(tmp_path):
    run, blocks = reading(tmp_path, fixtures.statement_pdf())
    block, = blocks
    word = next(w for w in block.words if block.text[w[0]:w[1]] == "Deposit")
    x = (word[2] * 2 + word[4]) / 3
    rows = tables.timed_pdf_rows(run, blocks, options={"columns": [x]}, include_context=True)
    uncertain = [c for *_, cells in rows for c in cells if c.get("crosses_boundary")]
    assert any("Deposit" in c["value"] for c in uncertain)
    for cell in uncertain:
        assert block.text[cell["start"]:cell["end"]] == cell["value"]


@pytest.mark.parametrize("manual", [False, True])
def test_receipt_with_wrapped_item_and_sparse_discount(tmp_path, manual):
    run, blocks = reading(tmp_path, fixtures.receipt_pdf())
    options = {"crop": [0, 0.11, 1, 0.35], "columns": [13/80, 45/80, 60/80]} if manual else None
    rows = list(tables.pdf_rows(run, blocks, options=options))
    assert values(rows)[-6:] == [
        ["Qty", "Item", "Unit", "Total"], ["2", "Paper labels", "3.50", "7.00"],
        ["", "blue pack", "", ""], ["1", "Stapler", "12.95", "12.95"],
        ["", "Discount", "", "-1.00"], ["", "Grand total", "", "18.95"],
    ]
    for block, _, _, cells in rows:
        for cell in cells:
            if cell["value"]:
                assert cell["value"] == block.text[cell["start"]:cell["end"]]


@pytest.mark.parametrize("rotation", [90, 180, 270])
def test_rotated_page_with_crop_preserves_display_coordinates(tmp_path, rotation):
    import io

    import pikepdf

    # The content stream counter-rotates around the centre of a square page.
    # It should read upright after the page's /Rotate transformation.
    doc = FPDF(format=(200, 200))
    doc.add_page()
    doc.set_font("Helvetica", size=10)
    with doc.rotation(rotation, x=100, y=100):
        doc.set_xy(20, 20)
        for row in [("Item", "Cost"), ("Brush", "17.50")]:
            for value in row:
                doc.cell(50, 10, text=value, border=1)
            doc.set_xy(20, 30)
    rotated = io.BytesIO()
    with pikepdf.Pdf.open(io.BytesIO(doc.output())) as pdf_doc:
        pdf_doc.pages[0].Rotate = rotation
        pdf_doc.pages[0].CropBox = [20, 20, 547, 547]
        pdf_doc.save(rotated)
    run, blocks = reading(tmp_path, rotated.getvalue())
    assert blocks[0].rotation == rotation
    rows = list(tables.timed_pdf_rows(run, blocks))
    assert values(rows) == [["Item", "Cost"], ["Brush", "17.50"]]
    amount = rows[-1][3][-1]
    assert amount["box"] == pytest.approx([(mm * 72 / 25.4 - 20) / 527 for mm in (70, 30, 120, 40)], abs=0.001)
    assert blocks[0].text[amount["start"]:amount["end"]] == "17.50"
    manual = {"crop": [0.05, 0.05, 0.65, 0.25], "columns": [0.32]}
    assert values(tables.pdf_rows(run, blocks, options=manual)) == values(rows)


def test_borderless_table_with_irregular_spacing_and_wider_footer(tmp_path):
    doc = FPDF(orientation="landscape")
    doc.add_page()
    doc.set_font("Helvetica", size=10)
    for y, row in enumerate([
        ("Date", "Memo", "Withdrawal", "Deposit"),
        ("2026-06-14", "Labels", "105.08", ""),
        ("2026-06-15", "Shipping", "", "41.06"),
    ]):
        for x, value in zip((10, 60, 135, 180), row):
            if value:
                doc.text(x, 16 + y * 7, value)
    # An extra, irregular gap inside a memo and a busy footer are poor anchors.
    doc.text(80, 23, "restock")
    for x, value in zip((10, 50, 90, 130, 170, 210), ("Reference", "008", "Branch", "123", "Page", "1")):
        doc.text(x, 37, value)
    run, blocks = reading(tmp_path, bytes(doc.output()))
    assert values(tables.pdf_rows(run, blocks))[:3] == [
        ["Date", "Memo", "Withdrawal", "Deposit"],
        ["2026-06-14", "Labels restock", "105.08", ""],
        ["2026-06-15", "Shipping", "", "41.06"],
    ]


def test_wrapped_cell_and_adjacent_unruled_table_retain_exact_offsets(tmp_path):
    doc = FPDF()
    doc.add_page()
    doc.set_font("Helvetica", size=10)
    doc.rect(10, 10, 70, 30)
    doc.line(10, 20, 80, 20)
    doc.line(45, 10, 45, 40)
    doc.text(12, 16, "Reference")
    doc.text(47, 16, "Details")
    doc.text(12, 25, "R-004")
    doc.text(47, 25, "First")
    doc.text(47, 32, "Second")
    doc.text(100, 16, "Date")
    doc.text(145, 16, "Amount")
    doc.text(100, 32, "2026-07-01")
    doc.text(145, 32, "190.22")
    run, blocks = reading(tmp_path, bytes(doc.output()))
    rows = list(tables.pdf_rows(run, blocks))
    assert values(rows) == [
        ["Reference", "Details"], ["R-004", "First\nSecond"],
        ["Date", "Amount"], ["2026-07-01", "190.22"],
    ]
    assert rows[1][1] != rows[-1][1]
    for block, _, _, cells in rows:
        assert all(block.text[c["start"]:c["end"]] == c["value"] for c in cells)


def test_same_width_banner_without_aligned_columns_does_not_hide_statement(tmp_path):
    doc = FPDF()
    doc.add_page()
    doc.set_font("Helvetica", size=10)
    for y, first, second, x in [
        (15, "Report", "Page 1", 175),
        (22, "Date", "Amount", 98),
        (29, "2026-08-01", "110.12", 98),
        (36, "2026-08-05", "93.18", 98),
    ]:
        doc.text(10, y, first)
        doc.text(x, y, second)
    run, blocks = reading(tmp_path, bytes(doc.output()))
    assert values(tables.pdf_rows(run, blocks))[-3:] == [
        ["Date", "Amount"], ["2026-08-01", "110.12"], ["2026-08-05", "93.18"],
    ]


def test_statement_grid_restarts_after_checks_and_keeps_spaced_rows(tmp_path):
    doc = FPDF()
    doc.add_page()
    doc.set_font("Helvetica", size=10)
    for y, row in [(20, ("Check", "Date", "Amount")), (25, ("101", "7/10", "18.55")),
                   (30, ("102", "7/18", "9.45"))]:
        for x, value in zip((20, 35, 62), row, strict=True):
            doc.text(x, y, value)
    for y, row in [(35, ("Date", "Description", "Debits", "Credits")),
                   (44, ("7/20", "Purchase", "62.00", "")), (49, ("", "Work supplies", "", "")),
                   (64, ("7/25", "Deposit", "", "104.25")),
                   (80, ("7/27", "Fee", "1.50", ""))]:
        for x, value in zip((20, 52, 110, 151), row, strict=True):
            if value:
                doc.text(x, y, value)
    doc.text(20, 97, "Balance summary")
    doc.text(20, 102, "Ending balance")
    doc.text(151, 102, "410.78")

    run, blocks = reading(tmp_path, bytes(doc.output()))
    rows = list(tables.timed_pdf_rows(run, blocks))
    assert values(rows) == [
        ["Check", "Date", "Amount"], ["101", "7/10", "18.55"], ["102", "7/18", "9.45"],
        ["Date", "Description", "Debits", "Credits"], ["7/20", "Purchase", "62.00", ""],
        ["", "Work supplies", "", ""], ["7/25", "Deposit", "", "104.25"], ["7/27", "Fee", "1.50", ""],
    ]
    assert len({key for _, key, _, _ in rows}) == 2
    for block, _, _, cells in rows:
        assert all(block.text[c["start"]:c["end"]] == c["value"] for c in cells if c["value"])
