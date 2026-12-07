"""Invented DOCX, HTML, Markdown and image sources for tests and demo seeding. Never real material."""

import io

from docx import Document
from docx.enum.text import WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from PIL import Image, ImageDraw, ImageFont

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
HANGUL_EMOJI = "승인 요청은 보류 중입니다 😀 확인 바랍니다."
DELETED_WORD = "Zebracorn"   # tracked deletion: must not reach search text
HIDDEN_WORD = "Quokkaplan"   # hidden (w:vanish) run: must not reach search text


def _tracked_run(tag: str, text: str, rid: int) -> OxmlElement:
    """<w:del>/<w:ins> wrapping one run, as Word writes tracked changes."""
    wrapper = OxmlElement(tag)
    wrapper.set(qn("w:id"), str(rid))
    wrapper.set(qn("w:author"), "Synthetic Editor")
    wrapper.set(qn("w:date"), "2024-05-03T10:00:00Z")
    run = OxmlElement("w:r")
    t = OxmlElement("w:delText" if tag == "w:del" else "w:t")
    t.set(qn("xml:space"), "preserve")
    t.text = text
    run.append(t)
    wrapper.append(run)
    return wrapper


def notice_docx() -> bytes:
    """Two pages: headings, Hangul + emoji, a tracked deletion/insertion, hidden text,
    an explicit page break, then a table."""
    doc = Document()
    doc.add_heading("Synthetic notice of renovation request", level=1)
    doc.add_paragraph("The owner asked for approval of the balcony membrane work on April 18, 2024.")
    doc.add_paragraph(HANGUL_EMOJI)
    p = doc.add_paragraph("The request remains ")
    p._p.append(_tracked_run("w:del", f"{DELETED_WORD} ", 1))
    p._p.append(_tracked_run("w:ins", "pending ", 2))
    p.add_run("before the council.")
    hidden = doc.add_paragraph("Visible sentence before a hidden note. ")
    run = hidden.add_run(HIDDEN_WORD)
    run.font.hidden = True
    brk = doc.add_paragraph("End of page one.")
    brk.add_run().add_break(WD_BREAK.PAGE)
    doc.add_heading("Schedule of materials", level=2)
    table = doc.add_table(rows=3, cols=2)
    for r, (a, b) in enumerate([("Item", "Quantity"), ("Membrane rolls", "12"), ("Widgets", "215")]):
        table.cell(r, 0).text = a
        table.cell(r, 1).text = b
    doc.add_paragraph("Prepared by the property manager (synthetic).")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def hostile_html() -> bytes:
    """Every outbound-loading trick the sanitizer must remove, plus readable content."""
    return """<!doctype html>
<html><head>
<meta charset="utf-8">
<title>Synthetic newsletter</title>
<link rel="stylesheet" href="https://tracker.example.invalid/style.css">
<link rel="icon" href="https://tracker.example.invalid/favicon.ico">
<style>
@import url("https://tracker.example.invalid/import.css");
@font-face { font-family: X; src: url(https://tracker.example.invalid/font.woff); }
body { background: url('https://tracker.example.invalid/bg.png'); color: #222; }
h1 { color: #124; }
</style>
<script>fetch("https://tracker.example.invalid/beacon")</script>
<meta http-equiv="refresh" content="0; url=https://tracker.example.invalid/">
<base href="https://tracker.example.invalid/">
</head>
<body onload="alert(1)">
<h1>Owners' bulletin</h1>
<p>The council met on <b>May 3, 2024</b> to discuss the balcony membrane.</p>
<img src="https://tracker.example.invalid/pixel.gif" alt="tracking pixel" width="1" height="1">
<img src="x" onerror="fetch('https://tracker.example.invalid/onerror')">
<p style="background-image: url(https://tracker.example.invalid/p.png); color: red">Styled paragraph text.</p>
<h2>Decisions</h2>
<ul><li>Refer the complaint to the envelope consultant.</li><li>승인 요청 보류 😀 메모</li></ul>
<table><tr><th>Item</th><th>Status</th></tr><tr><td>Membrane</td><td>Pending</td></tr></table>
<form action="https://tracker.example.invalid/submit" method="post">
<input name="q" value="secret"><button>Send</button></form>
<iframe src="https://tracker.example.invalid/frame"></iframe>
<p>Read more at <a href="https://tracker.example.invalid/more" onclick="steal()">our site</a>.</p>
<p hidden>Hidden paragraph text.</p>
<svg><image href="https://tracker.example.invalid/svg.png"/></svg>
<object data="https://tracker.example.invalid/obj"></object>
<video src="https://tracker.example.invalid/v.mp4" poster="https://tracker.example.invalid/poster.png"></video>
</body></html>
""".encode("utf-8")


def hostile_markdown() -> bytes:
    return """# Site visit notes

Visited the balcony on **May 8, 2024** with the consultant.
Water staining near the drain.

<script>fetch("https://tracker.example.invalid/md")</script>
<img src="https://tracker.example.invalid/raw.png">

![photo of drain](https://tracker.example.invalid/drain.jpg)

## Follow-up

- Ask for the membrane warranty.
- 승인 요청 보류 😀 확인

| Item | Status |
| --- | --- |
| Drain | Stained |
""".replace("\n", "\r\n").encode("utf-8")


def text_image(lines: list[str], size=(1400, 500), dpi: tuple[int, int] | None = None, fmt="PNG",
               mode="L") -> bytes:
    """A photographed/scanned note: typed lines on a plain background, no text layer."""
    img = Image.new(mode, size, 255 if mode == "L" else (255, 255, 255, 255))
    draw = ImageDraw.Draw(img)
    font = ImageFont.truetype(FONT, 44)
    y = 80
    for line in lines:
        draw.text((80, y), line, fill=0 if mode == "L" else (0, 0, 0, 255), font=font)
        y += 80
    buf = io.BytesIO()
    kwargs = {"dpi": dpi} if dpi else {}
    img.save(buf, format=fmt, **kwargs)
    return buf.getvalue()


def site_photo_png() -> bytes:
    """RGBA without DPI metadata: exercises alpha removal and an assumed DPI."""
    return text_image(["Site notice (synthetic)", "Delivered 215 widgets to unit 4"], mode="RGBA")
