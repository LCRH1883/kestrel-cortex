"""Word fidelity: every path that writes a Word file keeps what the file held. Synthetic data only.

Two generated files (testing_word, testing_word_unusual) go through the app's own code: import, save, AI edits, copy,
clean copy and freeze. ``word_contents.missing`` lists anything lost; LibreOffice reopens each result.
The browser editor's half is tests/acceptance/word-fidelity.mjs with test_word_fidelity_editor.py.
"""

import io
import re
import subprocess
import zipfile

import docx
import pdfplumber
import pytest
from django.utils import timezone
from lxml import etree

from caseorg_core.drafts import (
    testing_word as usual, testing_word_unusual as unusual, tracked_edits, word_contents, word_text, wordfile,
)
from caseorg_core.drafts.models import WorkingRevision
from caseorg_core.drafts.test_word import client, fetch, put_docx, user  # noqa: F401 - fixtures
from caseorg_core.platform import tools

FILES = {"usual": usual.build, "unusual": unusual.build}
CHANGES = {"insertions", "deletions", "moves", "format_changes"}


@pytest.fixture(params=FILES)
def original(request) -> bytes:
    return FILES[request.param]()


def pages(data: bytes) -> list[str]:
    with pdfplumber.open(io.BytesIO(wordfile.freeze_pdf(data))) as pdf:
        return [" ".join((page.extract_text() or "").split()) for page in pdf.pages]


def resave(data: bytes, folder) -> bytes:
    """Open in LibreOffice and save as Word again."""
    source = folder / "source.docx"
    source.write_bytes(data)
    out = folder / "out"
    result = subprocess.run(
        [tools.require("soffice"), f"-env:UserInstallation={(folder / 'profile').as_uri()}", "--headless",
         "--convert-to", "docx:Office Open XML Text", "--outdir", str(out), str(source)],
        capture_output=True, text=True, timeout=120, check=False,
    )
    assert result.returncode == 0 and (out / source.name).is_file(), result.stderr
    return (out / source.name).read_bytes()


def edited(data: bytes, text: str) -> bytes:
    document = docx.Document(io.BytesIO(data))
    document.paragraphs[0].add_run(text)
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def imported(client, data: bytes) -> dict:  # noqa: F811
    upload = io.BytesIO(data)
    upload.name = "synthetic.docx"
    resp = client.post("/api/proceedings/C1/drafts", {"format": "docx", "file": upload}, format="multipart")
    assert resp.status_code == 201, resp.content
    return resp.json()


# ------------------------------------------------------------------ the check itself


def test_the_files_hold_every_kind_of_content():
    """The comparison is only worth something when each kind is really there to lose."""
    held = [word_contents.contents(build()) for build in FILES.values()]
    assert [kind for kind in word_contents.WORDS if not any(c[kind] for c in held)] == ["resolved"]


@pytest.mark.parametrize("tag, kind", [
    ("w:footnoteReference", "footnotes"), ("w:endnoteReference", "endnotes"), ("w:commentReference", "comments"),
    ("w:ins", "insertions"), ("w:instrText", "fields"), ("w:bookmarkStart", "bookmarks"), ("w:numPr", "numbering"),
    ("w:pgNumType", "sections"), ("w:headerReference", "headers"), ("w:tbl", "tables"), ("w:vMerge", "table_layout"),
    ("w:drawing", "pictures"), ("w:sdtPr", "controls"), ("w:rFonts", "fonts"), ("w:rStyle", "text_styles"),
])
def test_the_check_notices_a_loss(tag, kind):
    before = usual.build()
    with zipfile.ZipFile(io.BytesIO(before)) as z:
        parts = {i.filename: z.read(i) for i in z.infolist()}
    root = etree.fromstring(parts["word/document.xml"])
    first = next(root.iter(docx.oxml.ns.qn(tag)))
    first.getparent().remove(first)
    parts["word/document.xml"] = etree.tostring(root)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, raw in parts.items():
            z.writestr(name, raw)
    lost = word_contents.missing(before, out.getvalue())
    assert kind in lost and word_contents.describe(lost)
    assert word_contents.missing(before, before) == {}


# ------------------------------------------------------------------ through the app


