from datetime import date

import pytest

from .services.link_combination_intervals import interval


@pytest.mark.parametrize("claim, first, second, expected", [
    ("다음 날 도착했다.", "2024-02-29", "2024-03-01", True),
    ("다음 달 승인했다.", "2024-12-31", "2025-01-02", True),
    ("이틀 뒤 승인했다.", "2025-01-31", "2025-02-01", False),
    ("같은 날 승인했다.", "오늘", "어제", False),
    ("승인 뒤 두 번째 월요일에 제출했다.", "2025-11-07", "2025-11-17", True),
    ("승인 뒤 두 번째 월요일에 제출했다.", "2025-11-07", "2025-11-24", False),
    ("24시간 안에 제출했다.", "3월 1일 14:20", "2일 14:21", False),
    ("24시간 안에 제출했다.", "3월 1일 14:20", "2일 14:20", True),
    ("48시간이 지난 뒤에야 도착했다.", "3월 1일 14:20", "3일 14:21", True),
    ("48시간이 지난 뒤에야 도착했다.", "3월 1일 14:20", "3일 14:19", False),
    ("24시간 미만이었다.", "3월 1일 14:20", "2일 14:20", False),
    ("적어도 30분 걸렸다.", "3월 1일 23:45", "2일 00:16", True),
    ("24시간 안에 제출했다.", "3월 1일", "2일 14:20", None),
    ("24시간 안에 제출했다.", "3월 1일 14:20 예정", "2일 14:20", None),
    ("3영업일 뒤 도착했다.", "3월 1일", "3월 4일", None),
    ("하루 뒤 도착했다.", "3월 1일과 3월 2일", "3월 2일", None),
])
def test_distance_is_independent_of_display_order(claim, first, second, expected):
    rows = [("작성자", date(2025, 3, 5), text) for text in (first, second)]
    for pair in (rows, rows[::-1]):
        assert interval(claim, pair)[0] is expected


@pytest.mark.parametrize("claim, a, b, expected", [
    ("1시간 20분 이내", "23:00", "00:20", True),
    ("1시간 20분 미만", "23:00", "00:20", False),
    ("1시간 19분 넘게", "23:00", "00:20", True),
    ("1시간 19분 이내", "23:00", "00:20", False),
    ("1시간 60분", "23:00", "01:00", None),
    ("1시간 또는 20분", "23:00", "00:20", None),
    ("2시간 이내", "23:00", "1시 00분", None),
    ("1시간 59분 이내", "23:00", "1시 00분", False),
])
def test_combined_clock_limit(claim, a, b, expected):
    rows = [("갑", None, "2025-04-30 " + a), ("을", None, "2025-05-01 " + b)]
    for pair in (rows, rows[::-1]):
        assert interval(claim, pair)[0] is expected
