"""Paired qualification of mixed-script OCR readings on synthetic raster originals."""

import hashlib
import re

import pytest
from PIL import Image, ImageDraw, ImageFont

from caseorg_core.platform.fonts import font_path

from . import pdf


ROWS = (
    ("출금", "CAD -1,245.70"),
    ("거래일", "2026-06-18"),
    ("참조 번호", "REF-8472"),
)


def character_error_rate(actual: str) -> float:
    expected = " ".join(literal for row in ROWS for literal in row)
    observed = " ".join(actual.split())
    previous = list(range(len(observed) + 1))
    for i, left in enumerate(expected, 1):
        current = [i]
        for j, right in enumerate(observed, 1):
            current.append(min(previous[j] + 1, current[-1] + 1, previous[j - 1] + (left != right)))
        previous = current
    return previous[-1] / len(expected)


def score(page: pdf.PageText) -> tuple[int, int]:
    text = page.text
    spans = []
    literals = [literal for row in ROWS for literal in row]
    for literal in literals:
        pattern = r"\s+".join(map(re.escape, literal.split()))
        match = re.search(rf"(?<!\w){pattern}(?!\w)", text)
        if not match:
            spans.append(None)
            continue
        boxes = [word for word in page.words if word[0] < match.end() and word[1] > match.start()]
        assert boxes and all(0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1 for _, _, x0, y0, x1, y1 in boxes)
        spans.append((match.start(), min(box[2] for box in boxes), min(box[3] for box in boxes),
                      max(box[4] for box in boxes), max(box[5] for box in boxes)))
    layout = 0
    for index, (left, right) in enumerate(zip(spans, spans[1:])):
        if left is None or right is None or left[0] >= right[0]:
            continue
        if index % 2 == 0:  # Label and value share a row, in distinct columns.
            layout += left[3] < right[1] and max(left[2], right[2]) < min(left[4], right[4])
        else:  # The following row appears below the value.
            layout += left[4] < right[2]
    return sum(span is not None for span in spans), layout


@pytest.mark.parametrize("angle", [0, 2])
def test_mixed_script_raster_preserves_literals_and_reading_order(tmp_path, angle):
    src = tmp_path / "statement.pdf"
    img = Image.new("RGB", (1400, 900), "white")
    draw = ImageDraw.Draw(img)
    font = ImageFont.truetype(str(font_path("NotoSansCJKkr-Bold")), 65)
    for index, (label, value) in enumerate(ROWS):
        y = 150 + index * 190
        draw.text((120, y), label, fill="black", font=font)
        draw.text((620, y), value, fill="black", font=font)
    img.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor="white").save(src, resolution=300)
    digest = hashlib.sha256(src.read_bytes()).hexdigest()

    first = tmp_path / "first.pdf"
    pdf.run_ocr(src, first, "eng+kor", extra=["--mode", "force"], deskew=True)
    (baseline,) = pdf.pages_of(first, "ocr")
    work = tmp_path / "current"
    work.mkdir()
    current = pdf.extract(src, digest, work)
    (page,) = current.pages
    assert page.origin == "ocr" and page.page == 1
    assert hashlib.sha256(src.read_bytes()).hexdigest() == digest

    baseline_score, current_score = score(baseline), score(page)
    baseline_cer = character_error_rate(baseline.text)
    current_cer = character_error_rate(page.text)
    print(f"angle={angle} baseline={baseline_score} current={current_score} "
          f"baseline_CER={baseline_cer:.3f} current_CER={current_cer:.3f} tools={current.tool_versions}")
    assert current_score == (2 * len(ROWS), 2 * len(ROWS) - 1)
    assert current_cer <= baseline_cer
