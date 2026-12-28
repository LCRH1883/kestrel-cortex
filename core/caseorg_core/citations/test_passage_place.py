"""Where a quoted passage is, in words, for a source that has no PDF pages."""

from caseorg_core.documents.models import DocumentVersion

from .models import Anchor
from .services import passage_place

Kind = DocumentVersion.Kind


def place(kind, anchor_kind=Anchor.Kind.TEXT):
    version = DocumentVersion(kind=kind)
    return passage_place(version, Anchor(version=version, kind=anchor_kind, page_start=1, page_end=1, segments=[]), 1, 1)


def test_words_read_from_a_picture_are_not_on_a_pdf_page():
    assert place(Kind.IMAGE) == "image"
    assert place(Kind.IMAGE, Anchor.Kind.REGION) == "image region"


def test_a_pdf_passage_keeps_its_page():
    assert place(Kind.PDF) == ""
