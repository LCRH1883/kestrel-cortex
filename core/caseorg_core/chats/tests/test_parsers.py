"""Chat-export parsing: pure functions, synthetic samples only (tests/samples.py)."""

import codecs
import hashlib
import io
import time
import zipfile
from datetime import UTC, datetime

import pytest

from caseorg_core.chats.parsers import dates, engine, patterns, profiles
from caseorg_core.chats.services import parse, sources

from . import samples as S

VAN = "America/Vancouver"


def run(text_or_bytes, key, **opts) -> engine.ParseResult:
    raw = text_or_bytes.encode() if isinstance(text_or_bytes, str) else text_or_bytes
    return engine.parse(raw, profiles.get(key), engine.Options(**opts))


# ------------------------------------------------------------------ WhatsApp Android (en-CA)


@pytest.fixture
def android():
    return run(S.WHATSAPP_ANDROID_CA, "whatsapp-android", timezone=VAN, self_name="Sam Lee")


def test_android_kinds_and_bodies(android):
    by_seq = {m.seq: m for m in android.messages}
    assert [m.kind for m in android.messages] == [
        "system", "text", "media", "media_missing", "text", "system", "deleted", "text",
    ]
    assert by_seq[1].sender == "" and by_seq[1].body.startswith("Messages and calls are end-to-end encrypted")
    media = by_seq[3]
    assert media.body == "IMG-20241013-WA0001.jpg (file attached)\nCaption for the photo\nsecond caption line"
    assert media.media_refs == [{"name": "IMG-20241013-WA0001.jpg", "present": None}]
    assert (media.line_start, media.line_end) == (3, 5)
    assert by_seq[4].body == "null"
    assert by_seq[6].body == "You blocked this contact. Tap to unblock."
    assert by_seq[8].body == "오늘 늦어요"
    assert android.unrecognised == 0
    assert android.warnings == []


def test_android_edited_marker_stripped(android):
    msg = android.messages[4]
    assert msg.edited is True
    assert msg.body == "Re: the plan: ok"
    assert not any(m.edited for m in android.messages if m.seq != 5)


def test_android_sender_split_on_first_separator_only(android):
    msg = android.messages[4]
    assert msg.sender == "Sam Lee"
    assert msg.body.startswith("Re: the plan")


def test_android_time_minute_precision_ymd_and_utc(android):
    assert android.date_decision.order == "ymd" and not android.date_decision.ambiguous
    first = android.messages[1]
    assert first.precision == "minute"
    assert first.sent_raw == "2024-10-13, 12:06 a.m."
    assert first.local == datetime(2024, 10, 13, 0, 6)
    # PDT is UTC-7 in October.
    assert first.sent_at == datetime(2024, 10, 13, 7, 6, tzinfo=UTC)
    pm = android.messages[4]
    assert pm.local == datetime(2024, 10, 13, 13, 15)
    assert pm.sent_at == datetime(2024, 10, 13, 20, 15, tzinfo=UTC)
    assert all(m.tz_status == "ok" for m in android.messages)


def test_android_direction_from_self_name(android):
    directions = {m.seq: m.direction for m in android.messages}
    assert directions == {1: "", 2: "received", 3: "sent", 4: "received", 5: "sent", 6: "", 7: "received", 8: "sent"}
    unnamed = run(S.WHATSAPP_ANDROID_CA, "whatsapp-android")
    assert {m.direction for m in unnamed.messages} == {""}


def test_system_line_with_separator_is_not_a_message():
    text = S.WHATSAPP_ANDROID_CA + (
        "2024-10-15, 9:05 a.m. - Alex Doe changed the subject from \"Old\" to \"Plan: B\"\n"
        "2024-10-15, 9:06 a.m. - Alex Doe: I left the keys: on the table\n"
    )
    result = run(text, "whatsapp-android")
    subject, message = result.messages[-2:]
    assert subject.kind == "system" and subject.sender == ""
    assert subject.body.startswith("Alex Doe changed the subject")
    assert message.kind == "text" and message.sender == "Alex Doe"
    assert message.body == "I left the keys: on the table"


