"""Two-source timing checks cannot supply a missing participant, date or duty."""

import pytest

from .services.link_combination_reading import read
from .services.link_combination_reasoning import counted_days
from .services.link_combination_temporal import calendar, ranking
from .test_link_combination_bilingual import document

CLAIM = "먼저 출발한 선박은 연료를 운반했다."
LOG = "오늘 세 선박의 출항 기록은 유람호 오후 1시 3분, 새벽호 낮 12시 58분, 나래호 오후 1시 정각이다."
LOAD = "유람호는 철강, 새벽호는 연료, 나래호는 석탄을 운반했다."
FACT = "연구실은 보고서 제출 기한을 지켰다."
RULE = "보고서는 2024년 2월 28일 통지 다음 날부터 달력으로 3일 이내에 제출한다."
ACT = "연구실에서 2024년 3월 2일에 보고서를 제출했다."


def compare(rule=RULE, act=ACT, fact=FACT):
    rows = [("", None, rule), ("", None, act)]
    answer = calendar(fact, rows)
    assert calendar(fact, rows[::-1]) == answer
    return answer


def test_rank_is_independent_of_listing_and_document_order():
    for texts in ([LOG, LOAD], [LOAD, LOG]):
        result = ranking(CLAIM, texts)
        assert result.matches and "12:58:00" in result.detail
        assert not ranking(CLAIM.replace("먼저", "마지막으로"), texts).matches
    assert not ranking(CLAIM, [LOG, LOAD.replace("연료", "철재").replace("석탄", "연료")]).matches


@pytest.mark.parametrize("change", ["오후 1시 정각", "낮 12시 83분", "오후 1시 3분", "12시 58분", "낮 12시 58분쯤"])
def test_ties_and_unresolved_clocks_do_not_establish_order(change):
    assert ranking(CLAIM, [LOG.replace("낮 12시 58분", change), LOAD]) is None


def test_count_calendar_days_leap_day_and_late_claim():
    assert compare().matches
    assert "2024-02-29" in compare().detail
    assert not compare(RULE.replace("다음 날부터", "당일부터")).matches
    late = ACT.replace("3월 2일", "3월 3일")
    assert compare(act=late, fact=FACT.replace("지켰다", "넘겼다")).matches
    assert not compare(act=late).matches


def test_skip_only_written_weekends_and_cross_year():
    rule = "보고서는 2024년 12월 27일 통지 다음 날부터 주말만 제외하고 3일 이내에 제출한다."
    actual = "2025년 1월 1일에 보고서를 제출했다."
    assert compare(rule, actual).matches
    assert "2024-12-30" in compare(rule, actual).detail
    assert not compare(rule, actual.replace("1일", "2일")).matches
    assert compare(rule.replace("주말만", "공휴일도"), actual) is None


@pytest.mark.parametrize("word", ["다음 날부터", "달력으로", "3일 이내에"])
def test_missing_conventions_are_never_invented(word):
    assert compare(RULE.replace(word, "")) is None


def test_direct_cutoff_requires_comparable_clocks():
    rule = "보고서 제출 마감은 2024년 3월 2일 오후 2시 30분까지다."
    assert compare(rule, ACT) is None
    assert compare(rule, ACT.replace("2일에", "2일 14:30에")).matches
    assert not compare(rule, ACT.replace("2일에", "2일 14:31에")).matches
    assert compare(rule, ACT.replace("2일에", "2일 2시 30분에")) is None


def test_date_and_object_checks():
    from datetime import date

    assert compare(act=ACT.replace("보고서", "제안서")) is None
    assert compare(act=ACT.replace("제출했다", "제출할 예정이다")) is None
    assert compare(act=ACT.replace("3월 2일", "3월 32일")) is None
    assert compare(act=ACT + " 2024년 3월 4일에도 제출했다.") is None
    assert compare(RULE.replace("2024년 ", ""), ACT.replace("2024년 ", "")) is None
    assert counted_days(date.max, 2, True, False) is None


def test_time_check_still_requires_reverse_confirmation_and_both_originals():
    calls = []

    def write(messages, answers, *, until):
        calls.append(messages[-1]["content"])
        return "Gap: none\nNeeded: 1, 2\nAnswer:", {"Y": 8, "N": 0}

    pair = [document(1, LOG), document(2, LOAD)]
    negative = lambda *args: {"Y": -6, "N": 0}
    assert read(CLAIM, pair, write=write, choose=negative) == (0, 1)
    assert len(calls) == 2 and "12:58:00" not in calls[0] and "12:58:00" in calls[1]
    assert calls[1].index(LOAD) < calls[1].index(LOG)
    assert not read(CLAIM, pair, write=write, choose=lambda *args: {"Y": 8, "N": 0})
    calls.clear()
    assert not read(CLAIM.replace("먼저", "마지막으로"), pair, write=write, choose=negative)
    assert not calls


def test_initials_and_topic_assignment():
    log = "오전 행사에서 A는 09:40, B는 09:02, C는 09:10에 출발했다."
    cargo = "A가 책상, B가 의자, C가 침대를 실었다."
    assert ranking("첫 출발 차량은 의자를 실었다.", [log, cargo]).matches
    assert not ranking("첫 출발 차량은 책상을 실었다.", [log, cargo]).matches
    assert ranking("첫 출발 차량에는 의자가 없었다.", [log, cargo]) is None
    assert ranking("마지막 차량에는 의자가 열 개 미만이다.", [log, cargo]) is None


@pytest.mark.parametrize(("start", "end", "expected"), [
    ("9월 22일", "10월 1일", True),
    ("9월 21일", "10월 1일", False),
    ("2028년 2월 21일", "2028년 3월 1일", True),
    ("2027년 2월 21일", "2027년 3월 1일", False),
    ("12월 23일", "다음 해 1월 1일", True),
])
def test_deadline_claim_computed_from_trigger_in_other_record(start, end, expected):
    rule = "문서를 받은 날을 포함해 주말과 공휴일도 모두 세며 열흘째가 제출 마감일이다."
    record = f"문서를 {start}에 받았다."
    fact = f"제출 마감일은 {end}이다."
    assert compare(rule, record, fact).matches is expected


def test_excluding_trigger_does_not_confuse_counting_holidays_with_counting_day_one():
    rule = "등록일 다음 날부터 주말과 공휴일을 포함해 사흘째까지 제출해야 한다."
    fact = "제출 기한은 2028년 3월 1일이다."
    assert compare(rule, "등록일은 2028년 2월 27일이다.", fact).matches
    assert compare(rule, "등록일은 2월 27일이다.", fact) is None
    assert compare(rule, "신청일은 2028년 2월 27일이다.", fact) is None
    assert compare(rule.replace("다음 날부터", ""), "등록일은 2028년 2월 27일이다.", fact) is None


def test_written_weekday_ordinal_excludes_trigger_and_weekend():
    fact = "접수 마감일은 2027년 6월 15일이다."
    rule = "신청일을 세지 않고 그 뒤 토·일요일만 제외한 세 번째 날까지 접수한다."
    report = "신청일은 2027년 6월 10일로 기록됐다."
    assert compare(rule, report, fact).matches
    assert not compare(rule.replace("세 번째", "네 번째"), report, fact).matches
    assert compare(rule.replace("토·일요일만 제외한", ""), report, fact) is None
    assert compare(rule, report.replace("2027년 ", ""), fact.replace("2027년 ", "")) is None
