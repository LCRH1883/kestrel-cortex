"""Synthetic delivery archives, international headers and encoded messages from import through retrieval."""

import base64
import quopri

import pytest

from caseorg_core.correspondence import fixtures
from caseorg_core.correspondence.parsers import eml, mbox
from caseorg_core.correspondence.services.ingest import direction_for
from caseorg_core.documents.models import FamilyLink
from caseorg_core.extraction.models import SourceBlock

from .test_mail import child_bytes, ingest, message


@pytest.mark.parametrize("ending", [b"\n", b"\r\n"])
def test_sentences_starting_with_from_are_not_mbox_envelopes(tmp_path, ending):
    raw = fixtures.mbox_archive().replace(
        b">From the balcony", b"From the balcony\n\nFrom this point on\nFrom the balcony",
    ).replace(b"\n", ending)
    path = tmp_path / "source.mbox"
    path.write_bytes(raw)
    first, second = mbox.iterate(path)
    assert first.offset == 0 and second.offset == raw.index(b"From approvals@")
    assert first.data == raw[raw.index(b"From: Jordan"):second.offset - len(ending)]
    assert second.data == raw[raw.index(b"From: Northgate"):]
    assert path.read_bytes() == raw


def test_unrecognised_archive_does_not_report_success(tmp_path):
    path = tmp_path / "missing.mbox"
    path.write_bytes(b"Notes\nFrom the balcony I saw a gate.\n")
    result = list(mbox.iterate(path))
    assert len(result) == 1 and result[0].error and not result[0].data


def test_ordinary_from_line_survives_import_and_replay(user):
    raw = fixtures.mbox_archive().replace(b">From ", b"From ")
    for _ in range(2):
        out = ingest(user, raw, name="day.mbox", rid="visit-mbox")
        assert not out.errors and len(out.messages) == 2
        first = message(out.messages[0])
        assert b"\nFrom the balcony" in first.native_version.blob.path.read_bytes()
    assert FamilyLink.objects.filter(role="archive_member").count() == 2


INNER = ("From: 솔빛 <one@example.test>\r\nSubject: 송금 자료\r\n"
         "Content-Type: text/plain; charset=utf-8\r\n\r\n입금을 확인했습니다.\r\n").encode()


def _attached(transfer, payload):
    return (b"From: test@example.test\r\nSubject: re\r\nContent-Type: multipart/mixed; boundary=b\r\n\r\n"
            b"--b\r\nContent-Type: text/plain\r\n\r\nMessage attached\r\n--b\r\n"
            b"Content-Type: message/rfc822\r\nContent-Disposition: attachment; filename=also.eml\r\n"
            b"Content-Transfer-Encoding: " + transfer + b"\r\n\r\n" + payload + b"\r\n--b--\r\n")


@pytest.mark.parametrize(("transfer", "encode"), [
    (b"base64", base64.encodebytes), (b"quoted-printable", quopri.encodestring), (b"8bit", bytes),
])
def test_encoded_message_decodes_to_the_exact_attachment_including_korean_headers(user, transfer, encode):
    raw = _attached(transfer, encode(INNER))
    out = ingest(user, raw)
    assert out.parse_status == "parsed" and not out.errors
    parent = message(out.label)
    assert parent.native_version.blob.path.read_bytes() == raw
    assert child_bytes(parent, "2") == INNER
    attached = message(out.children[0])
    assert attached.correspondence.subject == "송금 자료"
    assert ["Subject", "송금 자료"] in attached.headers
    assert "솔빛" in attached.raw_header_block
    assert any("입금을 확인했습니다." in text for text in
               SourceBlock.objects.filter(run__version=attached.native_version).values_list("text", flat=True))


def test_invalid_encoding_or_content_is_visible_and_does_not_create_an_invented_attachment():
    parsed = eml.parse(_attached(b"base64", b"%%% invalid !!!"))
    assert parsed.status == "partial" and parsed.parts[-1].payload is None
    assert "Message attached" in parsed.sections[-1].text
    ordinary = eml.parse(b"Content-Transfer-Encoding: base64\r\n\r\nYQ=#")
    assert ordinary.status == "partial" and ordinary.defects


def test_attached_message_respects_the_decoded_size_budget(monkeypatch):
    monkeypatch.setattr(eml, "MAX_DECODED_BYTES", 10)
    parsed = eml.parse(_attached(b"8bit", INNER))
    assert parsed.status == "partial" and parsed.parts[-1].payload is None


def test_unknown_charset_and_nul_are_visible_but_do_not_prevent_reading_the_rest():
    raw = (b"From: a@example.test\r\nSubject: A\x00B\r\nContent-Type: text/plain; charset=undefined\r\n\r\n"
           + "영수증\x00 첨부".encode())
    parsed = eml.parse(raw)
    assert parsed.status == "partial" and parsed.defects
    assert "영수증" in parsed.sections[-1].text
    assert "\x00" not in str(parsed.headers) + parsed.subject + parsed.header_block + parsed.sections[-1].text
    assert parsed.parts[0].payload == raw.split(b"\r\n\r\n")[1]


def test_custodian_mailbox_is_compared_as_an_address_not_as_part_of_another_name():
    addresses = [("from", "a@example.test"), ("to", "maya@example.test")]
    assert direction_for(addresses, "Maya <maya@example.test>") == "incoming"
    assert direction_for(addresses, "maya@example.test.au") == ""


