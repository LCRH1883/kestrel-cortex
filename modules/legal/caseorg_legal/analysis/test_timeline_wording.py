"""Ordinary wording in the chronology: what is not an event, relative dates, days that fit one event, and titles."""

from types import SimpleNamespace

import pytest

from caseorg_core.chronology.models import Event
from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401

from .models import GraphSuggestion
from .services import timeline_discovery as discovery
from .services.timeline_dates import dates_in
from .services.timeline_occurrence import EVENT, judge
from .services.timeline_passages import Earlier, dated_line, relative_line
from .services.timeline_titles import event_description, suggestion_title, title
from .test_evidence_matching import receipt_case  # noqa: F401

WRITTEN = "2026-06-17"  # a Wednesday
NOT_OFFERED = ("Source records a denial or condition:", "Source reports a future date:")


def offered(line, written_on=WRITTEN):
    """(start, end or None, qualifier or None) for each date the app would offer as an event."""
    rows = list(dated_line(line, written_on))
    if not dates_in(line):
        rows = [row[:2] for row in relative_line(
            line, previous=None, earlier=Earlier(), block=1, written_on=written_on)]
    return [(value.get("date_start"), value.get("date_end"), value.get("date_qualifier"))
            for value, label in rows if not label.startswith(NOT_OFFERED)]


@pytest.mark.parametrize("line", [
    # plans and due dates
    "The roof will be repaired on Friday.", "They're fixing the roof on Friday.", "see you Saturday", "Let's meet on Thursday",
    "The balance must be paid by June 30, 2026.", "He agreed to pay me back by May 20, 2026.", "The hearing is on June 30.",
    "He was supposed to sign the form on May 20, 2026.", "Classes resume on September 5, 2026.",
    "금요일에 뵙겠습니다", "금요일에 온다고 했어요", "잔금은 2026년 6월 30일까지 지급하여야 합니다.",
    # ordinary denials, and a reply that has not come
    "I did not call him on May 3, 2026.", "He did not come to my house on May 3, 2026.", "No meeting was held on May 3, 2026.",
    "We have not had an answer to the offer we made on May 13.", "I did not send money to anyone on May 3, 2026.", "I didnt sign anything on monday",
    "그는 2026년 5월 3일 저희 집에 오지 않았습니다.", "2026년 5월 3일 회의가 열리지 않았습니다.", "어제 비가 안 왔어", "어제 전화 못 받았어",
    "당사는 2026년 5월 3일 귀하로부터 어떠한 통지도 받은 바 없습니다.", "2026년 5월 3일 저에게 전화한 사람은 없었습니다.",
    "6월 3일에 보낸 메일에 아직 답장이 없습니다.", "2026년 5월 20일 회의는 취소되었고 열리지 않았습니다.",
    # conditions and questions
    "If you had told me on May 20, 2026 I would have come.", "2026년 5월 20일에 말씀해 주셨다면 갔을 거예요",
    "Can you send me the lease you signed on May 3, 2026?", "why did you leave on monday", "금요일에 시간 괜찮으세요?",
    # facts about a person or a thing
    "I was born in Busan on June 3, 1979.", "The policy covers the period from May 20, 2026 to May 19, 2027.",
    "The building was constructed in 1974.", "See invoice no. 2026-05-20 for details.", "today is my birthday",
    # the day that was set or promised is not the day it was set or promised
    "다음 변론기일은 2026년 7월 10일로 지정되었습니다.", "피고는 2026년 1월 5일에 돈을 갚겠다고 약속하였습니다.",
    "이 아파트는 1998년 12월에 사용승인을 받은 건물입니다.", "오늘 우리 아들 다섯 살 됐어",
    "저는 1990년 3월에 태어났습니다.", "건물은 1974년에 준공되었습니다.", "월세는 매달 5일에 냈습니다.",
])
def test_a_plan_denial_question_or_fact_about_a_thing_is_not_an_event(line):
    assert offered(line) == []


