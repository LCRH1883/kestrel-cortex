"""Synthetic checks shared by packaged Mac and Linux readers."""
import os

import pytest
from fpdf import FPDF

from . import page_ocr, pdf_scan


def test_coordinates_and_missing_confidence():
    result = page_ocr.validate({"width": 150, "height": 42, "schema": 1, "language": "en+ko", "status": "read",
                                "words": [{"line": 0, "confidence": None, "box": [1, 3, 56, 39],
                                           "mark": None, "text": "청구"}]}, (150, 42), 71, 95)
    assert result["lines"][0]["x"] == 72
    assert result["lines"][0]["confidence"] is None
    result["words"][0]["box"] = [1, 0, 151, 5]
    with pytest.raises(ValueError):
        page_ocr.validate(result, (150, 42))


def test_wrong_pin_never_launches(monkeypatch):
    monkeypatch.setenv("CASEORG_PAGE_OCR", "/bin/sh")
    monkeypatch.setenv("CASEORG_PAGE_OCR_SHA256", "0"*64)
    with pytest.raises(ValueError):
        page_ocr.installed()


def test_marks_require_a_matching_reviewed_token():
    page = {"text": "6. 7. The order", "tokens": [[{"text": text} for text in ("6-", "7.", "The", "order")]], "lines": [{"start": 0, "end": 15}],
            "suggestions": [{"line": 0, "word": 0, "kind": "struck"}, {"line": 0, "word": 1, "kind": "underlined"}]}
    assert pdf_scan.apply_marks(page, []) == {"struck": [], "underlined": []}
    assert pdf_scan.apply_marks(page, [0, 1]) == {"struck": [[0, 2]], "underlined": [[3, 5]]}
    for bad in [[-1], [True], [2], {}]:
        with pytest.raises(pdf_scan.runtime.ReviewUnavailable):
            pdf_scan.apply_marks(page, bad)
    page["text"] = "7. 6. The order"
    with pytest.raises(pdf_scan.runtime.ReviewUnavailable):
        pdf_scan.apply_marks(page, [0])
    page["text"] = "7. The order"
    with pytest.raises(pdf_scan.runtime.ReviewUnavailable):
        pdf_scan.apply_marks(page, [0])


@pytest.mark.skipif(not os.getenv("CASEORG_PAGE_OCR"), reason="requires staged offline reader")
def test_packaged_reader():
    doc = FPDF(unit="pt", format=(410, 240))
    doc.add_page()
    doc.set_font("Helvetica", size=15)
    for y, line in enumerate(["Invoice number INV-485", "Invoice date 2026-05-22", "Total USD 1234.00"]):
        doc.text(40, 60+y*45, line)
    data = bytes(doc.output())
    reading = pdf_scan.read(data)
    assert "INV-485" in " ".join(line["text"] for line in reading["lines"])
    assert any(field["value"]["value"] == "INV-485" for field in reading["fields"])
    assert "INV-485" in pdf_scan.read(data, region=(.05, .12, .95, .3))["lines"][0]["text"]


def test_reviewed_cells_keep_only_unambiguous_original_values():
    cells = [{"words": [1], "text": "합계"}, {"words": [2], "text": "125.00", "box": [0, 0, 1, 1]},
             {"words": [3, 4], "text": "Paid USD"}]
    page = {"regions": [{"cells": cells}], "tokens": [
        [{"text": "Ttle"}], [{"text": "합계"}, {"text": "125.00"}], [{"text": "Paid"}, {"text": "USD"}]
    ]}

    def review(amount):
        page["text"] = f"Title\n{amount}\nPaid USD"
        page["lines"] = [{"start": 0, "end": 5}, {"start": 6, "end": 6 + len(amount)},
                         {"start": 7 + len(amount), "end": 15 + len(amount)}]
        return pdf_scan.reviewed_regions(page)[0]["cells"]

    assert [cell["text"] for cell in review("합계  125.00")] == ["합계", "125.00", "Paid USD"]
    changed = review("합계 1250.00")
    assert changed[0] == {"text": "합계"}
    assert changed[1] == {"text": "", "needs_review": True, "box": [0, 0, 1, 1]}
    assert [cell["text"] for cell in review("합계 1 250.00")] == ["", "", "Paid USD"]
    assert cells[1]["text"] == "125.00"
    cells[1]["words"] = [999]
    assert review("합계 125.00")[1]["needs_review"]


def test_verified_replacement_uses_only_original_boxes_and_corrected_offsets():
    from . import pdf_review_geometry

    tokens = [{"text": word, "box": [i * .2, .1, i * .2 + .1, .2]}
              for i, word in enumerate(["대금", "125.00", "USD"])]
    page = {"text": "대금 125.00 USD", "lines": [{"start": 0, "end": 13}],
            "tokens": [tokens], "words": [[0, 13, 0, .1, .5, .2]]}
    corrected = pdf_review_geometry.corrected(page, {"0": "대금  1250.00 USD"})
    assert pdf_scan.word_boxes(corrected) == corrected["words"]
    for bad in ([], {"1": 1}, {"0": True}, {"0": 2}, {"0": [0, 0, 1, 1]}):
        with pytest.raises(pdf_scan.runtime.ReviewUnavailable):
            pdf_scan.word_boxes(corrected, bad)
    boxes = pdf_scan.word_boxes(corrected, {"0": 1})
    assert [corrected["text"][a:b] for a, b, *_ in boxes] == ["대금", "1250.00", "USD"]
    assert boxes[1][2:] == tokens[1]["box"]
    assert corrected["lines"][0]["verified_word"] == 1
    for edit in ("합계 1250.00 USD", "대금 USD USD", "대금 1250.00", "대금 1250.00 CAD USD"):
        with pytest.raises(pdf_scan.runtime.ReviewUnavailable):
            pdf_scan.word_boxes(pdf_review_geometry.corrected(page, {"0": edit}), {"0": 1})


