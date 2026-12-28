"""Freezing a Word file to PDF never contacts an address written in the file. Made-up files, and a listener on this
machine that notes every request."""

import io
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import docx
import pdfplumber
import pytest

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import outside_links
from caseorg_core.drafts import services, wordfile
from caseorg_core.drafts.models import WorkingDocument
from caseorg_core.drafts.testing import client_for, setup_proceedings
from caseorg_core.extraction import docx as evidence_docx
from caseorg_core.platform import tools

needs_libreoffice = pytest.mark.skipif(not tools.available("soffice"), reason="LibreOffice is not installed here")

REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de0000000c49444154789c63f8cfc0000003010100c9fe92ef"
    "0000000049454e44ae426082")
DRAWING = """<w:p><w:r><w:drawing>
 <wp:inline xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing">
 <wp:extent cx="900000" cy="900000"/><wp:docPr id="{n}" name="Photo {n}"/>
 <a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">
 <a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">
 <pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">
 <pic:nvPicPr><pic:cNvPr id="{n}" name="Photo"/><pic:cNvPicPr/></pic:nvPicPr>
 <pic:blipFill><a:blip r:link="{rid}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>
 <pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="900000" cy="900000"/></a:xfrm>
 <a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic>
 </a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>"""


def field(code, shown="shown text"):
    return (f'<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText xml:space="preserve"> {code} '
            f'</w:instrText></w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>{shown}</w:t></w:r>'
            '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>')


def ole(rid, picture=""):
    return ('<w:p><w:r><w:object><v:shape xmlns:v="urn:schemas-microsoft-com:vml" id="s1" style="width:90pt;height:90pt">'
            f'{picture}</v:shape><o:OLEObject xmlns:o="urn:schemas-microsoft-com:office:office" Type="Link" '
            f'ProgID="Excel.Sheet.12" ShapeID="s1" DrawAspect="Content" r:id="{rid}" UpdateMode="Always"/>'
            '</w:object></w:r></w:p>')


def word_file(body="", rels=(), settings_rels=()):
    """A one-line Word file with ``body`` added. ``rels``: (id, kind, address) outside links of the text."""
    buf = io.BytesIO()
    d = docx.Document()
    d.add_paragraph("The buyer ordered goods.")
    d.save(buf)
    out = io.BytesIO()

    def outside(rows):
        return "".join(f'<Relationship Id="{i}" Type="{REL}/{kind}" Target="{url}" TargetMode="External"/>'
                       for i, kind, url in rows).encode()

    with zipfile.ZipFile(buf) as z, zipfile.ZipFile(out, "w") as new:
        for info in z.infolist():
            raw = z.read(info.filename)
            if info.filename == "word/document.xml":
                raw = raw.replace(b"<w:sectPr", body.encode() + b"<w:sectPr", 1)
            elif info.filename == "word/_rels/document.xml.rels":
                raw = raw.replace(b"</Relationships>", outside(rels) + b"</Relationships>")
            elif info.filename == "word/settings.xml" and settings_rels:
                head, sep, rest = raw.partition(b"<w:zoom")
                raw = head + b'<w:attachedTemplate r:id="rT"/>' + sep + rest
                if b"xmlns:r=" not in raw:
                    raw = raw.replace(b"<w:settings ", f'<w:settings xmlns:r="{REL}" '.encode(), 1)
            new.writestr(info, raw)
        if settings_rels:
            new.writestr("word/_rels/settings.xml.rels",
                         b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                         + outside(settings_rels) + b"</Relationships>")
    return out.getvalue()


@pytest.fixture
def listener():
    seen = []

    class Note(BaseHTTPRequestHandler):
        def _answer(self):
            seen.append(f"{self.command} {self.path}")
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(PNG)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(PNG)

        do_GET = do_HEAD = do_OPTIONS = do_PROPFIND = _answer

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Note)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    server.seen, server.url = seen, f"http://127.0.0.1:{server.server_port}"
    yield server
    server.shutdown()


def with_part(data, name, raw, kind, media_type):
    """The file with one more part, tied to the text as ``rC``."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as z, zipfile.ZipFile(out, "w") as new:
        for info in z.infolist():
            old = z.read(info.filename)
            if info.filename == "word/_rels/document.xml.rels":
                link = f'<Relationship Id="rC" Type="{REL}/{kind}" Target="{name}"/>'
                old = old.replace(b"</Relationships>", link.encode() + b"</Relationships>")
            elif info.filename == "[Content_Types].xml":
                override = f'<Override PartName="/word/{name}" ContentType="{media_type}"/>'
                old = old.replace(b"</Types>", override.encode() + b"</Types>")
            new.writestr(info, old)
        new.writestr(f"word/{name}", raw)
    return out.getvalue()


def picture(url, kind="image", also=""):
    """A picture linked to ``url``; ``also``: more of the drawing's own attributes."""
    return word_file(DRAWING.format(n=1, rid="rX").replace('r:link="rX"', f'r:link="rX"{also}'), [("rX", kind, url)])


def whole_file_inside(inner):
    return with_part(word_file('<w:altChunk r:id="rC"/>'), "chunk.docx", inner, "aFChunk", wordfile.MEDIA_TYPE)


def kept_and_linked(url):
    """What Word's "Insert and Link" writes: the picture is in the file, and linked to as well."""
    return with_part(picture(url, also=' r:embed="rC"'), "media/kept.png", PNG, "image", "image/png")


