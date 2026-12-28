"""Check export PDF structure before it leaves the scope of the evidence vault."""

from __future__ import annotations

import io
from contextlib import closing
from threading import Lock

import pikepdf

PDFIUM_LOCK = Lock()
TEXT_OPERATORS = {"Tj", "TJ", "'", '"'}


class UnsafePdf(ValueError):
    """A readable explanation without any source content."""


def check_pdf(data: bytes, *, raster_only: bool = False, allow_ocr: bool = False) -> None:
    """Refuse known hidden PDF channels and, when requested, any page text."""
    try:
        with pikepdf.open(io.BytesIO(data), attempt_recovery=False) as pdf:
            if pdf.is_encrypted or not pdf.pages:
                raise UnsafePdf("The PDF is encrypted or has no pages.")
            if "/Prev" in pdf.trailer:
                raise UnsafePdf("The PDF contains earlier revisions.")
            if any(key in pdf.Root for key in ("/AcroForm", "/Names", "/OCProperties", "/AA")):
                raise UnsafePdf("The PDF contains forms, embedded data, actions or optional layers.")
            if isinstance(pdf.Root.get("/OpenAction"), pikepdf.Dictionary):
                raise UnsafePdf("The PDF contains an action that runs on opening.")
            for page in pdf.pages:
                _check_object(page.obj)
                _check_stream(page, raster_only=raster_only, allow_ocr=allow_ocr)
            for obj in pdf.objects:
                if not isinstance(obj, (pikepdf.Dictionary, pikepdf.Stream)):
                    continue
                _check_object(obj)
                if obj.get("/Subtype") == "/Form" or obj.get("/PatternType") == 1:
                    _check_stream(obj, raster_only=raster_only, allow_ocr=allow_ocr)
            if pdf.get_warnings():
                raise UnsafePdf("The PDF could not be fully inspected.")
    except UnsafePdf:
        raise
    except (pikepdf.PdfError, OSError, ValueError, TypeError, RuntimeError, OverflowError):
        raise UnsafePdf("The PDF could not be fully inspected.") from None


def _check_object(obj) -> None:
    if obj.get("/Annots") or obj.get("/Type") == "/Annot":
        raise UnsafePdf("The PDF contains comments, annotations or unapplied redactions.")
    if any(key in obj for key in ("/OC", "/EF", "/AF", "/AA", "/ActualText", "/Alt")):
        raise UnsafePdf("The PDF contains optional, embedded or alternate content.")
    if obj.get("/SMask", pikepdf.Name("/None")) != pikepdf.Name("/None") and obj.get("/Type") == "/ExtGState":
        raise UnsafePdf("The PDF uses a graphics mask that can hide content.")
    if obj.get("/ca") == 0 or obj.get("/CA") == 0:
        raise UnsafePdf("The PDF uses transparency that can hide content.")


def _check_stream(stream, *, raster_only: bool, allow_ocr: bool) -> None:
    for operands, operator in pikepdf.parse_content_stream(stream):
        op = str(operator)
        if not allow_ocr and op == "Tr" and (len(operands) != 1 or operands[0] not in (0, 1, 2, 4, 5, 6)):
            raise UnsafePdf("The PDF contains invisible text.")
        if op in {"BDC", "DP"} and any(
            isinstance(operand, pikepdf.Dictionary) and ("/ActualText" in operand or "/Alt" in operand)
            for operand in operands
        ):
            raise UnsafePdf("The PDF contains alternate text.")
        if raster_only and op in TEXT_OPERATORS:
            raise UnsafePdf("The redacted copy still contains a text layer.")


class UncertainPdf(UnsafePdf):
    """The structure needs a visible-only copy before it can be shared."""


SIMPLE_TEXT_OPS = {
    "J", "j", "w", "q", "Q", "BT", "ET", "Tf", "Td", "TD", "Tm", "T*", "Tc", "Tw",
    "TL", "Ts", *TEXT_OPERATORS,
}
SIMPLE_FONTS = {
    "/Helvetica", "/Helvetica-Bold", "/Helvetica-Oblique", "/Helvetica-BoldOblique",
    "/Courier", "/Courier-Bold", "/Courier-Oblique", "/Courier-BoldOblique",
    "/Times-Roman", "/Times-Bold", "/Times-Italic", "/Times-BoldItalic",
}


def copy_visible_content(data: bytes, *, raster_only: bool = False) -> bytes:
    """Copy a strictly limited page representation into a fresh, searchable container."""
    import pypdfium2 as pdfium

    try:
        with pikepdf.open(io.BytesIO(data), attempt_recovery=False) as pdf, pikepdf.Pdf.new() as output:
            if raster_only and (
                set(pdf.docinfo) - {"/CreationDate"}
                or set(pdf.Root) - {"/Type", "/Pages", "/OpenAction", "/PageLayout"}
            ):
                raise UncertainPdf("The redacted PDF contains additional document information.")
            text_pages = []
            for index, page in enumerate(pdf.pages):
                instructions = list(pikepdf.parse_content_stream(page))
                if raster_only and _is_flat_image(page, instructions):
                    continue
                if raster_only or not _is_simple_text(page, instructions):
                    raise UncertainPdf("The PDF page has content that could conceal text or image data.")
                text_pages.append(index)
                left, bottom, right, top = page.mediabox
                clean = output.add_blank_page(page_size=(float(right - left), float(top - bottom)))
                clean.obj.MediaBox = pikepdf.Array([left, bottom, right, top])
                clean.obj.Rotate = page.rotation
                _copy_text_resources(output, page, clean, instructions)
                clean.obj.Contents = output.make_stream(pikepdf.unparse_content_stream(instructions))
            if raster_only:
                return data
            with PDFIUM_LOCK, pdfium.PdfDocument(data) as document:
                for index in text_pages:
                    _require_text_in_bounds(document, index)
            result = io.BytesIO()
            output.save(result, deterministic_id=True)
            return result.getvalue()
    except UnsafePdf:
        raise
    except (pikepdf.PdfError, pdfium.PdfiumError, OSError, ValueError, TypeError, RuntimeError, OverflowError):
        raise UnsafePdf("The visible PDF content could not be verified.") from None


