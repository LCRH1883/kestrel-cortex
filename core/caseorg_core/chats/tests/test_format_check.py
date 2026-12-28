"""Vendor-style chat exports through the real parser, and the shareable format check over the same files."""

import json
import re

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from caseorg_core.audit.models import AuditEvent
from caseorg_core.chats.models import ChatSource
from caseorg_core.chats.parsers import engine, profiles
from caseorg_core.chats.services import parse
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction import format_report

from . import samples as S
from .test_api import client, user  # noqa: F401  (fixtures)
from .vendor_samples import SAMPLES

pytestmark = pytest.mark.django_db
URL = "/api/chats/check-format"


def ask(client, data, name="chat.txt"):
    data = data.encode() if isinstance(data, str) else data
    response = client.post(URL, {"file": SimpleUploadedFile(name, data)}, format="multipart")
    assert response.status_code == 200, response.content
    assert response["Cache-Control"] == "private, no-store"
    return response.json()


@pytest.mark.parametrize("sample", SAMPLES, ids=lambda s: s.name)
def test_vendor_layout_is_detected_and_read_exactly(sample):
    raw = sample.text.encode()
    key, _ = parse.sniff(raw)
    assert key == sample.profile
    result = engine.parse(raw, profiles.get(key))
    assert [(m.local.isoformat(), m.sender, m.body.split("\n")[0]) for m in result.messages] == sample.expected
    assert result.unrecognised == 0
    assert bool(result.date_decision and result.date_decision.ambiguous) == sample.confirm_order


@pytest.mark.parametrize("sample", SAMPLES, ids=lambda s: s.name)
def test_check_accounts_for_every_line(client, sample):
    report = ask(client, sample.text)
    assert (report["layout"], report["problem"], report["skipped"]) == (sample.profile, "", sample.headings)
    if sample.profile == "teams-purview":
        assert (report["unit"], report["total"]) == ("messages", 3)
    else:
        assert report["total"] == sum(1 for line in sample.text.splitlines() if line.strip())
    reasons = [n["reason"] for n in report["not_understood"]]
    assert reasons == (["day_month_unclear"] if sample.confirm_order else [])


def test_multiline_bodies_end_at_the_date_line():
    sample = next(s for s in SAMPLES if s.name == "kakao-android-korean")
    result = engine.parse(sample.text.encode(), profiles.get(sample.profile))
    assert result.messages[1].body == "약속: 두 시\n둘째 줄"
    assert result.messages[2].kind == "system"


def test_check_reports_lost_lines_and_times(client):
    text = ("stray first line\n"
            "2026-03-14, 21:15 - Ada Quillfern: fine\n"
            "2026-03-14 21:16 Bo Zebrawood: written another way\n"
            "2026-13-45, 21:17 - Ada Quillfern: impossible date\n")
    report = ask(client, text)
    assert report["skipped_rows"] == [{"reason": "not_recognised", "count": 1, "places": [{"row": 1}]}]
    assert {(n["field"], n["reason"], n["places"][0]["row"]) for n in report["not_understood"]} == {
        ("message", "joined_to_message_above", 3), ("date", "not_a_date", 4)}
    notice = ("--------------- 2026년 3월 2일 월요일 ---------------\n[퀼펀] [오전 9:41] 안녕\n제브라우드님이 나갔습니다.\n")
    assert ask(client, notice)["not_understood"] == []  # a line of its own, not part of the message above
    unclear = ask(client, S.WHATSAPP_IOS_AMBIGUOUS)
    assert unclear["not_understood"] == [
        {"field": "date", "reason": "day_month_unclear", "count": 2, "places": []}]
    assert "count_differs" in ask(client, S.sms_with_count(9))["notes"]


def test_teams_message_without_a_sender_is_counted(client):
    text = S.TEAMS_TRANSCRIPT.replace("</div>\n</body>", '<div class="message message--chat"><p>lost</p></div></div>\n</body>')
    report = ask(client, text, "chat.html")
    assert (report["read"], report["skipped"]) == (3, 1)
    assert report["skipped_rows"][0]["reason"] == "no_sender"


def _leaves(value):
    if isinstance(value, (dict, list)):
        for item in value.values() if isinstance(value, dict) else value:
            yield from _leaves(item)
    else:
        yield value


def test_check_never_repeats_the_file(client):
    words = (format_report.UNITS | format_report.PROBLEMS | format_report.SKIPPED | format_report.FIELDS
             | format_report.REASONS | format_report.NOTES | format_report.DATE_ORDERS | set(profiles.BUILT_IN))
    files = [(s.text.encode(), "Quillfern.txt") for s in SAMPLES]
    files += [(S.whatsapp_zip(extra_texts=("Quillfern.txt",)), "Quillfern.zip"), (b"Quillfern", "Quillfern.txt"),
              (b"PK\x03\x04Quillfern", "Quillfern.zip"), (S.sms_with_count(77).encode(), "x.txt")]
    for data, name in files:
        report = ask(client, data, name)
        for leaf in _leaves(report):
            assert type(leaf) is int or leaf in words
        assert not re.search(r"quillfern|zebrawood|alex|sam lee|퀼펀|제브라우드|202\d|77|555|@",
                             json.dumps(report, ensure_ascii=False), re.I)


def test_check_imports_and_stores_nothing(client):
    events = AuditEvent.objects.count()  # signing in is logged; the check is not
    with CaptureQueriesContext(connection) as queries:
        ask(client, SAMPLES[0].text)
    assert not [q["sql"] for q in queries if re.match(r"\s*(INSERT|UPDATE|DELETE)", q["sql"], re.I)]
    assert not DocumentVersion.objects.exists() and not ChatSource.objects.exists() and AuditEvent.objects.count() == events
    assert client.post(URL, {}, format="multipart").status_code == 400
    assert APIClient().post(URL, {}, format="multipart").status_code == 403
