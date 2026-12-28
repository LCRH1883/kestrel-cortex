"""OCR paragraph layout must stay anchored to the displayed PDF."""

import pytest

from . import pdf, pdf_ocr


class Page:
    width = height = 100
    cropbox = mediabox = (0, 0, 100, 100)
    rotation = 0

    def __init__(self, rows):
        self.rows = rows

    def extract_words(self, **kwargs):
        return [dict(text=text, x0=x, x1=end, top=y*10, bottom=y*10+5)
                for y, row in enumerate(self.rows, start=1)
                for text, x, end in row]


def test_hangul_and_overlapping_numbers_keep_rendered_order_and_offsets():
    page = Page([[("계", 10, 15), ("약", 15, 20)], [("200", 20, 44), ("만", 35, 41), ("원", 41, 47)]])
    result = pdf.page_text(page, 1, "ocr", "계약\n\n200만원\n")
    assert result.text == "계약\n\n200만원"
    assert [result.text[a:b] for a, b, *_ in result.words] == ["계", "약", "200", "만", "원"]
    assert result.words[2][2:5] == [0.2, 0.2, 0.44]
    assert pdf.normalize_for_search(result.text) == "계약 200만원"


@pytest.mark.parametrize("bad", ["", "12", "1200 원", "12 원 3", "1 2 원", "12 달러"])
def test_sidecar_cannot_add_drop_or_replace_characters(bad):
    page = Page([[("12", 10, 20), ("원", 22, 30)]])
    assert pdf.page_text(page, 1, "ocr", bad).text == "12 원"
    assert pdf.page_text(page, 1, "embedded", "12원").text == "12 원"


def test_soft_wrap_requires_wide_contiguous_line_and_same_margin():
    text = "Long phrase\ncontinues.\n\nEnd"
    for x, margin, sep in [(46, 10, " "), (55, 10, "\n"), (46, 30, "\n")]:
        page = Page([[("Long", 10, 45), ("phrase", x, 85)], [("continues.", margin, 65)], [("End", 10, 30)]])
        result = pdf.page_text(page, 1, "ocr", text)
        assert result.text == f"Long phrase{sep}continues.\n\nEnd"
        assert result.text[slice(*result.words[-1][:2])] == "End"


def test_language_retry_protects_mixed_content_and_rejects_truncation():
    prose = "기록 확인을 위한 문서입니다. " * 9
    assert pdf_ocr.korean_prose(prose)
    for extra in ["Mixed language", "A42", "a@b.com", "$400"]:
        assert not pdf_ocr.korean_prose(prose + extra)
    assert not pdf_ocr.korean_prose("짧은 글")
    assert not pdf_ocr.improves_korean([prose], [])
    assert not pdf_ocr.improves_korean([prose], [prose[:80]])
    assert not pdf_ocr.improves_korean([prose + " 3456"], [prose + " 3459"])
    assert pdf_ocr.improves_korean([prose + " AB"], [prose + " 자료"])


@pytest.mark.parametrize("outcome", ["confirmed", "conflicting", "unavailable"])
def test_numeric_change_needs_corroboration_per_page(tmp_path, monkeypatch, outcome):
    prose = "보관 기록 확인용 자료입니다. " * 7
    first = [prose + "22 14", prose + "3"]
    retry = [prose + "2월 14일", prose + "3"]
    calls = []

    def read(src, dest, languages, *, dpi=300, **kwargs):
        assert languages == "kor" and kwargs["deskew"]
        calls.append((dest, dpi))
        if dpi == 350 or outcome == "confirmed":
            return retry
        if outcome == "unavailable":
            raise pdf.StepFailed("ocr", "test")
        return [prose + "2", prose + "14 3"]

    monkeypatch.setattr(pdf, "run_ocr", read)
    candidate, review = pdf._retry_korean(tmp_path / "source.pdf", tmp_path / "retry.pdf", first)
    assert candidate == retry and review == (outcome != "confirmed")
    assert [dpi for _, dpi in calls] == [350, 300]
    assert calls[0][0] != calls[1][0]