# ------------------------------------------------------------------ byte / line spans


def _expected_span(raw: bytes, line_start: int, line_end: int) -> str:
    text = raw.decode("utf-8-sig")
    lines = text.split("\n")
    return "\n".join(lines[line_start - 1:line_end]).removesuffix("\r")


@pytest.mark.parametrize("key,text", [
    ("whatsapp-android", S.WHATSAPP_ANDROID_CA),
    ("whatsapp-ios", S.WHATSAPP_IOS_DMY),
    ("sms-exporter", S.SMS_EXPORTER),
])
@pytest.mark.parametrize("variant", ["lf", "crlf", "bom", "crlf+bom"])
def test_byte_and_line_spans_round_trip(key, text, variant):
    if "crlf" in variant:
        text = text.replace("\n", "\r\n")
    raw = text.encode()
    if "bom" in variant:
        raw = codecs.BOM_UTF8 + raw
    result = run(raw, key)
    assert result.messages
    for m in result.messages:
        span = raw[m.byte_start:m.byte_end]
        assert span.decode("utf-8") == _expected_span(raw, m.line_start, m.line_end), (variant, m.seq)
        assert m.raw_sha256 == hashlib.sha256(span).hexdigest()
        assert not span.startswith(codecs.BOM_UTF8)
        assert not span.endswith(b"\r") and not span.endswith(b"\n")
    # Same messages whatever the line endings.
    plain = run(text.replace("\r\n", "\n"), key)
    assert [(m.body, m.sender, m.sent_at) for m in result.messages] == \
        [(m.body, m.sender, m.sent_at) for m in plain.messages]


def test_parse_is_deterministic():
    for key, text in (("whatsapp-android", S.WHATSAPP_ANDROID_CA), ("sms-exporter", S.SMS_EXPORTER)):
        a = run(text, key, timezone=VAN, self_name="Sam Lee")
        b = run(text, key, timezone=VAN, self_name="Sam Lee")
        assert a.messages == b.messages
        assert (a.meta, a.warnings, a.encoding, a.line_count) == (b.meta, b.warnings, b.encoding, b.line_count)


# ------------------------------------------------------------------ iOS, date order, 12-hour


def test_ios_dmy_settled_by_day_above_twelve():
    result = run(S.WHATSAPP_IOS_DMY, "whatsapp-ios")
    assert result.date_decision.order == "dmy" and not result.date_decision.ambiguous
    first, second, third = result.messages
    assert first.kind == "media"
    assert first.media_refs == [{"name": "00000012-PHOTO-2024-01-05-21-14-03.jpg", "present": None}]
    assert first.precision == "second" and first.local == datetime(2024, 1, 5, 21, 14, 3)
    assert second.body == "First line\ncontinued line" and (second.line_start, second.line_end) == (2, 3)
    assert third.local == datetime(2024, 1, 13, 8, 1, 0)
    assert result.warnings == []


def test_ios_ambiguous_order_flagged_and_forced_order_honoured():
    result = run(S.WHATSAPP_IOS_AMBIGUOUS, "whatsapp-ios")
    assert result.date_decision.ambiguous
    assert "date_order_ambiguous" in [w["code"] for w in result.warnings]
    assert result.messages[0].local == datetime(2024, 2, 1, 10, 0)  # profile hint: dmy

    forced = run(S.WHATSAPP_IOS_AMBIGUOUS, "whatsapp-ios", date_order="mdy")
    assert forced.date_decision.order == "mdy" and not forced.date_decision.ambiguous
    assert forced.messages[0].local == datetime(2024, 1, 2, 10, 0)
    assert "date_order_ambiguous" not in [w["code"] for w in forced.warnings]


