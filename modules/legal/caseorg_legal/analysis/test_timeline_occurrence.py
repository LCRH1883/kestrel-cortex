"""Appointment dates in narrative passages, including a change of plan and what actually happened."""

import pytest

from .services.timeline_occurrence import STATEMENT, judge
from .services.timeline_passages import MENTION, STATED, dated_line


@pytest.mark.parametrize("line", [
    "We pencilled in April 8, 2025 for the hearing.",
    "They penciled in April 8, 2025 for delivery.",
    "2025년 4월 8일자 단체 예약은 취소 건입니다.",
    "2025년 4월 8일자 업체 주문은 취소되었습니다.",
    "We pushed the morning session back to April 8, 2025.",
    "The storm delayed the opening until April 8, 2025.",
    "2025년 4월 8일 저녁 식사 예약은 취소 처리되었습니다.",
    "2025년 4월 8일로 잡혀 있던 교육 일정은 뒤로 밀렸다.",
    "The agenda lists a closed hearing for April 8, 2025.",
    "The director may attend on April 8, 2025.",
    "We expect to open on April 8, 2025.",
    "The inspection was set for April 8, 2025.",
    "We booked a site visit for April 8, 2025.",
    "The mediator moved the hearing to April 8, 2025.",
    "The interview was postponed until April 8, 2025.",
    "The hearing was rescheduled for April 8, 2025.",
    "The inspection on April 8, 2025 was later called off.",
    "We cancelled the appointment for April 8, 2025.",
    "We decided to meet on April 8, 2025.",
    "We will meet as planned on April 8, 2025.",
    "2025년 4월 8일에 만나기로 합의했습니다.",
    "2025년 4월 8일, 현장에서 만나기로 했습니다.",
    "재판은 2025년 4월 8일로 기일이 변경되었습니다.",
    "상담 날짜를 2025년 4월 8일로미뤘습니다.",
    "2025년 4월 8일에 잡힌 회의가 취소되었습니다.",
    "2025년 4월 8일 면담은 다음 주로 미뤄졌습니다.",
    "2025년 4월 8일 예정대로 회의를 열겠습니다.",
])
def test_the_day_set_for_a_plan_remains_a_statement(line):
    (_, label), = dated_line(line)
    assert label == f"{STATED}: {line}"


@pytest.mark.parametrize(("line", "date"), [
    ("We never met as planned on April 8, 2025.", "April 8, 2025"),
    ("2025년 4월 8일 예정대로 회의가 열리지 않았습니다.", "2025년 4월 8일"),
])
def test_as_planned_does_not_override_a_denial(line, date):
    # The separate missed-event reader may offer these with an explicit non-occurrence label.
    start = line.index(date)
    assert judge(line, start, start + len(date)) == STATEMENT


@pytest.mark.parametrize("line", [
    "At the end of the night shift on April 8, 2025, the guard locked the door.",
    "원본은 2025년 4월 8일에 받았다.",
    "Although we were aiming for April 12, 2025, we finished on April 8, 2025.",
    "The hearing went ahead as scheduled on April 8, 2025.",
    "We met as planned on April 8, 2025.",
    "On April 8, 2025 we cancelled the appointment.",
    "The hearing was postponed on April 8, 2025.",
    "We planned to meet on April 3, 2025 but met on April 8, 2025.",
    "We planned to meet on 3 April 2025 but met on 8 April 2025.",
    "We postponed the visit until April 3, 2025 but arrived on April 8, 2025.",
    "2025년 4월 8일 예정대로 회의가 열렸습니다.",
    "2025년 4월 8일 계획대로 공사를 마쳤습니다.",
    "2025년 4월 8일에 예약을 취소했습니다.",
    "2025년 4월 8일에 면담 취소 통보를 받았습니다.",
    "2025년 4월 3일로 잡혔던 회의가 연기되었고 2025년 4월 8일에 실제로 열렸습니다.",
])
def test_the_day_of_the_act_is_kept(line):
    (day, label), = dated_line(line)
    assert day["date_start"] == "2025-04-08"
    assert label == f"{MENTION}: {line}"