def test_repeat_scan_checks_both_readings_and_each_word_box_before_offering_verification():
    from types import SimpleNamespace

    from . import pdf_review_geometry as geometry

    def read(lines):
        result = geometry._ocr({"lines": [
            {"text": text, "polygon": [[0, 0], [1, 0], [1, .2], [0, .2]], "confidence": .8}
            for text in lines
        ]})
        result["tokens"] = [[{"text": word, "box": [i * .2, 0, i * .2 + .1, .2]}
                             for i, word in enumerate(text.split())] for text in lines]
        return result

    original = "합계 125 USD"
    page = geometry.corrected(read([original]), {"0": "합계 1250 USD"})
    boxes = pdf_scan.word_boxes(page, {"0": 1})
    block = SimpleNamespace(text=page["text"], words=boxes, geometry={"pdf_review": {"lines": page["lines"]}})
    fresh = read(["Heading", original])
    repeated = geometry.retain_reviewed_lines(block, fresh)
    assert repeated["previously_verified"] == {"1": 1}
    assert "verified_word" not in repeated["lines"][1]
    assert pdf_scan.word_boxes(repeated)[-1] == repeated["words"][1]
    assert pdf_scan.word_boxes(repeated, {"1": 1})[-2][2:] == boxes[1][2:]
    for word in (0, 1):
        moved = read([original])
        moved["tokens"][0][word]["box"][0] += .01
        result = geometry.retain_reviewed_lines(block, moved)
        assert result["text"] == block.text
        assert not result["previously_verified"]
    for lines in ([original, original], ["합계 120 USD"]):
        other = read(lines)
        assert geometry.retain_reviewed_lines(block, other) == other
    block.geometry["pdf_review"]["lines"] *= 2
    assert geometry.retain_reviewed_lines(block, fresh) == fresh


def test_line_edits_keep_confirmed_marks_on_unchanged_numbers_and_wrapped_words():
    old = "제목\n6.7. 대금 was due\nlast week in May"
    new = "𠀀\n6.7. 대금 became due\nlast week in June"
    marks = {"struck": [[3, 5], [old.index("due"), old.index(" in")]], "underlined": [[5, 7]]}
    moved = pdf_scan.remap_line_edits({"marks": marks}, old, new)["marks"]
    assert [new[a:b] for a, b in moved["struck"]] == ["6.", "due\nlast week"]
    assert moved["underlined"] == [[4, 6]]
    assert marks["struck"][0] == [3, 5]
    for changed in (new.replace("6.7.", "6.8."), new.replace("week", "month"),
                    new.replace("due", "due due"), new.replace("due\n", "due ")):
        with pytest.raises(pdf_scan.runtime.ReviewUnavailable):
            pdf_scan.remap_line_edits({"marks": marks}, old, changed)


def test_line_edits_do_not_transfer_a_mark_to_a_neighbouring_copy():
    geometry = {"marks": {"struck": [[0, 2]]}}
    for changed in ["7. Apples\n6. Apples", "6. Pears\n6. Pears", "6. 6. Apples\n7. Pears"]:
        with pytest.raises(pdf_scan.runtime.ReviewUnavailable):
            pdf_scan.remap_line_edits(geometry, "6. Apples\n7. Pears", changed)


def test_mark_conflict_points_to_changed_part_of_wrapped_strike_after_blank_separator():
    old = "Title\n\nThe amount was due\nlast week in May"
    new = "제목\n\nThe amount became due\nlast month in May"
    lines = [{"start": i} for i in (0, new.index("The"), new.index("last"))]
    marks = {"struck": [[old.index("due"), old.index(" in")]]}
    with pytest.raises(pdf_scan.runtime.ReviewLineIssue) as issue:
        pdf_scan.remap_line_edits({"marks": marks}, old, new, lines)
    assert issue.value.line == 2
    assert "Line 3" in str(issue.value)
    assert "month" not in str(issue.value)


def test_conflicts_across_lines_skip_touching_edges_and_ignore_duplicate_selections():
    page = {"suggestions": [{"line": 0}, {"line": 1}, {"line": 2}],
            "selected": {"struck": [2, 1, 2], "underlined": [0]},
            "accepted": {"struck": [[13, 16], [7, 10], [13, 16]], "underlined": [[0, 3]]}}
    merged = {"struck": [[2, 4], [7, 10], [13, 16]], "underlined": [[0, 3], [10, 15]]}
    with pytest.raises(pdf_scan.runtime.ReviewLineIssue) as issue:
        pdf_scan.check_mark_conflicts(page, merged)
    assert issue.value.line == 0
    assert issue.value.suggestions == [0, 2]
    pdf_scan.check_mark_conflicts(page, {"struck": [[3, 4], [7, 10], [13, 16]], "underlined": [[0, 3], [10, 13]]})
