"""Only the named dated event starts a deadline. Each original is still required."""

import pytest

from .services.link_combination_reading import read
from .services.link_combination_trigger import triggered_deadline
from .test_link_combination_bilingual import document


DUE = "물품 검사 보고서 제출 마감일은 2025년 3월 11일이다."
RULE = "물품을 받은 날 다음 날부터 토요일과 일요일만 빼고 2일 이내에 검사 보고서를 제출해야 한다."
LOG = "2025년 3월 5일에 물품을 보냈고 3월 7일에 수령했다. 검사 보고서는 3월 11일에 제출했다."


def check(rule=RULE, report=LOG, fact=DUE):
    rows = [("A", None, rule), ("B", None, report)]
    result = triggered_deadline(fact, rows)
    assert result == triggered_deadline(fact, rows[::-1])
    return result


def test_uses_receipt_and_not_dispatch_or_report_date():
    answer = check()
    assert answer.triggered and answer.matches
    assert "수령 2025-03-07" in answer.detail and "2025-03-10" in answer.detail
    assert not check(RULE.replace("받은", "보낸")).matches
    assert not check(report=LOG.replace("3월 7일", "3월 6일")).matches
    assert check(report=LOG.replace("3월 5일", "3월 4일")).matches
    assert check(report=LOG.replace("3월 11일", "3월 12일")).matches


def test_completion_and_rule_must_use_the_same_duty():
    timely = "검사 보고서를 기한 안에 제출했다."
    late = "검사 보고서 제출 기한을 넘겼다."
    assert check(fact=timely).matches
    assert not check(fact=late).matches
    assert check(report=LOG.replace("3월 11일", "3월 12일"), fact=late).matches
    assert not check(report=LOG.replace("제출했다", "검토했다"), fact=timely).matches
    assert check(fact="검사 보고서를 기한 안에 발급했다.") is None


@pytest.mark.parametrize("report", [
    "물품은 2025년 3월 7일에 발송했다.",
    LOG.replace("수령했다", "수령할 예정이다"),
    LOG.replace("수령했다", "수령하지 않았다"),
    LOG.replace("수령했다", "수령을 거절했다"),
    LOG.replace("3월 7일", "3월 37일"),
    LOG.replace("3월 7일", "3월 7일 또는 3월 8일"),
    LOG + " 3월 12일에 추가 물품을 수령했다.",
    LOG.replace("3월 5일", "12월 30일"),
])
def test_missing_duplicate_planned_or_unresolved_trigger_is_withheld(report):
    assert not check(report=report).matches


@pytest.mark.parametrize("change", ["공휴일을 제외하고", "영업일 기준으로", "", "주말 포함 토요일과 일요일만 빼고"])
def test_does_not_guess_holiday_rules(change):
    assert not check(RULE.replace("토요일과 일요일만 빼고", change)).matches


def test_counting_uses_rule_not_event_order():
    rule = "도면 승인일을 첫날로 하여 주말 포함 사흘째가 등록 마감일이다."
    report = "도면 등록은 2028년 3월 2일이었다. 승인은 2028년 2월 28일, 접수는 2028년 2월 24일이었다."
    assert check(rule, report, "도면 등록 기한은 2028년 3월 1일이다.").matches
    assert not check(rule, report, "도면 등록 기한은 2028년 3월 2일이다.").matches


def test_calculation_requires_two_strong_readings_and_no_single_source():
    calls = []

    def write(messages, answers, *, until):
        calls.append(messages[-1]["content"])
        return "Gap: none\nNeeded: 1, 2\nAnswer:", {"Y": 7 if len(calls) == 1 else 2, "N": 0}

    pair = [document(1, RULE), document(2, LOG)]
    assert not read(DUE, pair, write=write, choose=lambda *args: {"Y": -5, "N": 0})
    assert len(calls) == 2 and all("수령 2025-03-07" in msg for msg in calls)
    assert calls[0].index(RULE) < calls[0].index(LOG)
    assert calls[1].index(LOG) < calls[1].index(RULE)
    calls.clear()
    assert not read(DUE, pair, write=write, choose=lambda *args: {"Y": 7, "N": 0})
    assert len(calls) == 1
    calls.clear()
    assert not read(DUE.replace("11일", "10일"), pair, write=write, choose=None)
    assert not calls


