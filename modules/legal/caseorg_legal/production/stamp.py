"""Production-number stamp on every page of a PDF copy (owner decision Q2: PDF copies yes, originals never).

The page content is kept as it is; a small overlay with "P-0001 · page 2 of 5" on a white box is drawn in the
bottom-right corner of each page. The overlay comes from fpdf2 (already used for every PDF the app writes) and is
merged with pikepdf (already a direct import of the extraction runtime), so no new dependency is added.

The result is deterministic: the same input bytes and number give the same output bytes, so a re-export of a
frozen edition is byte-for-byte the same.
"""

from __future__ import annotations

import io
from datetime import datetime, timezone as dt_timezone

import pikepdf
from fpdf import FPDF

FIXED_DATE = datetime(2026, 1, 1, tzinfo=dt_timezone.utc)
FONT_SIZE = 9  # points
MARGIN = 10  # points from the page edge


class StampError(ValueError):
    """The PDF could not be opened or written (damaged, or locked with a password)."""


def stamp_text(number: str, page: int, pages: int) -> str:
    return f"{number} · page {page} of {pages}" if pages > 1 else number


def _overlay(sizes: list[tuple[float, float]], number: str) -> bytes:
    doc = FPDF(unit="pt")
    doc.set_creation_date(FIXED_DATE)
    doc.set_auto_page_break(False)
    doc.set_margins(0, 0, 0)
    doc.set_font("Helvetica", "B", FONT_SIZE)
    for n, (w, h) in enumerate(sizes, start=1):
        doc.add_page(format=(w, h))
        text = stamp_text(number, n, len(sizes)).encode("latin-1", errors="replace").decode("latin-1")
        tw = doc.get_string_width(text) + 8
        th = FONT_SIZE + 6
        x, y = max(0.0, w - MARGIN - tw), max(0.0, h - MARGIN - th)
        doc.set_fill_color(255, 255, 255)
        doc.set_draw_color(0, 0, 0)
        doc.set_line_width(0.6)
        doc.set_xy(x, y)
        doc.cell(tw, th, text, border=1, fill=True, align="C")
    return bytes(doc.output())


def _overlay_page(pdf, page, mark, box) -> None:
    """As ``Page.add_overlay``, but under a fixed resource name (pikepdf picks a random one, which would make the
    output differ on every run)."""
    formx = pdf.copy_foreign(mark.as_form_xobject())
    existing = page.obj.get(pikepdf.Name.Resources, pikepdf.Dictionary()).get(pikepdf.Name.XObject,
                                                                           pikepdf.Dictionary())
    n = 0
    while pikepdf.Name(f"/CortexStamp{n}") in existing:
        n += 1
    name = page.add_resource(formx, pikepdf.Name.XObject, pikepdf.Name(f"/CortexStamp{n}"))
    placed = page.calc_form_xobject_placement(formx, name, box, allow_shrink=True, allow_expand=True)
    page.contents_add(b"q\n", prepend=True)
    page.contents_add(b"Q\n", prepend=False)
    page.contents_add(placed, prepend=False)


def stamp_pdf(data: bytes, number: str) -> tuple[bytes, int]:
    """(stamped bytes, page count). Raises StampError when the PDF can't be read or written."""
    try:
        with pikepdf.open(io.BytesIO(data)) as pdf:
            boxes = [pikepdf.Rectangle(page.mediabox) for page in pdf.pages]
            if not boxes:
                raise StampError("The PDF has no pages.")
            overlay = _overlay([(b.width, b.height) for b in boxes], number)
            with pikepdf.open(io.BytesIO(overlay)) as marks:
                for page, mark, box in zip(pdf.pages, marks.pages, boxes):
                    _overlay_page(pdf, page, mark, box)
                out = io.BytesIO()
                pdf.save(out, deterministic_id=True)
            return out.getvalue(), len(boxes)
    except pikepdf.PasswordError as exc:
        raise StampError("The PDF is locked with a password.") from exc
    except (pikepdf.PdfError, OSError, ValueError) as exc:
        if isinstance(exc, StampError):
            raise
        raise StampError("The PDF could not be read.") from exc
