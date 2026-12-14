"""Invented PDFs for tests and demo seeding. Never real material."""

import io
from datetime import datetime, timezone

from fpdf import FPDF
from PIL import Image, ImageDraw, ImageFont

from caseorg_core.platform.fonts import font_path

FONT = str(font_path("DejaVuSans"))


def _pdf() -> FPDF:
    pdf = FPDF(unit="pt", format="letter")
    pdf.set_auto_page_break(False)
    pdf.add_font("DejaVu", "", FONT)
    pdf.set_font("DejaVu", size=12)
    # Fixed date: the same inputs always give the same bytes (tests compare hashes).
    pdf.set_creation_date(datetime(2026, 1, 1, tzinfo=timezone.utc))
    return pdf


def text_pdf(pages: list[list[str]], title: str = "Synthetic document") -> bytes:
    """One page per entry; each entry is a list of lines."""
    pdf = _pdf()
    pdf.set_title(title)
    for lines in pages:
        pdf.add_page()
        y = 72
        for line in lines:
            pdf.text(72, y, line)
            y += 18
    return bytes(pdf.output())


def scanned_page_png(lines: list[str], width: int = 1275, height: int = 1650) -> bytes:
    """A 150 dpi 'scan' of typed lines, as an image with no text layer."""
    img = Image.new("L", (width, height), 255)
    draw = ImageDraw.Draw(img)
    font = ImageFont.truetype(FONT, 34)
    y = 150
    for line in lines:
        draw.text((150, y), line, fill=0, font=font)
        y += 60
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def mixed_pdf(native_lines: list[str], scanned_lines: list[str]) -> bytes:
    """Page 1 has embedded text; page 2 is only an image."""
    pdf = _pdf()
    pdf.add_page()
    y = 72
    for line in native_lines:
        pdf.text(72, y, line)
        y += 18
    pdf.add_page()
    pdf.image(io.BytesIO(scanned_page_png(scanned_lines)), x=0, y=0, w=612, h=792)
    return bytes(pdf.output())


def ev0042_email_pdf() -> bytes:
    """Demo item EV-0042: one email rendered to a fixed five-page PDF."""
    pages = [
        [
            "From: Northgate Property Holdings Ltd. <approvals@example.invalid>",
            "To: Jordan Lee",
            "Date: May 3, 2024",
            "Subject: Re: Renovation approval request",
            "",
            "Dear Jordan,",
            "Thank you for your request dated April 18, 2024.",
        ],
        ["We have forwarded the drawings to our consultant.", "They will review the balcony membrane details."],
        ["The consultant asked for a revised schedule of work.", "Please send it when convenient."],
        ["Our board meets on the second Tuesday of each month.", "Requests are considered in the order received."],
        [
            "To confirm the current position:",
            "The approval request is still pending.",
            "No decision has been made on the renovation.",
            "",
            "Regards,",
            "Property Manager, Northgate (synthetic)",
        ],
    ]
    return text_pdf(pages, title="EV-0042 email (synthetic)")