def test_korean_am_pm_and_time_backwards_warning():
    result = run(S.WHATSAPP_KOREAN_12H, "whatsapp-ios-nocomma", timezone="Asia/Seoul")
    assert result.date_decision.order == "ymd"
    evening, morning = result.messages
    assert evening.local == datetime(2024, 1, 5, 21, 14, 3)  # 오후 9 → 21
    assert morning.local == datetime(2024, 1, 5, 10, 1, 0)  # 오전 10 → 10
    assert evening.sent_at == datetime(2024, 1, 5, 12, 14, 3, tzinfo=UTC)
    assert evening.sender == "Alex Doe" and evening.body == "안녕하세요"
    backwards = [w for w in result.warnings if w["code"] == "time_backwards"]
    assert backwards and backwards[0]["count"] == 1


def test_twelve_hour_edges():
    assert dates.parse_time("12:06 a.m.") == (0, 6, None)
    assert dates.parse_time("12:30 PM") == (12, 30, None)
    assert dates.parse_time("오후 12:00:01") == (12, 0, 1)
    with pytest.raises(dates.BadTimestamp):
        dates.parse_time("13:00 p.m.")


def test_dst_fold_and_gap():
    tz = dates.zone(VAN)
    when, status = dates.to_utc(datetime(2024, 11, 3, 1, 30), tz)
    assert status == "ambiguous"
    assert when == datetime(2024, 11, 3, 8, 30, tzinfo=UTC)  # first occurrence (PDT)
    _, status = dates.to_utc(datetime(2024, 3, 10, 2, 30), tz)
    assert status == "nonexistent"
    _, status = dates.to_utc(datetime(2024, 7, 1, 12, 0), tz)
    assert status == "ok"


def test_dst_flagged_per_message():
    text = (
        "2024-11-03, 1:30 a.m. - Alex Doe: fold\n"
        "2024-11-03, 3:00 a.m. - Alex Doe: after\n"
    )
    result = run(text, "whatsapp-android", timezone=VAN)
    assert [m.tz_status for m in result.messages] == ["ambiguous", "ok"]
    assert [w for w in result.warnings if w["code"] == "dst"][0]["count"] == 1


# ------------------------------------------------------------------ SMS Exporter


@pytest.fixture
def sms():
    return run(S.SMS_EXPORTER, "sms-exporter", timezone=VAN, self_name="Owner Name")


def test_sms_messages_and_count_check(sms):
    assert len(sms.messages) == 3
    assert sms.meta["stated_count"] == 3
    assert not [w for w in sms.warnings if w["code"] == "count_mismatch"]
    assert sms.date_decision.order == "mdy"
    assert sms.messages[0].local == datetime(2024, 10, 25, 16, 41)
    assert sms.messages[0].sent_at == datetime(2024, 10, 25, 23, 41, tzinfo=UTC)
    assert sms.unrecognised == 0


def test_sms_count_mismatch_warning():
    result = run(S.sms_with_count(4), "sms-exporter")
    mismatch = [w for w in result.warnings if w["code"] == "count_mismatch"]
    assert mismatch and mismatch[0]["stated"] == 4 and mismatch[0]["found"] == 3


def test_sms_dashed_line_inside_body(sms):
    body = sms.messages[1].body
    assert body == "A body with a dashed line\n" + "-" * 50 + "\ninside it"


def test_sms_direction_sender_phone_and_first_line(sms):
    sent, received, last = sms.messages
    assert (sent.direction, sent.sender, sent.phone) == ("sent", "Owner Name", "")
    assert (received.direction, received.sender, received.phone) == ("received", "Alex Doe", "+15550100000")
    assert sent.body == "First line\nsecond line"  # one leading space stripped, later lines kept
    assert last.body == "Last"
    assert run(S.SMS_EXPORTER, "sms-exporter").messages[0].sender == "Me"


def test_sms_preamble_meta(sms):
    assert sms.meta["title"] == "Alex Doe"
    assert sms.meta["phone"] == "+15550100000"
    assert sms.meta["exported_on"] == "08/11/2025, 10:31"
    assert sms.meta["counterparts"] == {"Alex Doe": "+15550100000"}


# ------------------------------------------------------------------ sniffing


