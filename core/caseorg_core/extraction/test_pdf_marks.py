import os
import shutil
import subprocess

import pdfplumber
import pytest
from fpdf import FPDF

from caseorg_core.extraction import pdf, pdf_marks


def amended_pdf(path, lines):
    """`lines` is [[(text, style)], …]: style "" plain, "S" struck out, "U" underlined."""
    doc = FPDF()
    doc.add_page()
    for line in lines:
        for text, style in line:
            doc.set_font("Times", style=style, size=12)
            doc.write(8, text)
        doc.ln(8)
    doc.output(str(path))
    return path


def marked(page_text, kind):
    return [page_text.text[a:b] for a, b in page_text.geometry["marks"][kind]]


def test_struck_and_underlined_text_is_found_down_to_part_of_a_word(tmp_path):
    path = amended_pdf(tmp_path / "amended.pdf", [
        [("5. This paragraph is not changed at all.", "")],
        [("6.", "S"), ("7.", "U"), (" The transfer was ", ""), ("opposed", "S"), (" ", ""), ("brought", "U"),
         (" by the Defendants.", "")],
        [("8. A whole new paragraph that was added.", "U")],
    ])
    with pdfplumber.open(path) as doc:
        page = pdf.page_text(doc.pages[0], 1, "embedded")
    assert "6.7. The transfer was opposed brought by the Defendants." in page.text
    assert marked(page, "struck") == ["6.", "opposed"]
    assert marked(page, "underlined") == ["7.", "brought", "8. A whole new paragraph that was added."]
    line = page.text.split("\n")[1]
    at = page.text.index(line)
    assert pdf_marks.without_struck(line, page.geometry["marks"]["struck"], at) == (
        "7. The transfer was  brought by the Defendants."
    )


def test_a_page_without_rules_has_no_marks(tmp_path):
    path = amended_pdf(tmp_path / "plain.pdf", [[("1. Nothing here is struck or underlined.", "")]])
    with pdfplumber.open(path) as doc:
        page = pdf.page_text(doc.pages[0], 1, "embedded")
    assert page.geometry["marks"] == {"struck": [], "underlined": []}


def test_a_digit_between_two_strikes_and_a_decimal_between_underlines_stay_unmarked(tmp_path):
    path = amended_pdf(tmp_path / "amounts.pdf", [
        [("1. $", ""), ("3", "S"), ("5", ""), ("7", "S"), (" or ", ""),
         ("20", "U"), (".", ""), ("40", "U")],
    ])
    with pdfplumber.open(path) as doc:
        page = pdf.page_text(doc.pages[0], 1, "embedded")
    assert marked(page, "struck") == ["3", "7"]
    assert marked(page, "underlined") == ["20", "40"]
    assert pdf_marks.without_struck(page.text, page.geometry["marks"]["struck"]) == "1. $5 or 20.40"


RUNS = [
    [("5. This paragraph is not changed at all and runs on for long enough that it wraps onto a second line of "
      "the page, as paragraphs in a pleading do.", "")],
    [("6.", "S"), ("7.", "U"), (" The transfer was ", ""), ("opposed", "S"), (" ", ""), ("brought", "U"),
     (" by the Defendants.", "")],
    [("8. A whole new paragraph that was added and which is long enough to wrap around onto the following line "
      "of the page for certain.", "U")],
    [("9. An old paragraph struck out whole, long enough that the strike has to carry on to the second line of "
      "the page as well.", "S")],
]


def word_pdf(tmp_path, runs, font="Times New Roman", size=12):
    """A PDF made by a word processor from `runs` ([[(text, "" | "S" | "U")], …], one list per paragraph)."""
    soffice = shutil.which("soffice")
    if not soffice:
        pytest.skip("LibreOffice is not installed")
    from docx import Document
    from docx.shared import Pt

    doc = Document()
    for line in runs:
        paragraph = doc.add_paragraph()
        for text, style in line:
            run = paragraph.add_run(text)
            run.font.name, run.font.size = font, Pt(size)
            run.font.strike, run.font.underline = style == "S", style == "U"
    doc.save(str(tmp_path / "amended.docx"))
    subprocess.run(
        [soffice, "--headless", "--convert-to", "pdf", "--outdir", str(tmp_path), str(tmp_path / "amended.docx")],
        env={**os.environ, "HOME": str(tmp_path)}, capture_output=True, check=True, timeout=180,
    )
    return tmp_path / "amended.pdf"


@pytest.mark.parametrize("font,size", [("Times New Roman", 12), ("Arial", 11), ("Courier New", 10)])
def test_marks_are_found_in_a_pdf_made_from_a_word_document(tmp_path, font, size):
    """A word processor's PDF puts its letter boxes and rules differently from one drawn directly."""
    with pdfplumber.open(word_pdf(tmp_path, RUNS, font, size)) as made:
        page = pdf.page_text(made.pages[0], 1, "embedded")

    def said(kind):
        return [" ".join(piece.split()) for piece in marked(page, kind)]

    assert said("struck") == ["6.", "opposed", RUNS[3][0][0]]
    assert said("underlined") == ["7.", "brought", RUNS[2][0][0]]
