"""Check how a chat export would be read, using the chat parser itself, and store nothing.

The result is a shareable format report (extraction.format_report): counts, line numbers and reasons only. Only built-in
formats are tried, because a format the user made can carry a name of their choosing.
"""

import regex

from caseorg_core.extraction.format_report import MAX_CHECK_BYTES, Report, uploaded_copy

from ..parsers import engine, patterns, profiles
from .parse import NotRecognised, sniff
from .sources import ChatFileError, is_zip, open_chat_file

# A line that starts like a message (a date and a time, or KakaoTalk's "[name] [time]") but was read as part of the
# message above it, and KakaoTalk's notices that a person joined or left, which a computer export writes with no time.
_DATE = r"(?:\d{1,4}[./-]\s?\d{1,2}[./-]\s?\d{1,4}\.?|\d{4}년\s?\d{1,2}월\s?\d{1,2}일)"
LOOKS_LIKE_MESSAGE = regex.compile(
    rf"^\W{{0,3}}{_DATE}\D{{0,12}}\d{{1,2}}[:.]\d{{2}}|^\[[^\]]{{1,80}}\] \[[^\]]{{1,20}}\]"
    r"|^.{1,80}님(?:이|을) .{0,80}(?:나갔습니다|들어왔습니다|초대했습니다)\.?$")
LOOKS_LIKE_HEADER = regex.compile(rf"^\S.{{0,200}} {_DATE}\D{{0,12}}\d{{1,2}}[:.]\d{{2}}\D{{0,6}}$")


def check(upload) -> dict:
    report = Report(profiles.BUILT_IN, unit="lines")
    if upload.size > MAX_CHECK_BYTES:
        return report.build("too_large")
    with uploaded_copy(upload) as (path, _):
        try:
            chat = open_chat_file(path)
        except ChatFileError:
            return report.build("no_chat_in_zip" if is_zip(path) else "unreadable")
    if chat.other_text_members:
        report.note("other_chats_in_zip")
    try:
        key, _ = sniff(chat.data)
    except NotRecognised:
        return report.build("not_recognised")
    spec = profiles.get(key)
    result = engine.parse(chat.data, spec, engine.Options(media_names=chat.media_names))
    report.layout = key
    if spec["layout"] == "teams_html":
        report.unit = "messages"
        report.read = len(result.messages)
        for line in result.unrecognised_lines:
            report.skip("no_sender", {"row": line})
    else:
        _lines(chat.data, spec, result, report)
    _times(result, report)
    codes = {w["code"] for w in result.warnings}
    if "count_mismatch" in codes:
        report.note("count_differs")
    if "time_backwards" in codes:
        report.note("time_backwards")
    return report.build("" if result.messages else "no_rows")


def _lines(data, spec, result, report):
    """Account for every line with text: part of a message, a heading or date line, or not recognised."""
    lines, _ = engine.split_lines(data)
    unknown = set(result.unrecognised_lines)
    inside, starts = set(), set()
    for m in result.messages:
        inside.update(range(m.line_start, m.line_end + 1))
        starts.add(m.line_start)
    suspicious = LOOKS_LIKE_HEADER if spec["layout"] == "blocks" else LOOKS_LIKE_MESSAGE
    for line in lines:
        if not line.text.strip():
            continue
        if line.no in inside:
            report.read += 1
            if line.no not in starts and patterns.search(suspicious, line.text.lstrip("\u200e\u200f\ufeff")):
                report.unclear("message", "joined_to_message_above", {"row": line.no})
        else:
            report.skip("not_recognised" if line.no in unknown else "file_heading", {"row": line.no})


def _times(result, report):
    for m in result.messages:
        if m.tz_status == "unparsed" and (m.raw_time or m.kind != "system"):  # a notice can have no time to read
            report.unclear("date", "not_a_date", {"row": m.line_start})
    decision = result.date_decision
    if decision:
        report.date_order = decision.order
        if decision.ambiguous and result.messages:
            report.unclear("date", "day_month_unclear", None, len(result.messages))