def test_cr_only_headers_and_folded_nested_mail_do_not_include_body_bytes_in_the_header():
    raw = _attached(b"8bit", INNER).replace(b"\r\n", b"\r")
    parsed = eml.parse(raw)
    assert "Message attached" not in parsed.header_block
    assert parsed.parts[-1].exact and parsed.parts[-1].payload == INNER.replace(b"\r\n", b"\r")


def test_use_readable_html_alternative_when_plain_text_is_empty():
    raw = (b"Content-Type: multipart/alternative; boundary=alt\n\n"
           b"--alt\nContent-Type: text/plain\n\n \n--alt\nContent-Type: text/html\n\n"
           b"<p>Only copy of the terms</p>\n--alt--\n")
    assert "Only copy of the terms" in eml.parse(raw).sections[-1].text


def test_invalid_utc_conversion_is_reported_instead_of_breaking_storage():
    raw = (b"Date: Fri, 31 Dec 9999 23:55:00 -1100\n"
           b"Received: from one; Fri, 31 Dec 9999 23:55:00 -1100\n\nContent\n")
    parsed = eml.parse(raw)
    assert parsed.date is None and parsed.received_at is None and parsed.status == "partial"


def test_outlook_keeps_the_korean_transport_subject_sender_and_html_when_mapi_fields_are_empty():
    from types import SimpleNamespace

    from caseorg_core.correspondence.parsers import msg

    encoded = "=?UTF-8?B?" + base64.b64encode("솔빛".encode()).decode() + "?="
    headers = f"From: {encoded} <one@example.test>\r\nTo: two@example.test\r\nSubject: {encoded}"
    body = '<html><head><meta CHARSET = "cp949"></head><body>새 계약서</body></html>'.encode("cp949")
    parsed = msg._parse(SimpleNamespace(headerText=headers, htmlBody=body, detectedBodies=4))
    assert parsed.subject == "솔빛"
    assert ("from", 0, "솔빛", "one@example.test") in parsed.participants
    assert ("to", 0, "", "two@example.test") in parsed.participants
    assert "새 계약서" in parsed.sections[-1].text


def test_replaying_a_changed_mailbox_reader_never_reassigns_an_old_child(user, monkeypatch):
    archive = fixtures.mbox_archive()
    result = ingest(user, archive, name="existing.mbox", rid="existing-mailbox")
    first, second = (message(label) for label in result.messages)
    original = first.native_version.blob.path.read_bytes()
    monkeypatch.setattr(mbox, "iterate", lambda _: iter([mbox.Member(0, 0, second.native_version.blob.path.read_bytes())]))
    again = ingest(user, archive, name="existing.mbox", rid="existing-mailbox")
    assert again.errors and not again.messages
    assert first.native_version.blob.path.read_bytes() == original
    assert FamilyLink.objects.filter(role="archive_member").count() == 2


@pytest.mark.parametrize("invalid", ["base64", "undefined", "not-a-codec", "idna"])
def test_invalid_html_encoding_is_not_allowed_to_hide_a_readable_body(invalid):
    from caseorg_core.extraction import html

    data = f'<html><meta charset="{invalid}"><p>자료 있음</p></html>'.encode()
    assert "자료 있음" in html.decode(data)[0]
    assert "자료 있음" in eml.parse(b"Content-Type: text/html\n\n" + data).sections[-1].text


def test_an_ambiguous_sender_name_is_not_attached_to_either_party(user):
    from caseorg_core.cases.models import Party, Proceeding, ProceedingParty

    case = Proceeding.objects.get(code="C1")
    for name in ("Sam Cove", "SAM COVE"):
        party = Party.objects.create(name=name)
        ProceedingParty.objects.create(party=party, proceeding=case, role="defendant", side="neutral")
    raw = b"From: Sam Cove <sender@example.test>\nSubject: A note\n\nTerms attached.\n"
    msg = message(ingest(user, raw).label)
    participant = msg.correspondence.participants.get(role="from")
    assert participant.display_name == "Sam Cove" and participant.party_id is None


def test_html_mail_keeps_original_but_no_hidden_words_in_reading_or_search(user):
    raw = (b"From: Test <test@example.invalid>\r\nTo: Other <other@example.invalid>\r\n"
           b"Subject: Work log\r\nContent-type: text/html; charset=utf-8\r\n\r\n"
           b'<div hidden>Hiddenheading</div><p>Checked <span style="display:\n none !important">Hiddenitem</span>'
           b'the motor.</p><table><tr style="visibility: hidden"><td>Hiddenrow</td></tr></table>'
           b'<blockquote>Earlier message <b hidden>Hiddenquote</b></blockquote>')
    version = message(ingest(user, raw, name="visible.eml").label).native_version
    assert version.blob.path.read_bytes() == raw
    blocks = list(SourceBlock.objects.filter(run__version=version))
    assert "Checked the motor." in "\n".join(block.text for block in blocks)
    assert any(block.block_type == "quote" and "Earlier message" in block.text for block in blocks)
    assert all("hidden" not in (block.text + block.search_text).lower() for block in blocks)


def test_hidden_html_keeps_visible_tail_and_does_not_create_empty_quotes():
    from caseorg_core.correspondence.parsers.html_text import html_to_text

    text = html_to_text('<p>One<span style="visibility:\thidden;">bad</span> two. </p>'
                        '<blockquote hidden>Old</blockquote><p>Three.</p>')
    assert text.split() == ["One", "two.", "Three."]