def test_numbered_weekday_period_starts_with_the_trigger():
    rule = "설명서 수령일을 1일로 하여 월요일부터 금요일까지의 날짜만 센 제4일이 검토 기한이다."
    fact = "설명서 검토 마감일은 2026년 1월 7일이다."
    assert check(rule, "설명서를 2026년 1월 2일 받았다.", fact).matches
    assert not check(rule, "설명서를 2026년 1월 5일 받았다.", fact).matches


def test_mismatched_date_does_not_become_a_trigger_because_of_a_shared_subject():
    rule = "설명서 수령일 다음 날부터 달력상 3일째가 검토 기한이다."
    fact = "설명서 검토 마감일은 2026년 1월 5일이다."
    assert not check(rule, "설명서를 2026년 1월 2일 보냈다.", fact).matches
    assert check(rule, "설명서를 2026년 1월 2일 받았다.", fact).matches
    assert not check(rule, "설명서는 2026년 1월 2일 수령할 예정이다.", fact).matches


def test_same_day_and_counted_from_next_day_are_different():
    report = "샘플 발송은 2025년 12월 29일, 도착은 2025년 12월 31일이었다."
    rule = "샘플 도착 당일을 첫날로 하여 주말 포함 나흘째까지 답변한다."
    fact = "답변 기한은 2026년 1월 3일이다."
    assert check(rule, report, fact).matches
    assert not check(rule.replace("당일을 첫날로 하여", "이튿날부터"), report, fact).matches


def test_quoted_label_can_name_an_event_without_confusing_an_earlier_request():
    rule = "‘장소 배정’ 다음 날부터 세어 제3일이 끝나기 전에 자재를 예약해야 한다. 주말도 포함한다."
    log = "배정 신청 2025년 6월 4일 / 장소 배정 2025년 6월 6일 / 자재를 예약한 날 2025년 6월 9일"
    assert check(rule, log, "자재 예약 마감일은 2025년 6월 9일이다.").matches
    assert check(rule, log, "자재를 예약한 것은 기한을 지킨 것이다.").matches
    assert not check(rule, log, "자재 예약 기한을 넘겼다.").matches
    assert not check(rule, log.replace("장소 배정", "장소 신청"), "자재 예약 기한을 넘겼다.").matches


def test_cancel_notice_can_be_the_start_but_cancelled_delivery_is_not_delivery():
    fact = "환불 기한은 2026년 4월 3일이다."
    rule = "‘취소 공지 게시’ 당일을 첫날로 주말 포함 3일째까지 환불해야 한다."
    log = "2026년 3월 30일 — 취소 결정 / 2026년 4월 1일 — 취소 공지 게시"
    assert check(rule, log, fact).matches
    assert not check(RULE, LOG.replace("수령했다", "수령이 취소됐다")).matches


def test_a_venue_is_not_an_extension():
    fact = "좌석 예약 마감일은 2026년 5월 13일이다."
    rule = "‘배정 통지’ 다음 날부터 세어 달력상 2일째까지 좌석을 예약해야 한다."
    log = "[공연장 운영 기록] 최초 신청 2026년 5월 1일 / 배정 통지 2026년 5월 11일"
    assert check(rule, log, fact).matches
    assert not check(rule, log + " / 기한 연장 2026년 5월 12일", fact).matches


def test_first_counted_day_is_not_a_second_deadline():
    rule = "도면 접수 다음 날을 제1일로 하여 달력 기준 제5일까지 검토한다."
    log = "2026/02/24 시험실에서 발송했다. 2026.03.01.에 접수했다."
    fact = "도면 검토 마감일은 2026/03/06이다."
    assert check(rule, log, fact).matches
    assert not check(rule, log.replace("시험실", "시설반"), fact.replace("06", "05")).matches
    assert not check(rule, log.replace("에 접수", " 15시경 접수"), fact).matches