FILES = {
    "picture": lambda u: picture(f"{u}/a.png"),
    "picture that says it is a hyperlink": lambda u: picture(f"{u}/a.png", kind="hyperlink"),
    "picture in a Word file inside the file": lambda u: whole_file_inside(picture(f"{u}/a.png")),
    "picture also kept in the file": lambda u: kept_and_linked(f"{u}/a.png"),
    "old kind of picture": lambda u: word_file(
        '<w:p><w:r><w:pict><v:shape xmlns:v="urn:schemas-microsoft-com:vml" id="s2" style="width:90pt;height:90pt">'
        '<v:imagedata r:href="rI"/></v:shape></w:pict></w:r></w:p>', [("rI", "image", f"{u}/a.png")]),
    "attached template": lambda u: word_file(settings_rels=[("rT", "attachedTemplate", f"{u}/a.dotx")]),
    "picture field": lambda u: word_file(field(f'INCLUDEPICTURE "{u}/a.png" \\d')),
    "text field": lambda u: word_file(field(f'INCLUDETEXT "{u}/a.docx"')),
    "linked spreadsheet": lambda u: word_file(
        ole("rO", '<v:imagedata r:id="rI"/>'), [("rO", "oleObject", f"{u}/a.xlsx"), ("rI", "image", f"{u}/a.png")]),
}
FETCHED = {"picture", "picture that says it is a hyperlink", "picture in a Word file inside the file"}


def shown(pdf):
    with pdfplumber.open(io.BytesIO(pdf)) as opened:
        return "\n".join(p.extract_text() or "" for p in opened.pages), [i for p in opened.pages for i in p.images]


@needs_libreoffice
@pytest.mark.parametrize("lock", ["both", "copy only", "setting only", "none"])
def test_nothing_in_the_file_is_fetched(listener, monkeypatch, lock):
    """Each lock is enough by itself. "none" shows that the listener would hear it."""
    if lock in ("setting only", "none"):
        monkeypatch.setattr(outside_links, "without", lambda data: data)
    if lock in ("copy only", "none"):
        monkeypatch.setattr(outside_links, "block_in", lambda profile: None)
    heard = {}
    for name, build in FILES.items():
        data = build(listener.url)
        wordfile.validate(data)
        listener.seen.clear()
        assert "The buyer ordered goods." in shown(wordfile.freeze_pdf(data))[0], name
        if listener.seen:
            heard[name] = list(listener.seen)
    if lock == "none":
        assert FETCHED <= set(heard)
    else:
        assert heard == {}


@needs_libreoffice
def test_reading_a_word_file_as_evidence_fetches_nothing_either(listener, tmp_path):
    for number, name in enumerate(sorted(FETCHED)):
        work = tmp_path / str(number)
        work.mkdir()
        original, copy = work / "original.docx", work / "copy.docx"
        original.write_bytes(FILES[name](listener.url))
        evidence_docx.neutralize_external_links(original, copy)
        assert evidence_docx.convert(copy, work).exists()
    assert listener.seen == []


@needs_libreoffice
def test_the_words_of_a_link_and_a_picture_kept_in_the_file_stay(listener):
    link = '<w:p><w:hyperlink r:id="rH"><w:r><w:t>The website</w:t></w:r></w:hyperlink></w:p>'
    text, _ = shown(wordfile.freeze_pdf(word_file(link, [("rH", "hyperlink", f"{listener.url}/page")])))
    assert "The website" in text
    assert len(shown(wordfile.freeze_pdf(FILES["picture also kept in the file"](listener.url)))[1]) == 1
    assert listener.seen == []


def test_only_what_loads_by_itself_is_taken_out():
    link = word_file('<w:p><w:hyperlink r:id="rH"><w:r><w:t>x</w:t></w:r></w:hyperlink></w:p>',
                     [("rH", "hyperlink", "https://example.test/page")])
    assert outside_links.without(link) is link
    for name, build in FILES.items():
        data = build("https://example.test")
        with zipfile.ZipFile(io.BytesIO(outside_links.without(data))) as z:
            links = b"".join(z.read(n) for n in z.namelist() if n.endswith(".rels"))
        assert b"example.test" not in links, name


def test_only_pictures_that_will_be_missing_are_counted():
    u = "https://example.test"
    counts = {name: wordfile.structure(build(u))["linked_pictures"] for name, build in FILES.items()}
    assert {name for name, n in counts.items() if n} == {
        "picture", "picture that says it is a hyperlink", "old kind of picture", "linked spreadsheet"}
    # On this computer or on another one, as well as on the internet.
    assert outside_links.linked_pictures(picture("file:///srv/photo.png")) == 1
    assert outside_links.linked_pictures(picture("file://office-pc/share/photo.png")) == 1


@needs_libreoffice
def test_freezing_says_so_and_leaves_the_word_file_alone(listener, db, monkeypatch, isolated_vault):
    user = setup_proceedings(monkeypatch)
    data = picture(f"{listener.url}/a.png")
    doc = services.create_document(
        proceeding=Proceeding.objects.get(code="C1"), user=user, title="Letter", content=wordfile.extract_text(data),
        origin=WorkingDocument.Origin.BLANK, document_format=WorkingDocument.Format.DOCX, data=data)
    client = client_for(user)
    url = f"/api/proceedings/C1/drafts/{doc.id}"
    assert client.get(url).json()["review"]["linked_pictures"] == 1
    answer = client.post(f"{url}/revisions/1/pdf")
    assert answer.status_code == 201 and answer.json()["linked_pictures"] == 1
    assert client.post(f"{url}/revisions/1/pdf").json()["linked_pictures"] == 1  # already frozen: still said
    assert b"".join(client.get(f"{url}/revisions/1/file").streaming_content) == data
    assert listener.seen == []