@pytest.mark.parametrize("text,key", [
    (S.WHATSAPP_ANDROID_CA, "whatsapp-android"),
    (S.WHATSAPP_IOS_DMY, "whatsapp-ios"),
    (S.WHATSAPP_IOS_AMBIGUOUS, "whatsapp-ios"),
    (S.WHATSAPP_KOREAN_12H, "whatsapp-ios-nocomma"),
    (S.SMS_EXPORTER, "sms-exporter"),
])
def test_sniff_picks_profile(text, key):
    best, scores = parse.sniff(text.encode())
    assert best == key, scores


def test_sniff_rejects_prose():
    prose = ("It was a quiet morning and nobody had written yet.\n"
             "The kettle boiled twice before anyone noticed.\n") * 20
    with pytest.raises(parse.NotRecognised):
        parse.sniff(prose.encode())


@pytest.mark.parametrize("key,first,last", [
    ("whatsapp-android", "1/27/25, 9:14 AM - Ana: Tasks", "1/27/25, 9:35 AM - Bo: Confirmed"),
    ("whatsapp-ios", "[27/01/25, 09:14:01] Ana: Tasks", "[27/01/25, 09:35:00] Bo: Confirmed"),
    ("kakao-ko", "지수 님과 카카오톡 대화\n저장한 날짜 : 2025-01-28 10:30:00\n"
                 "--------------- 2025년 1월 27일 월요일 ---------------\n[지수] [오전 9:14] 업무",
     "[수빈] [오전 9:35] 확인"),
])
def test_detect_chat_when_a_multiline_message_fills_the_first_400_lines(key, first, last):
    text = first + "\r\n" + "한 줄 더\r\n" * 840 + last
    for encoding in ("utf-8", "utf-16"):
        raw = text.encode(encoding)
        assert parse.sniff(raw)[0] == key
        result = engine.parse(raw, profiles.get(key))
        start, end = result.messages
        assert start.line_end - start.line_start == 840
        assert end.line_start == start.line_end + 1
        assert raw[end.byte_start:end.byte_end].decode(result.encoding) == last


@pytest.mark.parametrize("first,last", [
    ("27/01/25, 9:14 AM - Ana: Index", "A conclusion in prose."),
    ("Meeting minutes\n27/01/25, 9:14 AM - Ana: Index", "27/01/25, 9:35 AM - Bo: Confirmed"),
    ("31/02/2025, 9:14 AM - Ana: Index", "31/02/2025, 9:35 AM - Bo: Confirmed"),
    ("27/01/25, 9:14 AM - One entry", "27/01/25, 9:35 AM - Second entry"),
    ("[Ana] [오전 9:14] Index", "[Bo] [오전 9:35] Confirmed"),
])
def test_sparse_chat_detection_needs_corroborating_headers_and_readable_dates(first, last):
    with pytest.raises(parse.NotRecognised):
        parse.sniff((first + "\n" + "Minutes continued\n" * 460 + last).encode())


# ------------------------------------------------------------------ files and zips


def test_zip_picks_chat_and_lists_media(tmp_path):
    path = tmp_path / "export.zip"
    path.write_bytes(S.whatsapp_zip())
    chat = sources.open_chat_file(path)
    assert chat.member_name == "WhatsApp Chat with Sam Lee.txt"
    assert chat.data == S.WHATSAPP_ANDROID_CA.encode()
    assert chat.member_sha256 == hashlib.sha256(chat.data).hexdigest()
    assert "IMG-20241013-WA0001.jpg" in chat.media_names
    assert chat.warnings == [] and chat.other_text_members == []
    result = engine.parse(chat.data, profiles.get("whatsapp-android"),
                          engine.Options(media_names=chat.media_names))
    assert result.messages[2].media_refs == [{"name": "IMG-20241013-WA0001.jpg", "present": True}]


