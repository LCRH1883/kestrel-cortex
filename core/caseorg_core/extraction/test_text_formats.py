"""Line references and body text must agree with the original bytes, including Korean exports."""

import hashlib

import pytest

from caseorg_core.documents.errors import UnsupportedFile

from . import markdown, rtf
from .sections import StepFailed


@pytest.mark.parametrize(("raw", "ending", "count"), [
    (b"", "none", 0), (b"note", "none", 1), (b"a\rb\r", "cr", 2),
    (b"a\r\nb\r", "mixed", 2), (b"a\nb\rc", "mixed", 3), (b"a\r\nb\r\n", "crlf", 2),
])
def test_source_line_count_handles_old_mac_and_mixed_endings(raw, ending, count):
    text, facts = markdown.source_text(raw)
    assert (facts["line_endings"], facts["lines"]) == (ending, count)
    assert len(text.splitlines()) == count


def test_markdown_legacy_line_references_and_null_bytes(tmp_path):
    src = tmp_path / "notes.md"
    raw = "# 결제\r\r송금 확인\r\r다음 내용".encode("cp949")
    src.write_bytes(raw)
    read = markdown.extract(src, hashlib.sha256(raw).hexdigest(), tmp_path)
    assert read.details["lines"] == 5
    assert [(s.text, s.line_start) for s in read.sections] == [("결제", 1), ("송금 확인", 3), ("다음 내용", 5)]
    raw = b"A\x00B"
    src.write_bytes(raw)
    with pytest.raises(StepFailed) as error:
        markdown.extract(src, hashlib.sha256(raw).hexdigest(), tmp_path)
    assert error.value.needs_review
    assert src.read_bytes() == raw


@pytest.mark.parametrize(("encoding", "page"), [("cp949", 949), ("utf-8", 65001)])
def test_korean_rtf_bytes_and_escapes_share_one_decoding_stream(encoding, page):
    raw = "계약금".encode(encoding)
    title = rb"{\rtf1\ansi\ansicpg" + str(page).encode() + b" "
    # One escape in the middle of ordinary bytes, even in the middle of a character.
    mixed = raw[:1] + (r"\'%02x" % raw[1]).encode() + raw[2:]
    assert rtf.parse_paragraphs(title + raw + rb"\par " + mixed + b"}") == (["계약금", "계약금"], encoding)


def test_rtf_unicode_skips_exactly_the_fallback_word_and_keeps_the_next_word():
    raw = rb"{\rtf1\ansi\uc1 fee\u8212\emdash paid, \u-10179?\u-8704? confirmed.}"
    assert rtf.parse_paragraphs(raw)[0] == ["fee—paid, 😀 confirmed."]


def test_rtf_skipped_destination_does_not_change_the_body_codepage():
    raw = rb"{\rtf1\ansi\ansicpg949{\*\metadata\ansicpg1252 ignored}\'c7\'d1\'b1\'db}"
    assert rtf.parse_paragraphs(raw) == (["한글"], "cp949")


@pytest.mark.parametrize("raw", [
    rb"{\rtf1\ansi incomplete", rb"{\rtf1\ansi body}extra}", rb"{\rtf1\ansi A\bin-2 B}",
    rb"{\rtf1 A\'zzB}", rb"{\rtf1 A\u0?B}", rb"{\rtf1 A\'00B}", rb"{\rtf1 A\u-10179?B}",
    rb"{\rtf1 A\u-8704?B}", rb"{\rtf1 A\u" + b"1" * 6000 + b"?B}",
])
def test_rtf_does_not_report_a_partial_or_corrupt_record_as_ready(raw):
    with pytest.raises(UnsupportedFile):
        rtf.parse_paragraphs(raw)


def test_rtf_font_changes_do_not_decode_korean_with_the_western_document_default():
    raw = (rb"{\rtf1\ansi\ansicpg1252\deff0{\fonttbl{\f0\fnil\fcharset0 Arial;}"
           rb"{\f1\fnil\fcharset129 Korean;}{\f2\fnil\cpg949 Korean2;}}"
           rb"Caf\'e9 {\f1 \'c7\'d1\'b1\'db} r\'e9sum\'e9 \f2 \'c7\'d1\'b1\'db\plain \'e9}")
    assert rtf.parse_paragraphs(raw) == (["Café 한글 résumé 한글é"], "cp1252")


def test_rtf_default_font_is_used_when_the_body_has_no_font_switch():
    raw = (rb"{\rtf1\ansi\ansicpg1252\deff3{\fonttbl{\f3\fnil\fcharset129 Korean;}}"
           rb"\'c7\'d1\'b1\'db}")
    assert rtf.parse_paragraphs(raw)[0] == ["한글"]


def test_markdown_preserves_dotted_calendar_days_without_copying_list_numbers():
    for stamp in ("2024. 2. 29.", "2025. 12.3."):
        block, = markdown.blocks_of(f"{stamp} **회의**를 열었다.")
        assert block.text == f"{stamp} 회의를 열었다."
        assert block.key == "L1"
    for prefix in ("1. 2. 3.", "2023. 2. 29.", "2024."):
        block, = markdown.blocks_of(f"{prefix} Item")
        assert block.text == "Item"
    block, = markdown.blocks_of("```\n2024. 2. 29. Item\n```")
    assert block.text == "2024. 2. 29. Item"
