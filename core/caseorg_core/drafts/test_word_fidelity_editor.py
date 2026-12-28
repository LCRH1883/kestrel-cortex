"""What the browser's Word editor saved, checked like every other save. Synthetic data only.

tests/acceptance/word-fidelity.mjs drives the real editor and writes the file; this compares it with the file it was
given: CASEORG_WORD_FIXTURE (before) and CASEORG_WORD_EDITOR_EXPORT (after). Skipped when they are not set.
"""

import io
import os
import zipfile
from pathlib import Path

import pdfplumber
import pytest
from lxml import etree

from caseorg_core.drafts import word_contents, wordfile
from caseorg_core.drafts.word_contents import W

BEFORE, AFTER = os.environ.get("CASEORG_WORD_FIXTURE"), os.environ.get("CASEORG_WORD_EDITOR_EXPORT")
EDIT = " (Browser edit)"
pytestmark = pytest.mark.skipif(not (BEFORE and AFTER), reason="no file from the browser editor was given")


def _words(data: bytes) -> tuple[int, str]:
    with pdfplumber.open(io.BytesIO(wordfile.freeze_pdf(data))) as pdf:
        return len(pdf.pages), "".join("".join((p.extract_text() or "").split()) for p in pdf.pages)


def _marks_joined(data: bytes) -> bytes:
    """A note's own mark put back beside its reference: the one thing the editor is known to split."""
    def join(raw: bytes) -> bytes:
        root = etree.fromstring(raw)
        for ref in root.iter(W + "footnoteReference", W + "endnoteReference"):
            following = ref.getparent().getnext()
            if ref.get(W + "customMarkFollows") and ref.getnext() is None and following is not None:
                for text in following.findall(W + "t"):
                    ref.getparent().append(text)
        return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)

    return _document(data, join)


def _document(data: bytes, change) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            raw = src.read(info)
            dst.writestr(info, change(raw) if info.filename == "word/document.xml" else raw)
    return out.getvalue()


def _without_edit(data: bytes) -> bytes:
    """The typed words taken out again: they can join text the comparison reads whole (a moved sentence, say)."""
    return _document(data, lambda raw: raw.replace(EDIT.encode(), b""))


def test_the_editor_loses_nothing():
    before, after = Path(BEFORE).read_bytes(), Path(AFTER).read_bytes()
    wordfile.validate(after)
    assert EDIT.strip() in wordfile.extract_text(after)
    kept = _without_edit(after)
    lost = word_contents.missing(before, kept)
    if lost:  # only what the app warns about before the edit, and nothing beside it
        assert set(lost) <= {"footnotes", "endnotes"} and wordfile.structure(before)["may_change"]
        assert word_contents.missing(before, _marks_joined(kept)) == {}
    assert word_contents.paragraphs(kept) == word_contents.paragraphs(before)


def test_libreoffice_agrees():
    after = Path(AFTER).read_bytes()
    assert EDIT.replace(" ", "") in _words(after)[1]
    # Pages and words are compared with the typed words out: they wrap lines and push text to other pages.
    # A split own mark (see above) is joined first; the app warns about it.
    assert _words(_marks_joined(_without_edit(after))) == _words(Path(BEFORE).read_bytes())
