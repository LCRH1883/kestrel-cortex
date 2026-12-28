"""Only explicit counting rules can supply a date to a Korean cross-record reading."""

from datetime import date

import pytest

from .services.link_combination_reasoning import deadline, shared_detail

FACT = "대여 건은 기한 내에 처리됐다."
RULE = "대여 건에서 안내받은 날은 3월 7일이다. 다음 날부터 토요일과 일요일만 빼고 2일 이내에 장비를 반납해야 한다."


def pair(rule=RULE, text="3월 11일에 장비를 반납했다."):
    return [("갑", date(2025, 3, 12), rule), ("을", date(2025, 3, 13), text)]


def test_weekend_rule_and_inclusive_deadline_are_independent_of_source_order():
    for rows in (pair(), pair()[::-1]):
        answer = deadline(FACT, rows)
        assert (answer.start, answer.end, answer.within) == ("2025-03-10", "2025-03-11", True)
        assert answer.note(True) == deadline(FACT, rows[::-1]).note(False)
    assert not deadline(FACT, pair(text="3월 12일에 장비를 반납했다.")).within
    rule = RULE.replace("다음 날부터 토요일과 일요일만 빼고", "당일부터 주말도 포함해")
    answer = deadline(FACT, pair(rule))
    assert (answer.start, answer.end, answer.within) == ("2025-03-07", "2025-03-08", False)


@pytest.mark.parametrize("rows", [
    pair(RULE.replace("다음 날부터", "")),
    pair(RULE.replace("토요일과 일요일만 빼고", "공휴일을 제외하고")),
    pair(RULE.replace("토요일과 일요일만 빼고", "")),
    pair(text="3월 11일에 장비를 반납할 예정이다."),
    pair(text="3월 11일에 장비를 수리했다."),
    pair(text="3월 11일에 도서를 반납했다."),
    pair(text="3월 11일 또는 3월 12일에 장비를 반납했다."),
])
def test_unresolved_deadlines_cannot_confirm_a_claim(rows):
    assert deadline(FACT, rows) is None


def test_shared_object_requires_an_exact_token_in_both_records():
    assert "장비" in shared_detail(FACT, pair())
    assert not shared_detail(FACT, pair(text="도서를 반납했다."))

    assert not shared_detail(FACT, pair("정문에서 기다렸다.", "정문에서 만났다."))


@pytest.mark.parametrize("phrase, expected", [
    ("기한을 넘겼다", True), ("기한을 지켰다", False),
    ("마감일 다음 날이다", True), ("마감 당일이다", False),
])
def test_explicit_due_date_and_completed_act(phrase, expected):
    from .services.link_combination_reasoning import stated_due_date

    fact = "사본 제출 " + phrase
    rule = "사본 제출 기한은 3월 1일이다."
    rows = pair(rule, "3월 2일에 사본을 제출했다.")
    for ordered in (rows, rows[::-1]):
        assert stated_due_date(fact, ordered)[0] is expected
    for other in ("3월 2일에 원본을 제출했다.", "3월 2일에 사본을 제출할 예정이다."):
        assert stated_due_date(fact, pair(rule, other))[0] is None


def test_object_can_be_unmarked_but_must_be_a_whole_word():
    assert "신분증" in shared_detail(FACT, pair("신분증을 맡겼다.", "신분증 보관 완료."))
    assert not shared_detail(FACT, pair("신분증을 맡겼다.", "신분증명서를 보관했다."))


def test_reference_does_not_match_a_longer_code():
    from .services.link_combination_bridge import _matches

    assert _matches("KR-178", "접수 KR-178을 승인했다.")
    for different in ("KR-1780", "KR-178A", "KR-178-3", "AKR-178"):
        assert not _matches("KR-178", different)
