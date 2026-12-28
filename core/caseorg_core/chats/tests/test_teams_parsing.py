"""Synthetic Teams transcripts with varied HTML serialization and metadata."""

import hashlib
from datetime import UTC, datetime

import pytest

from caseorg_core.chats.parsers import engine, profiles
from caseorg_core.chats.services import parse


def _message(body, *, attributes="", script="", shown="10:05:17 AM", author="Example"):
    return (
        f"<DIV {attributes} CLASS='other message message--chat'>"
        f"<span class='message__author'>{author}</span>"
        f"<span class='message__date'>10/13/2024</span><span class='message__time'>{shown}</span>"
        f"<div class='message__content'>{body}</div>"
        f"<script type='application/json'>{script}</script></DIV>"
    )


def _read(raw):
    return engine.parse(raw, profiles.get("teams-purview"), engine.Options())


@pytest.mark.parametrize("attributes", ["", "ID='same'", 'data-id="a" id="same"'])
def test_single_line_transcript_keeps_exact_sources_without_unique_ids(attributes):
    a = _message("First", attributes=attributes, script='{"Note":"</div>"}')
    b = _message("Second", attributes=attributes)
    raw = ("<html><body><!-- <DIV CLASS='message'> --><section>한글" + a + b + "</section></body></html>").encode()
    first, second = _read(raw).messages
    for part, msg in ((a, first), (b, second)):
        assert raw[msg.byte_start:msg.byte_end] == part.encode()
        assert msg.raw_sha256 == hashlib.sha256(part.encode()).hexdigest()
    assert parse.sniff(raw)[0] == "teams-purview"


def test_visible_seconds_and_case_insensitive_recorded_times():
    msg = _message("one", script='{"createdDateTime":"2024-10-13T10:05:17.120Z","skypeitemid":512}')
    result = _read((msg + _message("two", shown="10:05:18 AM")).encode())
    first, second = result.messages
    assert first.sent_at == datetime(2024, 10, 13, 10, 5, 17, 120000, tzinfo=UTC)
    assert first.external_id == "512"
    assert second.precision == "second"
    assert not result.warnings


def test_invalid_metadata_does_not_invent_midnight_or_convert_objects_to_identifiers():
    msg = _message("text", script='{"CreatedDateTime":"2024-10-13","SkypeItemId":{},"ParentMessageId":[2],'
                   '"SenderDisplayName":1}', author="")
    first, = _read(msg.encode()).messages
    assert first.sent_at == datetime(2024, 10, 13, 10, 5, 17, tzinfo=UTC)
    assert not first.external_id and not first.reply_to and not first.sender


def test_embedded_quotation_is_part_of_the_outer_message():
    quote = _message("Quoted", author="Quoted sender")
    msg = _message("Response" + quote, script='{"SkypeItemId":"original"}')
    result = _read(msg.encode())
    assert len(result.messages) == 1
    first = result.messages[0]
    assert first.sender == "Example" and first.external_id == "original"
    assert "Quoted" in first.body and "Response" in first.body