@pytest.mark.parametrize(("line", "start", "end"), [
    ("The dentist called me yesterday to reschedule.", "2026-06-16", None),
    ("the movers broke my lamp last night and never apologised", "2026-06-16", None),
    ("The roof was repaired on Friday.", "2026-06-12", None),
    ("the plumber came by last week and replaced the valve", "2026-06-08", "2026-06-14"),
    ("The heating broke down at the end of last month.", "2026-05-01", None),
    ("I signed the renewal last month.", "2026-05-01", None),
    ("We moved the furniture over the weekend.", "2026-06-13", "2026-06-14"),
    ("He came back a few days ago.", "2026-06-10", "2026-06-16"),
    ("The alarm went off two hours ago", "2026-06-16", "2026-06-17"),
    ("He handed me the keys on May 30.", "2026-05-30", None),
    ("I ran into him the other day.", None, None),
    ("금요일에 병원 다녀왔어", "2026-06-12", None),
    ("지난달 말에 보일러가 고장 났어요", "2026-05-01", None),
    ("이달 초에 월세를 보냈습니다.", "2026-06-01", None),
    ("며칠 전에 그 사람이 다시 찾아왔어요", "2026-06-10", "2026-06-16"),
    ("방금 송금했어요", "2026-06-17", None),
    ("금욜에 도배 끝났어요 사진 보내드릴게요", "2026-06-12", None),
    ("어제 집주인이랑 한바탕 했어 진짜 말이 안 통해", "2026-06-16", None),
    ("지난 11일에 접수한 민원의 처리 결과를 알려드립니다.", "2026-06-11", None),
    ("2월 말에 퇴사한 직원의 자리가 비어 있습니다.", "2026-02-01", None),
    ("올해 3월에 가게 문 닫았어요", "2026-03-01", None),
    ("작년 3월 5일에 계약했습니다.", "2025-03-05", None),
    ("지난달 5일에 만났습니다.", "2026-05-05", None),
    ("지지난주에 신고했어요", "2026-06-01", "2026-06-07"),
    ("재작년에 이혼했어", "2024-01-01", None),
    ("5월 1일부터 3일까지 입원했습니다.", "2026-05-01", "2026-05-03"),
    ("5월 31일 상담 때 환불이 된다고 하셨습니다.", "2026-05-31", None),
    ("당사는 2026. 5. 1. 귀하의 요청을 접수하였습니다.", "2026-05-01", None),
    ("2월 25일자로 해지 통지서를 발송하였으니 확인 부탁드립니다.", "2026-02-25", None),
    ("2026년 2월 3일에서 5일 사이에 누군가 자물쇠를 부쉈습니다.", "2026-02-03", "2026-02-05"),
    ("2026년 5월 20일 전날 그가 찾아왔습니다.", "2026-05-19", None),
])
def test_relative_wording_gives_a_day_only_when_the_words_do(line, start, end):
    assert offered(line) == [(start, end, None)]


@pytest.mark.parametrize(("line", "qualifier"), [
    ("2026년 5월 20일 전에 피고는 차를 팔았습니다.", "before"), ("2026년 5월 20일 이전에도 그는 돈을 빌렸습니다.", "before"),
    ("2026년 5월 20일 이후로 그는 병원에 다녔습니다.", "after"), ("2026년 5월 20일경부터 폭언이 심해졌습니다.", "about"),
])
def test_korean_words_after_a_day_keep_their_meaning(line, qualifier):
    assert offered(line) == [("2026-05-20", None, qualifier)]


def _described(line, written_on=WRITTEN):
    rows = list(dated_line(line, written_on)) or [row[:2] for row in relative_line(
        line, previous=None, earlier=Earlier(), block=1, written_on=written_on)]
    return [(value.get("date_start"), label) for value, label in rows if not label.startswith(NOT_OFFERED)]


@pytest.mark.parametrize(("line", "day", "words"), [
    ("The respondent did not attend the hearing on May 3, 2026.", "2026-05-03", "Did not happen: attendance."),
    ("The contractor failed to show up on May 20, 2026.", "2026-05-20", "Did not happen: attendance."),
    ("they never came on the 1st", "2026-06-01", "Did not happen: attendance."),
    ("he was supposed to come yesterday but never showed", "2026-06-16", "Did not happen: attendance."),
    ("On May 3, 2026, Dana did not pay the rent.", "2026-05-03", "Did not happen: payment."),
    ("The rent due on June 1, 2026 was not paid.", "2026-06-01", "Did not happen: payment."),
    ("he didnt pay on the 1st like he said", "2026-06-01", "Did not happen: payment."),
    ("We had a delivery booked for June 12 but nothing arrived.", "2026-06-12", "Did not happen: delivery."),
    ("2026년 5월 3일 변론기일에 피고가 출석하지 않아 재판이 연기되었습니다.", "2026-05-03", "이루어지지 않음: 출석·방문."),
    ("2026년 5월 20일에 만나기로 했는데 나타나지 않았습니다.", "2026-05-20", "이루어지지 않음: 출석·방문."),
    ("1일에는 결국 안 왔어", "2026-06-01", "이루어지지 않음: 출석·방문."),
    ("2026년 5월 3일 임차인은 월세를 내지 않았습니다.", "2026-05-03", "이루어지지 않음: 지급."),
    ("금요일에 소파가 도착하지 않았습니다.", "2026-06-12", "이루어지지 않음: 배송."),
    ("1일에 준다더니 안 줬어", "2026-06-01", "이루어지지 않음: 예정된 일."),
])
def test_a_no_show_or_missed_payment_says_that_it_did_not_happen(line, day, words):
    assert _described(line) == [(day, f"{words} “{line}”")]
    suggestion = SimpleNamespace(payload={"description": f"{words} “{line}”", "date": {}})
    assert suggestion_title(suggestion).startswith(f"{words} “") and len(suggestion_title(suggestion)) <= 80
    assert event_description(suggestion.payload) == f"{words} “{line}”"