def test_zip_with_extra_text_files_warns(tmp_path):
    path = tmp_path / "export.zip"
    path.write_bytes(S.whatsapp_zip(extra_texts=("notes.txt", "readme.txt")))
    chat = sources.open_chat_file(path)
    assert chat.member_name == "WhatsApp Chat with Sam Lee.txt"
    assert [w["code"] for w in chat.warnings] == ["member_choice"]
    assert chat.other_text_members == ["notes.txt", "readme.txt"]
    chosen = sources.open_chat_file(path, member_name="notes.txt")
    assert chosen.data == b"not the chat\n"
    with pytest.raises(sources.ChatFileError):
        sources.open_chat_file(path, member_name="missing.txt")


def test_zip_refuses_highly_compressible_member(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("_chat.txt", b"a" * (20 * 1024 * 1024))
    path = tmp_path / "bomb.zip"
    path.write_bytes(buf.getvalue())
    with pytest.raises(sources.ChatFileError, match="unreasonable"):
        sources.open_chat_file(path)


def test_zip_without_text_member_is_refused(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("photo.jpg", b"\xff\xd8\xff")
    path = tmp_path / "media.zip"
    path.write_bytes(buf.getvalue())
    with pytest.raises(sources.ChatFileError):
        sources.open_chat_file(path)


def test_plain_text_file(tmp_path):
    path = tmp_path / "chat.txt"
    path.write_bytes(S.SMS_EXPORTER.encode())
    chat = sources.open_chat_file(path)
    assert chat.data == S.SMS_EXPORTER.encode()
    assert chat.member_name == "" and chat.media_names is None and chat.warnings == []
    with_companions = sources.open_chat_file(path, companions=["a.jpg"])
    assert with_companions.media_names == frozenset({"a.jpg"})


# ------------------------------------------------------------------ patterns


@pytest.mark.parametrize("raw", [r"^(a+)+$", r"^(a|aa)+$"])
def test_catastrophic_raw_pattern_returns_none(raw):
    # The regex engine short-cuts (a+)+ itself; (a|aa)+ really backtracks and hits the timeout.
    pattern = patterns.compile_raw(raw)
    started = time.monotonic()
    assert patterns.match(pattern, "a" * 40 + "b") is None
    assert patterns.search(pattern, "a" * 40 + "b") is None
    assert time.monotonic() - started < 5


def test_match_timeout_is_what_stops_backtracking():
    pattern = patterns.compile_raw(r"^(a|aa)+$")
    with pytest.raises(TimeoutError):
        pattern.match("a" * 40 + "b", timeout=patterns.MATCH_TIMEOUT)


def test_template_rejects_unknown_and_repeated_pieces():
    with pytest.raises(patterns.TemplateError):
        patterns.template_to_pattern("{date} {nonsense}")
    with pytest.raises(patterns.TemplateError):
        patterns.template_to_pattern("{date} {date}")
    with pytest.raises(patterns.TemplateError):
        patterns.template_to_pattern("{direction} {sender}")
    with pytest.raises(patterns.TemplateError):
        patterns.compile_raw("(unclosed")


def test_template_space_matches_narrow_no_break_space():
    pat = patterns.compile_template("{date}, {time} - {rest}")
    m = patterns.match(pat, "2024-10-13, 12:06 a.m. - Alex: hi")
    assert m and m.group("time") == "12:06 a.m." and m.group("rest") == "Alex: hi"


def test_profiles_are_copies_and_hash_stably():
    a = profiles.get("whatsapp-android")
    a["start"] = "changed"
    assert profiles.get("whatsapp-android")["start"] != "changed"
    assert profiles.spec_sha256(profiles.get("sms-exporter")) == profiles.spec_sha256(profiles.get("sms-exporter"))
    with pytest.raises(KeyError):
        profiles.get("nope")


# ------------------------------------------------------------------ review fixes


def _korean_android(min_bytes: int) -> bytes:
    out, i = bytearray(), 0
    while len(out) < min_bytes:
        out += f"2020-01-12, 오후 3:{i % 60:02d} - 홍길동: 안녕하세요 {i}\n".encode()
        i += 1
    return bytes(out)


@pytest.mark.parametrize("pad", [0, 1, 2, 3])
def test_sniff_large_korean_export_cut_mid_character(pad):
    raw = b"a\n" * pad + _korean_android(engine.SNIFF_BYTES + 5000)
    best, scores = parse.sniff(raw)
    assert best == "whatsapp-android", scores
    head = engine.sample_head(raw)
    assert head.endswith(b"\n") and len(head) <= engine.SNIFF_BYTES
    head.decode("utf-8")  # never split inside a character


def test_sample_head_keeps_small_files_and_utf16_alignment():
    assert engine.sample_head(b"short") == b"short"
    utf16 = codecs.BOM_UTF16_LE + ("가\n" * 200_000).encode("utf-16-le")
    assert len(engine.sample_head(utf16)) % 2 == 0


def test_decide_order_two_digit_year_first_is_ambiguous():
    decision = dates.decide_order([("20.01.05", "10:00"), ("20.01.06", "10:00")])
    assert decision.ambiguous
    assert decision.order == "dmy"  # profile hint; never a silent year-first pick


def test_decide_order_ignores_a_malformed_date():
    samples = [("13/01/2024", "10:00"), ("99/99/2024", "10:00"), ("14/01/2024", "10:00")]
    decision = dates.decide_order(samples, hint="mdy")
    assert decision.order == "dmy" and not decision.ambiguous
    text = ("[13/01/2024, 10:00:00] A: one\n[99/99/2024, 10:00:00] A: bad\n[14/01/2024, 10:00:00] A: two\n")
    result = run(text, "whatsapp-ios")
    assert result.date_decision.order == "dmy"
    assert [m.tz_status for m in result.messages] == ["ok", "unparsed", "ok"]
    assert [w["count"] for w in result.warnings if w["code"] == "unparsed_time"] == [1]


def test_impossible_calendar_date_cannot_choose_the_order_for_every_message():
    text = "[31/02/2024, 09:00:00] A: bad\n[02/09/2024, 10:00:00] A: ambiguous\n"
    result = run(text, "whatsapp-ios")
    assert result.date_decision.ambiguous
    assert result.messages[0].sent_at is None
    assert "unparsed_time" in {w["code"] for w in result.warnings}


def test_nonbreaking_ampm_and_conflicting_clock_markers():
    assert dates.parse_time("2:20 p.\u00a0m.") == (14, 20, None)
    assert dates.parse_time("12:20 a.\u202fm.") == (0, 20, None)
    with pytest.raises(dates.BadTimestamp):
        dates.parse_time("오전 4:03 PM")
    msg, = run("2024-02-15, 2:20 p.\u00a0m. - A: hi", "whatsapp-android").messages
    assert msg.local == datetime(2024, 2, 15, 14, 20)


@pytest.mark.parametrize("bom,codec", [(b"", "utf-8"), (codecs.BOM_UTF16_LE, "utf-16-le"),
                                       (codecs.BOM_UTF16_BE, "utf-16-be")])
def test_old_mac_breaks_and_mixed_breaks_preserve_byte_offsets(bom, codec):
    one = "2025-06-04, 08:00 - Mo: 한글 📖\rnext"
    two = "2025-06-04, 08:01 - Jay: notes"
    raw = bom + (one + "\r\n" + two + "\r").encode(codec)
    a, b = run(raw, "whatsapp-android").messages
    assert (a.line_start, a.line_end, b.line_start) == (1, 2, 3)
    assert raw[a.byte_start:a.byte_end] == one.encode(codec)
    assert raw[b.byte_start:b.byte_end] == two.encode(codec)


def test_decide_order_no_valid_date_at_all():
    decision = dates.decide_order([("99/99/99", "10:00")], hint="dmy")
    assert decision.order == "dmy" and decision.ambiguous


def _zip_bytes(name="_chat.txt", data=b"2024-01-01, 10:00 - A: hi\n", compression=zipfile.ZIP_STORED) -> bytearray:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression) as z:
        z.writestr(name, data)
    return bytearray(buf.getvalue())


def test_zip_encrypted_member_is_a_chat_file_error(tmp_path):
    raw = _zip_bytes()
    raw[raw.find(b"PK\x03\x04") + 6] |= 1
    raw[raw.find(b"PK\x01\x02") + 8] |= 1
    path = tmp_path / "enc.zip"
    path.write_bytes(bytes(raw))
    with pytest.raises(sources.ChatFileError, match="password"):
        sources.open_chat_file(path)


def test_zip_crc_mismatch_is_a_chat_file_error(tmp_path):
    raw = _zip_bytes()
    k = raw.find(b"A: hi")
    raw[k] = ord("B")
    path = tmp_path / "crc.zip"
    path.write_bytes(bytes(raw))
    with pytest.raises(sources.ChatFileError, match="damaged"):
        sources.open_chat_file(path)


def test_zip_corrupt_deflate_stream_is_a_chat_file_error(tmp_path):
    raw = _zip_bytes(data=b"2024-01-01, 10:00 - A: hello there\n" * 50, compression=zipfile.ZIP_DEFLATED)
    start = raw.find(b"_chat.txt") + len("_chat.txt")
    for i in range(start, start + 20):
        raw[i] ^= 0xFF
    path = tmp_path / "bad.zip"
    path.write_bytes(bytes(raw))
    with pytest.raises(sources.ChatFileError):
        sources.open_chat_file(path)


# ------------------------------------------------------------------ KakaoTalk


def test_kakao_day_lines_give_the_date():
    result = run(S.KAKAO_EN, "kakao-en")
    got = [(m.sender, m.local.isoformat(), m.body, m.kind) for m in result.messages]
    assert got == [
        ("Alex Doe", "2024-10-09T09:41:00", "Are you there?", "text"),
        ("Sam/Lee 🙂", "2024-10-09T09:42:00", "Yes\nsecond line", "text"),
        ("Alex Doe", "2024-10-10T00:05:00", "Photo", "media_missing"),
        ("Sam/Lee 🙂", "2024-10-10T13:15:00", "[not] a [sender] line", "text"),
    ]
    assert result.meta == {"title": "Chat with Alex Doe", "exported_on": "2025-03-02 03:45:54"}
    assert result.unrecognised == 0 and not result.warnings
    # The blank line before a day line is not part of the message above it.
    assert result.messages[1].line_end == 7 and result.messages[1].sent_raw == "9:42 AM"
    assert result.date_decision.order == "ymd"


def test_kakao_korean():
    result = run(S.KAKAO_KO, "kakao-ko")
    assert [(m.sender, m.local.isoformat()) for m in result.messages] == [
        ("알렉스", "2024-10-09T09:41:00"), ("샘", "2024-10-09T13:15:00")]
    assert result.meta["title"] == "알렉스 님과 카카오톡 대화"


def test_kakao_message_before_any_day_line_has_no_time():
    result = run("[Alex] [9:41 AM] hi\n", "kakao-en")
    assert result.messages[0].tz_status == "unparsed"
    assert any(w["code"] == "unparsed_time" for w in result.warnings)


def test_kakao_dotted_weekdays_separate_messages_but_keep_quoted_days():
    text = (
        "2025. 5. 8. 목요일\n"
        "2025. 5. 8. 오후 2:20, 가 : 메모\n"
        "2025. 5. 1. 목요일\n"
        "방문 완료\n\n"
        "2025. 5. 9. 금요일\n"
        "2025. 5. 9. 오전 9:10, 나 : 확인\n"
    )
    result = run(text, "kakao-mobile-ko")
    one, two = result.messages
    assert one.body == "메모\n2025. 5. 1. 목요일\n방문 완료"
    assert (one.line_start, one.line_end, two.line_start) == (2, 4, 7)
    assert two.local == datetime(2025, 5, 9, 9, 10)
    assert not result.unrecognised


def test_notices_respect_the_preview_size():
    text = "--------------- 2024년 10월 9일 수요일 ---------------\n[가] [오후 3:15] 안녕\n나님이 나갔습니다.\n"
    assert len(run(text, "kakao-ko").messages) == 2
    assert len(run(text, "kakao-ko", limit=1).messages) == 1


@pytest.mark.parametrize("text,key", [(S.KAKAO_EN, "kakao-en"), (S.KAKAO_KO, "kakao-ko")])
def test_kakao_sniffed_and_spans_round_trip(text, key):
    assert parse.sniff(text.encode())[0] == key
    raw = text.encode()
    for m in run(raw, key).messages:
        span = raw[m.byte_start:m.byte_end]
        assert span.decode() == _expected_span(raw, m.line_start, m.line_end)


# ------------------------------------------------------------------ Teams (Purview HTML transcripts)


def test_teams_transcript_times_ids_and_bodies():
    raw = S.TEAMS_TRANSCRIPT.encode()
    result = run(raw, "teams-purview", timezone="America/Vancouver")
    got = [(m.sender, m.direction, m.sent_at.isoformat(), m.precision, m.sent_raw, m.body) for m in result.messages]
    assert got == [
        ("Alex Doe", "received", "2024-10-13T10:05:12.345000+00:00", "second", "10/13/2024 10:05 AM",
         "Budget is approved\nsee attached [image: chart.png]"),
        ("Sam Lee", "sent", "2024-10-13T10:06:40+00:00", "second", "10/13/2024 10:06 AM", "Thanks & noted"),
        ("Alex Doe", "received", "2024-10-13T11:46:00+00:00", "second", "10/13/2024 11:50 AM", "edited later"),
    ]
    # Times are UTC whatever the chat's timezone setting; the visible time is checked against Teams' record.
    assert result.messages[0].local.isoformat() == "2024-10-13T10:05:12"
    assert [w["code"] for w in result.warnings] == ["teams_time_mismatch"] and result.warnings[0]["count"] == 1
    assert (result.messages[1].external_id, result.messages[1].reply_to) == ("1728814000000", "1728813912345")
    assert result.messages[0].reply_to == ""  # its parent is itself: a root post
    assert result.meta == {"title": "Chat with Alex Doe"}


def test_teams_byte_ranges_cover_each_message_div():
    raw = S.TEAMS_TRANSCRIPT.encode()
    msgs = run(raw, "teams-purview").messages
    for m in msgs:
        span = raw[m.byte_start:m.byte_end]
        assert span.startswith(b'<div class="message message--chat') and span.endswith(b"</div>")
        assert hashlib.sha256(span).hexdigest() == m.raw_sha256
        assert span.count(b"message__author") == 1
    assert msgs[1].line_start == msgs[0].line_end + 1


def test_teams_without_json_uses_the_visible_utc_time_and_never_fetches():
    html = S.TEAMS_TRANSCRIPT.replace("CreatedDateTime", "NotTheTime")
    html = html.replace("<!DOCTYPE html>", '<!DOCTYPE html SYSTEM "http://example.invalid/x.dtd">')
    (m, *_rest) = run(html, "teams-purview").messages
    assert m.sent_at.isoformat() == "2024-10-13T10:05:00+00:00" and m.precision == "minute"


def test_teams_sniffed_and_other_html_is_not():
    assert parse.sniff(S.TEAMS_TRANSCRIPT.encode())[0] == "teams-purview"
    with pytest.raises(parse.NotRecognised):
        parse.sniff(b"<html><body><p>Meeting notes</p></body></html>")


@pytest.mark.parametrize("notice", [
    "Fran changed the group icon", "You changed the group icon.", "Jin changed this group’s icon",
])
def test_marked_iphone_icon_notice_is_separate_from_someone_quoting_it(notice):
    text = f"[18/06/24, 14:01:00] Club: \u200e{notice}\n[18/06/24, 14:02:00] Lee: {notice}"
    system, quoted = run(text, "whatsapp-ios").messages
    assert system.kind == "system" and system.sender == ""
    assert system.body.lstrip("\u200e") == notice
    assert text.encode()[system.byte_start:system.byte_end].decode().strip() == text.splitlines()[0]
    assert (quoted.kind, quoted.sender, quoted.body) == ("text", "Lee", notice)
