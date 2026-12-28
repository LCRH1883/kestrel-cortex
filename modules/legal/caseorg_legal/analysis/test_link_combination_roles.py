import pytest

from .services.link_combination_roles import role_link


@pytest.mark.parametrize("fact, left, right, expected", [
    ("김유나가 계약했다.", "계약자는 3번이었다.", "3번 김유나, 5번 신우빈", "3번"),
    ("김유나가 계약했다.", "계약자는 3번이었다.", "13번 김유나, 5번 신우빈", ""),
    ("김유나가 서명했다.", "매수인은 왼쪽에 서명했다.", "왼쪽은 김유나 씨였다.", "왼쪽"),
    ("김유나가 인수했다.", "야간 당직이 인수했다.", "야간 당직은 김유나입니다.", "당직"),
    ("수신인은 직원이었다.", "수신인은 이준서였습니다.", "이준서 씨는 직원이다.", "이준서"),
    ("수신인은 직원이었다.", "수신인은 이준서였습니다.", "동명이인 이준서 씨도 있다.", ""),
    ("두 사람은 동일인이다.", "유일한 주민이다.", "유일한 직원이다.", ""),
    ("김유나가 서명했다.", "날짜를 확인했다.", "김유나 씨는 그날 출근했다.", ""),
])
def test_possible_links_require_evidence_in_both_texts(fact, left, right, expected):
    rows = [("김유나", None, text) for text in (left, right)]
    hint = role_link(fact, rows)
    assert hint == role_link(fact, rows[::-1])
    assert expected in hint if expected else not hint


def test_transfer_distinguishes_giver_and_receiver():
    from .services.link_combination_roles import handover

    report = ("갑", None, "장비는 관리자가 신입 직원에게 전달했다")
    roster = ("을", None, "관리자는 문하늘, 신입 직원은 김서준이었다")
    for rows in ([report, roster], [roster, report]):
        assert handover("문하늘이 장비를 전달했다.", rows) is True
        assert handover("김서준이 장비를 전달했다.", rows) is False
        assert handover("김서준이 열쇠를 전달했다.", rows) is None
    assert handover("문하늘이 장비를 전달했다.", [report, ("을", None, "관리자는 문하늘")]) is None