@pytest.mark.parametrize("line", [
    "I will not be able to attend the hearing on June 20, 2026.", "did he not show up on monday?",
    "If the rent is not paid on July 1, 2026 we will end the lease.", "The balance is due on June 30, 2026.",
    "He denies that he failed to attend the hearing on May 3, 2026.", "6월 20일 재판에 출석하지 못할 것 같습니다.",
    "월요일에 그 사람 안 왔어?", "2026년 7월 1일에 월세를 내지 않으면 계약을 해지하겠습니다.",
    "피고는 2026년 5월 3일 재판에 불출석한 사실이 없다고 주장합니다.",
])
def test_a_plan_question_condition_or_due_date_is_not_a_missed_event(line):
    assert _described(line) == []


def test_another_event_in_the_sentence_is_not_marked_as_missed():
    for line, day in (("2026년 5월 3일 심문기일에 출석했으나 아무 말도 하지 않았습니다.", "2026-05-03"),
                      ("On May 3, 2026 she attended the hearing but did not speak.", "2026-05-03")):
        (found, label), = _described(line)
        assert found == day and label.startswith("Source mentions a date:")


def test_an_accepted_no_show_still_says_that_it_did_not_happen(user, receipt_case, client):  # noqa: F811
    lines = ["The respondent did not attend the hearing on May 3, 2026.", "2026년 5월 1일 임차인은 월세를 내지 않았습니다."]
    found = _found(user, receipt_case, "\n\n".join(lines) + "\n", "absent.md")
    assert [s.kind for s in found] == [GraphSuggestion.Kind.EVENT] * 2
    for suggestion in found:
        response = client.post(f"/api/proceedings/{receipt_case.code}/analysis/suggestions/{suggestion.local_id}/review",
                               {"revision": suggestion.revision, "action": "accept"}, format="json")
        assert response.status_code == 200, response.content
    texts = list(Event.objects.filter(links__proceeding=receipt_case).order_by("pk").values_list("description", flat=True))
    assert texts == [f"Did not happen: attendance. “{lines[0]}”", f"이루어지지 않음: 지급. “{lines[1]}”"]


def test_accepting_a_korean_month_keeps_the_wording_without_inventing_days(user, receipt_case, client):  # noqa: F811
    text = "예산은 2021년 11월 말에 모두 소진됐다."
    suggestion, = _found(user, receipt_case, text + "\n", "budget.md")
    assert suggestion.payload["date"]["precision"] == "month"
    assert not Event.objects.filter(links__proceeding=receipt_case).exists()
    response = client.post(f"/api/proceedings/{receipt_case.code}/analysis/suggestions/{suggestion.local_id}/review",
                           {"revision": suggestion.revision, "action": "accept"}, format="json")
    assert response.status_code == 200, response.content
    event = Event.objects.get(links__proceeding=receipt_case)
    assert event.precision == "month" and event.date_end is None
    assert event.date_label == "November 2021" and event.date_text == "2021년 11월 말"
    account = event.accounts.get()
    assert account.date_text == event.date_text and account.precision == "month" and account.date_end is None


def test_the_next_day_in_the_same_sentence_is_a_second_event(user, receipt_case):  # noqa: F811
    found = _found(user, receipt_case, "2026년 5월 6일 피고가 집을 나갔고, 다음 날 저는 경찰에 신고하였습니다.\n", "next.md")
    assert [s.payload["date"]["date_start"] for s in found] == ["2026-05-06", "2026-05-07"]