def test_import_save_reopen_and_copy_keep_everything(client, original):  # noqa: F811
    draft = imported(client, original)
    assert fetch(client, draft["file_url"]) == original
    current = original
    for n in (1, 2):
        current = edited(current, f" Edit {n}.")
        saved = put_docx(client, draft["id"], current, n, f"fidelity-save-{n}")
        assert saved.status_code == 200, saved.content
        reopened = fetch(client, saved.json()["file_url"])
        assert reopened == current and word_contents.missing(original, reopened) == {}
        assert f"Edit {n}." in saved.json()["content"]
    copy = client.post(f"/api/proceedings/C1/drafts/{draft['id']}/revisions/3/copy", {}, format="json").json()
    assert fetch(client, copy["file_url"]) == current

    # The file as it first came in stays, byte for byte, whatever is saved later.
    first = f"/api/proceedings/C1/drafts/{draft['id']}/revisions/1/download"
    assert fetch(client, first) == original
    assert client.post(f"/api/proceedings/C1/drafts/{draft['id']}/revisions/3/clean-copy",
                       {"comments": "remove", "accept_all_changes": True}, format="json").status_code == 201
    assert fetch(client, first) == original
    assert WorkingRevision.objects.filter(document_id=draft["id"]).count() == 3


def test_ai_edits_add_changes_and_lose_nothing(original):
    find = "The buyer (the Buyer) ordered goods." if "The buyer" in wordfile.extract_text(original) else "Kept row"
    result = tracked_edits.apply(original, [tracked_edits.Edit(find, find + " Added words.", "Clearer")], timezone.now())
    assert result.applied == [0], result.skipped
    assert word_contents.missing(original, result.data) == {}
    added = word_contents.missing(result.data, original)
    assert added["insertions"].total() == 1 and added["comments"].total() == 1
    assert "Added words." in wordfile.extract_text(result.data)


def test_ai_edits_stay_out_of_a_table_of_contents_and_say_when_words_are_in_a_note():
    edits = [tracked_edits.Edit("Contents second entry", "Contents last entry"),
             tracked_edits.Edit("Restarted note.", "Second note.")]
    result = tracked_edits.apply(unusual.build(), edits, timezone.now())
    assert result.applied == []
    assert [s["why"] for s in result.skipped] == [tracked_edits.NOT_PLAIN, tracked_edits.IN_NOTE]


# ------------------------------------------------------------------ clean copy


def test_clean_copy_loses_only_the_change_marks():
    before = usual.build()
    clean = wordfile.accept_all_changes(before)
    wordfile.validate(clean)
    assert set(word_contents.missing(before, clean)) <= CHANGES
    left = word_contents.contents(clean)
    assert not any(left[kind] for kind in CHANGES)
    text = wordfile.extract_text(clean)
    assert text == wordfile.extract_text(before), "the clean copy reads as the draft did with its changes applied"
    assert text.count("moved sentence") == 1 and "New place: moved sentence" in text


def test_clean_copy_drops_deleted_paragraphs_rows_and_joins_paragraphs():
    clean = docx.Document(io.BytesIO(wordfile.accept_all_changes(unusual.build())))
    texts = [p.text for p in clean.paragraphs]
    assert "Deleted paragraph markChanged paragraph format" in texts, "a deleted paragraph mark joins the two, as in Word"
    at = texts.index("Deleted paragraph markChanged paragraph format")
    assert texts[at + 1] == "Contents first entry", "no empty paragraph is left where one was deleted whole"
    assert [c.text for row in clean.tables[0].rows for c in row.cells] == ["Kept row", "Cell changed row"]


def _change(data: bytes, change) -> bytes:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        parts = {i.filename: z.read(i) for i in z.infolist()}
    root = etree.fromstring(parts["word/document.xml"])
    change(root)
    parts["word/document.xml"] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, raw in parts.items():
            z.writestr(name, raw)
    return out.getvalue()


def test_a_numbered_paragraph_deleted_under_tracking_does_not_leave_a_number_behind():
    who = 'w:id="{}" w:author="R" w:date="2026-12-01T10:00:00Z"'

    def delete(root):
        for p in root.iter(word_text.W + "p"):
            if word_text.paragraph_text(p) == "The price included tax.":
                p.find(word_text.W + "pPr").append(usual._w(f"<w:rPr><w:del {who.format(950)}/></w:rPr>"))
                run = p.find(word_text.W + "r")
                run.find(word_text.W + "t").tag = word_text.W + "delText"
                mark = usual._w(f"<w:del {who.format(951)}></w:del>")
                run.addprevious(mark)
                mark.append(run)

    shown = " ".join(pages(wordfile.accept_all_changes(_change(usual.build(), delete))))
    assert "The price included tax" not in shown
    assert "(i) The price excluded delivery." in shown and "2. The delivery was late." in shown


# ------------------------------------------------------------------ the draft's text


