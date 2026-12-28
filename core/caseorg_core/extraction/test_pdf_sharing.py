import io

import pikepdf
import pytest
from fpdf import FPDF

from .pdf_sharing import UnsafePdf, check_pdf


def _pdf():
    doc = FPDF()
    doc.add_page()
    doc.set_font("Helvetica", size=12)
    doc.cell(0, 8, "Synthetic document")
    return bytes(doc.output())


def test_visible_text_is_shareable_but_not_a_flattened_redaction():
    check_pdf(_pdf())
    with pytest.raises(UnsafePdf, match="text layer"):
        check_pdf(_pdf(), raster_only=True)


@pytest.mark.parametrize(("mark", "reason"), [
    ("comment", "comments"),
    ("redaction", "unapplied redactions"),
    ("nested_hidden_text", "invisible text"),
])
def test_embedded_unsafe_content_is_refused(mark, reason):
    output = io.BytesIO()
    with pikepdf.open(io.BytesIO(_pdf())) as pdf:
        page = pdf.pages[0]
        if mark == "nested_hidden_text":
            hidden = pdf.make_stream(b"BT 3 Tr (Synthetic secret) Tj ET")
            hidden.Subtype = pikepdf.Name.Form
            hidden.BBox = pikepdf.Array([0, 0, 100, 100])
            page.add_resource(hidden, pikepdf.Name.XObject, pikepdf.Name("/Hidden"))
            page.contents_add(b"/Hidden Do")
        else:
            subtype = pikepdf.Name.Text if mark == "comment" else pikepdf.Name.Redact
            page.obj.Annots = pikepdf.Array([pikepdf.Dictionary(
                Type=pikepdf.Name.Annot, Subtype=subtype, Rect=pikepdf.Array([0, 0, 100, 100]),
                Contents=pikepdf.String("Synthetic secret"),
            )])
        pdf.save(output)
    with pytest.raises(UnsafePdf, match=reason):
        check_pdf(output.getvalue())


def test_invalid_pdf_is_refused():
    with pytest.raises(UnsafePdf, match="could not be fully inspected"):
        check_pdf(b"%PDF-1.7 invalid")


def test_visible_content_check_recognizes_simple_text_and_refuses_overpainting():
    from .pdf_sharing import UncertainPdf, copy_visible_content

    clean = _pdf()
    clean_copy = copy_visible_content(clean)
    with pikepdf.open(io.BytesIO(clean_copy)) as rebuilt:
        assert "/Info" not in rebuilt.trailer
        assert b"Synthetic document" in rebuilt.pages[0].Contents.read_bytes()

    output = io.BytesIO()
    with pikepdf.open(io.BytesIO(clean)) as pdf:
        pdf.pages[0].contents_add(b"0 g 0 0 595 842 re f")
        pdf.save(output)
    with pytest.raises(UncertainPdf, match="conceal"):
        copy_visible_content(output.getvalue())