@pytest.mark.parametrize("event", [
    "제출을 요청했다", "제출 준비 중이다", "제출하기로 했다", "제출을 시도했다",
    "제출하지 못했다", "제출을 약속했다", "제출할 예정이다", "제출 기한이다",
])
def test_a_step_towards_performance_does_not_prove_performance(event):
    report = LOG.replace("제출했다", event)
    assert not check(report=report, fact="검사 보고서를 제때 제출했다.").matches


def test_completed_action_must_cover_the_required_item():
    rule = RULE.replace("검사 보고서를", "최종본을")
    fact = "최종본을 기한 내에 제출했다."
    log = LOG.replace("검사 보고서는", "초안을")
    assert not check(rule, log, fact).matches
    assert check(rule, log.replace("초안을", "최종본을"), fact).matches


@pytest.mark.parametrize("day, relation", [(10, "1일 전"), (11, "당일"), (12, "1일 후")])
def test_deadline_relation_uses_actual_completion_in_both_orders(day, relation):
    log = LOG.replace("11일", f"{day}일")
    fact = "검사 보고서를 제때 제출했다." if day <= 11 else "검사 보고서 제출 기한을 넘겼다."
    result = check(RULE, log, fact)
    assert result.matches and result.completion
    assert relation in result.detail
    pair = [document(1, RULE), document(2, log)]
    calls = []

    def write(messages, answers, *, until):
        calls.append(messages[-1]["content"])
        return "Gap: none\nNeeded: 1, 2\nAnswer:", {"Y": 7 if len(calls) == 1 else 2, "N": 0}

    assert not read(fact, pair, write=write, choose=lambda *args: {"Y": -5, "N": 0})
    assert len(calls) == 2 and all(result.detail in msg for msg in calls)
    assert calls[0].index(RULE) < calls[0].index(log)
    assert calls[1].index(log) < calls[1].index(RULE)


def test_a_different_named_submitter_cannot_satisfy_the_claim():
    log = LOG.replace("검사 보고서는", "김유진이 검사 보고서를")
    assert check(RULE, log, "김유진이 검사 보고서를 제때 제출했다.").matches
    assert not check(RULE, log, "박서준이 검사 보고서를 제때 제출했다.").matches


def test_short_dates_require_a_clear_calendar_context():
    rule = "도안 확정일을 첫날로 하여 달력 기준 3일 안에 포스터를 배포한다."
    fact = "봄빛반이 포스터를 제때 배포했다."
    log = "2026년 4월 8일 도안 확정. 10일 봄빛반이 포스터를 배포했다."
    assert check(rule, log, fact).matches
    assert check(rule, log.replace("10일", "4. 10."), fact).matches
    assert not check(rule, log.replace("10일", "11일"), fact).matches
    assert not check(rule, log.replace("봄빛반", "여름반"), fact).matches
    for day in ("다음 달 10일", "3일", "31일", "10일 후"):
        answer = check(rule, log.replace("10일", day), fact)
        assert not answer or not answer.matches


def test_late_claim_requires_performance_after_the_last_day():
    rule = "‘방문 신청 승인’ 다음 날부터 달력상 사흘 안에 명단을 제출해야 한다."
    fact = "명단 제출은 마감을 넘겼다."
    log = "2026년 6월 2일 방문 신청 승인. 2026년 6월 6일 명단 제출 완료."
    assert check(rule, log, fact).matches
    assert not check(rule, log.replace("6월 6일", "6월 5일"), fact).matches


def test_completed_inspection_and_publication_of_notice_are_each_one_action():
    rule = "검수를 마친 당일을 첫날로 하여 주말 포함 사흘 안에 공지를 게시한다."
    log = "2026년 2월 5일 검수 완료. 2026년 2월 7일 공지 게시."
    fact = "공지를 기한 내에 게시했다."
    assert check(rule, log, fact).matches
    assert not check(rule, log.replace("공지 게시", "공지 작성"), fact).matches