def _is_simple_text(page, instructions) -> bool:
    resources = page.resources
    if (
        set(resources) - {"/Font", "/ProcSet"} or page.cropbox != page.mediabox
        or page.obj.get("/UserUnit", 1) != 1 or "/Group" in page.obj
    ):
        return False
    for font in resources.get("/Font", pikepdf.Dictionary()).values():
        if (font.get("/Subtype") != "/Type1" or str(font.get("/BaseFont")) not in SIMPLE_FONTS
                or set(font) - {"/Type", "/Subtype", "/BaseFont", "/Encoding"}):
            return False
        if font.get("/Encoding", pikepdf.Name("/WinAnsiEncoding")) != "/WinAnsiEncoding":
            return False
    return all(
        str(operator) in SIMPLE_TEXT_OPS
        or (str(operator) in {"g", "G", "rg", "RG"} and all(value == 0 for value in operands))
        for operands, operator in instructions
    )


def _copy_text_resources(output, source_page, target_page, instructions) -> None:
    fonts = source_page.resources.get("/Font", pikepdf.Dictionary())
    safe_fonts = pikepdf.Dictionary()
    names = {}
    for index, (name, font) in enumerate(sorted(fonts.items())):
        safe_name = pikepdf.Name(f"/F{index}")
        names[name] = safe_name
        safe_fonts[safe_name] = output.make_indirect(pikepdf.Dictionary(
            Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=font.BaseFont,
        ))
        if "/Encoding" in font:
            safe_fonts[safe_name].Encoding = pikepdf.Name.WinAnsiEncoding
    target_page.obj.Resources = pikepdf.Dictionary(Font=safe_fonts)
    for index, (operands, operator) in enumerate(instructions):
        if str(operator) == "Tf":
            source_name, size = operands
            if str(source_name) not in names or size <= 0:
                raise UncertainPdf("The PDF uses text that could not be verified as visible.")
            instructions[index] = ([names[str(source_name)], size], operator)


def _is_flat_image(page, instructions) -> bool:
    if page.cropbox != page.mediabox or tuple(page.mediabox)[:2] != (0, 0):
        return False
    content = [(operands, str(operator)) for operands, operator in instructions if str(operator) not in {"J", "w"}]
    if [operator for _, operator in content] != ["q", "cm", "Do", "Q"]:
        return False
    width, height = tuple(page.mediabox)[2:]
    if tuple(content[1][0]) != (width, 0, 0, height, 0, 0):
        return False
    resources = page.resources
    if set(resources) - {"/XObject", "/ProcSet"}:
        return False
    images = resources.get("/XObject", pikepdf.Dictionary())
    name, = content[2][0]
    if set(images) != {str(name)}:
        return False
    image = images[name]
    return (
        image.get("/Subtype") == "/Image"
        and image.get("/ColorSpace") == "/DeviceRGB"
        and image.get("/Filter") == "/FlateDecode"
        and image.get("/BitsPerComponent") == 8
        and not set(image) - {
            "/Subtype", "/Type", "/ColorSpace", "/Filter", "/BitsPerComponent",
            "/Width", "/Height", "/Length", "/DecodeParms",
        }
    )


def _require_text_in_bounds(document, index) -> None:
    with closing(document[index]) as page, closing(page.get_textpage()) as text:
        left, bottom, right, top = page.get_bbox()
        for char in range(text.count_chars()):
            x0, y0, x1, y1 = text.get_charbox(char)
            if x1 <= x0 or y1 <= y0:
                if text.get_text_range(char, 1).strip():
                    raise UncertainPdf("The PDF contains text with no visible area.")
            elif x0 < left or y0 < bottom or x1 > right or y1 > top:
                raise UncertainPdf("The PDF contains text outside the visible page.")


def blank_excluded_pages(data: bytes, included_pages: set[int]) -> bytes:
    """Preserve one-based page references without carrying excluded content."""
    try:
        with pikepdf.open(io.BytesIO(data), attempt_recovery=False) as source, pikepdf.Pdf.new() as output:
            if included_pages - set(range(1, len(source.pages) + 1)):
                raise UnsafePdf("A selected page is outside the exported PDF.")
            if len(included_pages) == len(source.pages):
                return data
            for number, page in enumerate(source.pages, start=1):
                if number in included_pages:
                    output.pages.append(page)
                else:
                    output.add_blank_page()
            output.remove_unreferenced_resources()
            result = io.BytesIO()
            output.save(result, deterministic_id=True)
            return result.getvalue()
    except UnsafePdf:
        raise
    except (pikepdf.PdfError, OSError, ValueError, TypeError, RuntimeError):
        raise UnsafePdf("The selected PDF pages could not be prepared.") from None
