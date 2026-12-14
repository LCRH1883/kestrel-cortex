"""Synthetic embedded-font checks. No substitutions for missing text or changes to source bytes."""

import hashlib
import io
import zlib

import pikepdf
import pytest
from pdfminer.pdftypes import PDFStream
from pdfminer.psparser import LIT

from . import fixtures, pdf, pdf_fonts, tables
from .test_tables import reading


def test_embedded_korean_character_codes_and_glyph_widths(tmp_path):
    data = fixtures.bilingual_ledger_pdf()
    run, _ = reading(tmp_path, data)
    path = run.version.blob.path
    extracted = pdf.extract(path, hashlib.sha256(data).hexdigest(), tmp_path)
    assert not extracted.ocr_pages and not extracted.details.get("warning")
    assert "거래일자 적요 입금 출금 통화" in extracted.pages[1].text
    rows = list(tables.pdf_rows(run, extracted.pages))
    assert [c["value"] for c in rows[2][3]] == ["2026-02-11", "NQ adjustment", "", "74.50", "CAD"]
    assert [c["value"] for c in rows[-1][3]] == ["2026-02-13", "설치", "", "1,230.07", "CAD"]
    assert not any(cell.get("crosses_boundary") for *_, cells in rows for cell in cells)
    assert path.read_bytes() == data


def test_invalid_embedded_map_is_reported_even_with_readable_footer(tmp_path):
    original = io.BytesIO(fixtures.bilingual_ledger_pdf())
    path = tmp_path / "bad-font.pdf"
    with pikepdf.Pdf.open(original) as document:
        font = document.pages[1].Resources.Font.F1
        encoding = font.Encoding.read_bytes().replace(b"begincidchar", b"unexpected", 1)
        font.Encoding.write(encoding)
        document.save(path)
    data = path.read_bytes()
    extracted = pdf.extract(path, hashlib.sha256(data).hexdigest(), tmp_path)
    assert "embedded font" in extracted.details["warning"]
    assert "Closing total" in extracted.pages[1].text
    assert "설치" not in extracted.pages[1].text
    assert path.read_bytes() == data


def test_only_plain_or_bounded_deflate_maps_are_accepted(monkeypatch):
    monkeypatch.setattr(pdf_fonts, "MAX_MAP_BYTES", 1024)
    payload = b"abc" * 300
    assert pdf_fonts._encoding_bytes(PDFStream({}, payload)) == payload
    assert pdf_fonts._encoding_bytes(PDFStream({"Filter": LIT("FlateDecode")}, zlib.compress(payload))) == payload
    for options, raw in [
        ({}, payload * 2), ({"UseCMap": True}, payload), ({"WMode": 1}, payload),
        ({"Filter": LIT("FlateDecode")}, zlib.compress(payload * 10)),
        ({"Filter": LIT("FlateDecode")}, zlib.compress(payload)[:-2]),
        ({"Filter": LIT("FlateDecode")}, b"invalid"),
        ({"Filter": LIT("FlateDecode")}, zlib.compress(payload) + b"unexpected"),
        ({"Filter": LIT("Other")}, payload),
    ]:
        assert not pdf_fonts._encoding_bytes(PDFStream(options, raw))


@pytest.mark.parametrize("pairs", [
    b"2 begincidchar <0001> 1 endcidchar",
    b"1 begincidchar <0001> 65536 endcidchar",
    b"1 begincidchar <001> 1 endcidchar",
    b"1 begincidchar <0001> -1 endcidchar",
    b"2 begincidchar <0001> 1 <0001> 2 endcidchar",
    b"1 begincidchar <0001> 1 endcidchar usecmap",
    b"1 begincidrange <0001> <0004> 1 endcidrange",
])
def test_malformed_codes_are_not_partially_used(pairs):
    prefix = b"1 begincodespacerange <0000> <FFFF> endcodespacerange "
    assert not pdf_fonts._cid_chars(prefix + pairs + b" endcmap")


def test_an_unknown_code_cannot_shift_later_characters():
    resource = pdf_fonts.PageResources()
    mapping = pdf_fonts._TwoByteMap(resource, {1, 2})
    assert not resource.incomplete
    assert list(mapping.decode(b"\x00\x01\x00\xff\x00\x02\x00")) == [1, 2]
    assert resource.incomplete and not pdf_fonts.PageResources().incomplete