def test_text_reads_each_word_once_with_boxes_notes_and_nested_tables():
    text = wordfile.extract_text(unusual.build())
    for once in ("Inside the box 상자", "Old style box", "Nested cell", "Note with its own mark.", "Restarted note."):
        assert text.count(once) == 1, once
    lines = text.splitlines()
    assert "Hyphen line non-breakingsoft" in lines
    assert "Outer cell | Nested cell" in lines
    assert "struck" not in text and "Deleted row" not in text and "Whole paragraph deleted" not in text
    assert not any(line.startswith("\t") for line in lines), "tab stops are settings, not text"
    notes = wordfile.extract_text(usual.build()).splitlines()[-5:]
    assert notes == [*usual.FOOTNOTES, *usual.ENDNOTES]


def test_summary_counts_every_change_and_names_what_the_browser_cannot_show():
    found = wordfile.structure(usual.build())
    assert found["tracked_moves"] == 1 and found["tracked_formatting"] == 1 and found["comments"] == 2
    assert found["not_shown"] == ["Korean list numbers (가, 나, 다)"]
    assert "2 form fields" in wordfile.structure(unusual.build())["not_shown"]
    assert wordfile.structure(unusual.build())["may_change"] == ["1 footnote with its own mark"]
    plain = wordfile.structure(wordfile.blank("x").data)
    assert plain["not_shown"] == plain["may_change"] == found["may_change"] == []


# ------------------------------------------------------------------ notes turned into Word


NOTE = """# Plan

1. First
2. Second
   - inner
3. Third

Text between 문단.

1. Again one
2. Again two

| Date | Event |
|---|---|
| 2024-05-03 | 승인 **보류** |
"""


def test_a_note_keeps_its_lists_and_tables_in_word():
    data = wordfile.from_markdown("Plan", NOTE).data
    shown = " ".join(pages(data))
    for words in ("1. First", "3. Third", "1. Again one", "2. Again two", "Text between 문단."):
        assert words in shown, words
    table = docx.Document(io.BytesIO(data)).tables[0]
    assert [[c.text for c in row.cells] for row in table.rows] == [["Date", "Event"], ["2024-05-03", "승인 보류"]]


# ------------------------------------------------------------------ LibreOffice


def test_libreoffice_shows_the_same_pages_after_a_save(client, original):  # noqa: F811
    draft = imported(client, original)
    put_docx(client, draft["id"], edited(original, " Edit."), 1, "fidelity-pages-1")
    saved = fetch(client, f"/api/proceedings/C1/drafts/{draft['id']}/revisions/2/download")
    before, after = pages(original), pages(saved)
    assert len(before) == len(after) >= 3
    assert [page.replace(" Edit.", "") for page in after] == before


def test_libreoffice_shows_numbers_notes_headers_and_page_setup():
    data = usual.build()
    with pdfplumber.open(io.BytesIO(wordfile.freeze_pdf(data))) as pdf:
        sizes = [(round(p.width), round(p.height)) for p in pdf.pages]
        fonts = {c["fontname"] for p in pdf.pages for c in p.chars if "가" <= c["text"] <= "힣"}
    shown = pages(data)
    everything = " ".join(shown)
    for text, _level, number in (*usual.PARAGRAPHS, *usual.RESTARTED, *usual.KOREAN_LIST):
        assert f"{number} {text}" in everything, (number, text)
    for text in (*usual.FOOTNOTES, *usual.ENDNOTES, usual.KOREAN):
        assert text in everything, text
    assert "FIRST HEADER 첫 쪽" in shown[0]
    landscape = next(i for i, page in enumerate(shown) if "Landscape schedule." in page)
    assert sizes[landscape] == (792, 612) and sizes[0] == (612, 792) and "HEADER Schedule A" in shown[landscape]
    closing = next(i for i, page in enumerate(shown) if "Closing section" in page)
    assert re.search(r"Page i of \w", shown[closing]), "page numbers restart, in roman numerals"
    assert fonts and not any("notdef" in name.lower() for name in fonts)


def test_a_file_written_by_libreoffice_is_kept_too(client, original, tmp_path):  # noqa: F811
    """Another program's way of writing Word files goes through the same steps."""
    other = resave(original, tmp_path)
    draft = imported(client, other)
    changed = edited(other, " Edit.")
    assert put_docx(client, draft["id"], changed, 1, "fidelity-other-1").status_code == 200
    saved = fetch(client, f"/api/proceedings/C1/drafts/{draft['id']}/revisions/2/download")
    assert word_contents.missing(other, saved) == {}
    was, now = word_contents.contents(original), word_contents.contents(other)
    for kind in ("footnotes", "endnotes", "numbering", "tables"):
        assert now[kind].total() == was[kind].total(), kind
    wordfile.validate(wordfile.accept_all_changes(saved))