def test_a_month_or_year_is_never_made_into_a_day():
    for line, precision in (("지난달 말에 보일러가 고장 났어요", "month"),
                            ("The heating broke down at the end of last month.", "month"),
                            ("I signed the renewal last month.", "month"), ("We got married last year.", "year"),
                            ("I moved in three months ago.", "month"), ("작년에 결혼했습니다.", "year")):
        (value, _, _), = relative_line(line, previous=None, earlier=Earlier(), block=1, written_on=WRITTEN)
        assert value["precision"] == precision
    # The end of this month is not over yet, so the day stays open.
    assert offered("He paid at the end of the month.") == [(None, None, None)]
    # Without the day a message was written there is nothing to count from.
    assert offered("The roof was repaired yesterday.", None) == [(None, None, None)]


def test_only_the_clause_with_the_date_decides():
    assert offered("I emailed you about this yesterday and have had no answer.") == [("2026-06-16", None, None)]
    assert offered("She told me on May 20, 2026 she couldn't pay.") == [("2026-05-20", None, None)]
    assert offered("I called on May 4, 2026 and they came on May 9, 2026.") == [
        ("2026-05-04", None, None), ("2026-05-09", None, None)]
    assert offered("2026년 5월 3일 남편이 집을 나갔고 그 뒤로 돌아오지 않았습니다.") == [("2026-05-03", None, None)]
    denied = "He never came to the flat and fixed it on May 5, 2026."
    at = denied.index("May 5")
    assert judge(denied, at, at + 11) != EVENT


def _found(user, case, text, name):  # noqa: F811
    run = process(ingest(user, text.encode(), name))
    assert discovery.discover(user, case, run) is None
    return list(GraphSuggestion.objects.filter(
        proceeding=case, rule=discovery.RULE, kind="event", citations__anchor__version=run.version).distinct().order_by("pk"))


def test_two_weeks_later_needs_exactly_one_event_to_count_from(user, receipt_case):  # noqa: F811
    one = _found(user, receipt_case, "We met at the office on May 4, 2026.\n\nIt rained.\n\nTwo weeks later I paid the retainer.\n", "one.md")
    later = next(s for s in one if "retainer" in s.payload["description"])
    assert later.payload["date"]["date_start"] == "2026-05-18"
    assert [c.anchor.quote for c in later.citations.order_by("order")] == [
        "Two weeks later I paid the retainer.", "We met at the office on May 4, 2026."]
    assert discovery.available(later, user)

    two = _found(user, receipt_case, (
        "The parties met at the cafe on March 4, 2026.\n\nThe movers came to the flat on March 9, 2026.\n\n"
        "That evening the tenant felt unwell.\n\nTwo weeks after the meeting she resigned.\n"), "two.md")
    unclear = next(s for s in two if "unwell" in s.payload["description"])
    assert unclear.payload["date"]["precision"] == "unknown" and not unclear.payload["date"].get("date_start")
    assert unclear.payload["date"]["date_text"] == "That evening"
    named = next(s for s in two if "resigned" in s.payload["description"])
    assert named.payload["date"]["date_start"] == "2026-03-18"


@pytest.mark.parametrize(("line", "wording", "expected"), [
    ("The sale completed on March 31, 2026 and title passed to the buyer.", "March 31, 2026", "Sale completed"),
    ("Just got off the phone with the insurer.", "Just (message dated 2026-06-17)", "Call with the insurer"),
    ("I was admitted to St. Brigid Hospital on April 2, 2026.", "April 2, 2026", "I was admitted to St. Brigid Hospital"),
    ("By letter of May 6, 2026 we told you that the lease would not be renewed.", "May 6, 2026",
     "Told you that the lease would not be renewed"),
    ("저는 2026년 4월 2일 성모병원에 입원했습니다.", "2026년 4월 2일", "성모병원에 입원했음"),
    ("2026년 5월 5일 전기 배선을 점검하였습니다.", "2026년 5월 5일", "전기 배선을 점검하였음"),
])
def test_a_title_says_what_happened_in_the_words_of_the_source(line, wording, expected):
    assert title(line, wording) == expected
    suggestion = SimpleNamespace(payload={"description": f"Source mentions a date: {line}", "date": {"date_text": wording}})
    assert suggestion_title(suggestion) == expected


def test_two_sources_with_different_date_wording_say_the_same_thing():
    assert discovery._event_words("Both of us signed the lease yesterday.") == discovery._event_words(
        "Both of us signed the lease on June 16, 2026.")
    assert discovery._event_words("어제 임대차계약서에 서명했습니다.") == discovery._event_words(
        "2026년 6월 16일에 임대차계약서에 서명했습니다.")


def test_an_accepted_event_keeps_the_sentence_without_the_rules_label():
    sentence = "The sale completed on March 31, 2026 and title passed to the buyer."
    assert event_description({"description": f"Source mentions a date: {sentence}"}) == sentence
    assert event_description({"description": sentence}) == sentence
