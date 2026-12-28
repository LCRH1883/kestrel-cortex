"""Offline regression checks for each staged engine/model combination. Synthetic inputs only."""
import shutil
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from caseorg_core.extraction import page_ocr
from caseorg_core.platform.fonts import font_path


def read(image, program):
    return page_ocr.recognize(image, program=program, dpi=300, fields=True, timeout=30)


def numbers(program, face):
    image = Image.new("RGB", (1650, 480), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(str(font_path(face)), 53)
    sample = "6. 7. The buyer received the order on May 8, 2024."
    for i, line in enumerate([sample, sample, "8. Payment of $1,250.00 remains due.", "9. The parties completed the work."]):
        draw.text((70, i*100+25), line, font=font, fill="black")
    for prefix, token, fraction in [("", "6.", .52), ("6. ", "7.", 1.12)]:
        left = 70 + draw.textlength(prefix, font=font)
        x, top, right, bottom = draw.textbbox((left, 125), token, font=font)
        y = round(top + (bottom - top)*fraction)
        draw.line((x, y, right, y), fill="black", width=3)
    result = read(image, program)
    hints = [(token["text"], token["mark"]) for token in result["words"] if token["mark"]]
    print(result["engine"], face, hints)
    if [(text[:1], kind) for text, kind in hints] != [("6", "struck"), ("7", "underlined")]:
        raise ValueError("Missed or misplaced number marks")


def invoice(program):
    image = Image.new("RGB", (1680, 930), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(str(font_path("DejaVuSans")), 48)
    rows = [["Item", "Quantity", "Price", "Amount"], ["Desk", "5", "20.00", "100.00"],
            ["Pens", "3", "10.00", "30.00"], ["Lamp", "2", "15.00", "30.00"], ["Chair", "5", "20.00", "100.00"]]
    for i, row in enumerate(rows):
        for x, value in zip((80, 550, 960, 1350), row, strict=True):
            draw.text((x, i*96+40), value, font=font, fill="black")
    for i, value in enumerate(["Invoice number INV-485", "Invoice date 2026-05-22", "Total USD 260.00"]):
        draw.text((80, i*95+580), value, font=font, fill="black")
    result = read(image, program)
    cells = {(cell["row"], cell["column"]): " ".join(result["words"][i]["text"] for i in cell["words"])
             for table in result["tables"] for cell in table}
    fields = {field["name"]: field["value"]["value"] for field in result["fields"]}
    print(result["fingerprint"], len(cells), fields)
    if cells != {(i, j): value for i, row in enumerate(rows) for j, value in enumerate(row)}:
        raise ValueError("Incorrect table cell or position")
    expected = {"BT-1": "INV-485", "BT-2": "2026-05-22", "BT-5": "USD", "BT-112": "260.00"}
    if not expected.items() <= fields.items():
        raise ValueError("Incorrect invoice suggestion")


if __name__ == "__main__":
    engine = Path(sys.argv[1] if len(sys.argv) > 1 else shutil.which("tesseract") or "").resolve(strict=True)
    for name in ("DejaVuSans", "NotoSansCJKkr-Regular"):
        numbers(engine, name)
    invoice(engine)
