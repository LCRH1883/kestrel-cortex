"""Guard the extra confidence check for two independent Korean records."""

from datetime import date
from types import SimpleNamespace

import pytest

from .services import link_combination_reading as reader
from .services.link_combination_fact import Turn

FACT = "분실물을 찾은 사람이 경비실에 열쇠도 맡겼다."


def record(index, text):
    source = SimpleNamespace(run=SimpleNamespace(pk=index))
    return Turn(str(index), index, "담당자", date(2025, 1, 1), text, source=source)


PAIR = (record(1, "분실물을 찾은 사람은 아래층의 유일한 주민이다."), record(2, "열쇠를 맡긴 분은 아래층의 유일한 주민이다."))


def scores(margin):
    return {"Y": 0, "N": -margin}


@pytest.mark.parametrize(("primary", "extra", "repeat", "solo", "accept"), [
    ((1.5, -1.7), (1, 1), 7, -3, True),
    ((1, 1), (1, 1), 7, -3, True),
    ((1, 1), (3, -1), 7, -3, False),
    ((1, 1), (0.1, 0.4), 7, -3, False),
    ((1, 1), (0.4, 1.4), 7, -3, True),
    ((1, -6), (1, 1), 7, -3, False),
    ((1, 1), (1, 1), 2, -3, False),
    ((1, 1), (1, 1), 7, 4, False),
])
def test_focused_questions_preserve_order_context_and_strength(primary, extra, repeat, solo, accept):
    initial = iter(primary)
    readings = iter((7, repeat))
    reversed_orders = []

    def write(messages, answers, *, until):
        return "Gap: none\nNeeded: 1,2\nAnswer:", scores(next(readings))

    def choose(messages, answers):
        block = messages[-1]["content"]
        if not all(row.text in block for row in PAIR):
            return scores(solo)
        if messages[0]["content"].startswith("한국어 기록"):
            backwards = block.index(PAIR[0].text) > block.index(PAIR[1].text)
            reversed_orders.append(backwards)
            return scores(extra[backwards])
        return scores(next(initial))

    assert reader.read(FACT, PAIR, write=write, choose=choose) == ((0, 1) if accept else ())
    assert reversed_orders == [False, True]


def test_no_reconsideration_for_two_negative_votes_or_more_than_two_passages():
    def unexpected(*args):
        pytest.fail("No extra model call expected")

    rows = reader._rows(PAIR)
    assert not reader._confirmed_connection(unexpected, FACT, rows, [-1, -1])
    assert not reader._confirmed_connection(unexpected, FACT, rows + rows[:1], [1, 1])


def test_focused_check_cannot_overrule_context():
    rows = PAIR + (record(3, "정정합니다. 다른 건물의 열쇠입니다."),)

    def choose(messages, answers):
        return scores(-3 if rows[2].text in messages[-1]["content"] else 1)

    def write(*args, **kwargs):
        return "Gap: none\nNeeded: 1,2\nAnswer:", scores(7)

    assert reader.read(FACT, rows, write=write, choose=choose) == ()


@pytest.mark.parametrize("duration", ["하루 앞서", "한 시간 뒤", "15분 이내에", "2영업일 후", "사흘 만에"])
def test_sequence_alone_cannot_establish_elapsed_time(duration):
    def unexpected(*args):
        pytest.fail("An order check cannot establish the length of an interval")

    fact = f"승인보다 {duration} 공지했다."
    assert not reader._confirmed_connection(unexpected, fact, reader._rows(PAIR), [1, 1])


@pytest.mark.parametrize("second, expected", [(5.0, ()), (5.6, (0, 1))])
def test_time_needs_combined_strength_and_verified_order(second, expected):
    rows = (record(1, "오늘 13:15 경보가 울렸다."), record(2, "오늘 13:20 전원을 연결했다."))
    margins = iter((4.5, second))

    def write(*args, **kwargs):
        return "Gap: none\nNeeded: 1,2\nAnswer:", scores(next(margins))

    def choose(messages, answers):
        return scores(1 if all(r.text in messages[-1]["content"] for r in rows) else -3)

    assert reader.read("경보가 울린 뒤 전원을 연결했다.", rows, write=write, choose=choose) == expected


@pytest.mark.parametrize("third, expected", [(3, ()), (7, (0, 1)), (-7, ())])
def test_roster_retry_requires_a_strong_reversed_role_reading(third, expected):
    rows = (record(1, "위원장 문하늘과 대표자 이서준이 참석했다."), record(2, "자료를 제출한 사람은 문하늘입니다."))
    margins = iter((7, 7, third))
    initial = iter((-0.6, 0.3))
    blocks = []

    def write(messages, *args, **kwargs):
        blocks.append(messages[-1]["content"])
        return "Gap: none\nNeeded: 1,2\nAnswer:", scores(next(margins))

    def choose(messages, answers):
        return scores(next(initial) if all(r.text in messages[-1]["content"] for r in rows) else -3)

    assert reader.read("위원장이 자료를 제출했다.", rows, write=write, choose=choose) == expected
    assert len(blocks) == 3
    assert blocks[2].index(rows[1].text) < blocks[2].index(rows[0].text)


@pytest.mark.parametrize("second, gap, needed, expected", [
    (7, "none", "1,2", (0, 1)), (4, "none", "1,2", ()), (7, "none", "1", ()), (7, "순서 반대", "1,2", ()),
])
def test_arithmetic_requires_both_citations_and_a_strong_direction_check(second, gap, needed, expected):
    rows = (record(1, "1월 1일 봉투를 맡겼다."), record(2, "1월 3일 봉투를 찾아갔다."))
    reads = []

    def write(messages, answers, *, until):
        reads.append(messages[-1]["content"])
        if len(reads) == 1:
            return "Gap: none\nNeeded: 1,2\nAnswer:", scores(6)
        assert reads[-1].index("찾아갔다") < reads[-1].index("맡겼다")
        assert "차이 2일" in messages[-1]["content"]
        assert "차이 2일" not in messages[0]["content"]
        return f"Gap: {gap}\nNeeded: {needed}\nAnswer:", scores(second)

    assert reader.read("봉투를 맡기고 이틀 뒤 찾아왔다.", rows, write=write,
                       choose=lambda *a: scores(-1)) == expected
    assert len(reads) == 2


def test_bad_distance_vetoes_strong_yes():
    rows = (record(1, "1월 1일 10:20 접수했다."), record(2, "1월 2일 10:21 통보했다."))
    assert not reader.read("접수 후 24시간 이내에 통보했다.", rows,
                           write=lambda *a, **kw: ("Gap: none\nNeeded: 1,2\nAnswer:", scores(9)),
                           choose=lambda *a: scores(9))


@pytest.mark.parametrize("day, second, expected", [(11, 7, (0, 1)), (12, 7, ()), (11, 1, ())])
def test_deadline_check_requires_matching_records_in_both_orders(day, second, expected):
    rows = (record(1, "수령한 날은 1월 9일이다. 다음 날부터 주말도 포함해 2일 이내에 서류를 제출해야 한다."),
            record(2, f"1월 {day}일에 서류를 제출했다."))
    requests = []

    def write(messages, *args, **kwargs):
        requests.append(messages[-1]["content"])
        return "Gap: none\nNeeded: 1,2\nAnswer:", scores(7 if len(requests) == 1 else second)

    assert reader.read("서류를 기한 내에 제출했다.", rows, write=write, choose=lambda *args: scores(-4)) == expected
    if day == 12:
        assert not requests
    else:
        assert len(requests) == 2
        assert "기록 1 규칙" in requests[0] and "기록 2 규칙" in requests[1]


@pytest.mark.parametrize("margin,solo,expected", [(7, -3, (0, 1)), (2, -3, ()), (7, 4, ())])
def test_verified_sequence_rechecks_weak_votes_without_waiving_either_reading(margin, solo, expected):
    rows = [record(1, "오늘 14:00 경보가 울렸다."), record(2, "오늘 14:30 전원을 연결했다.")]
    margins = iter((7, margin))

    def choose(messages, answers):
        return scores(-1 if all(r.text in messages[-1]["content"] for r in rows) else solo)

    def write(*args, **kwargs):
        return "Gap: none\nNeeded: 1,2\nAnswer:", scores(next(margins))

    assert reader.read("경보가 울린 뒤 전원을 연결했다.", rows, write=write, choose=choose) == expected


def test_wrong_handover_party_blocks_even_a_confident_reading():
    rows = [record(1, "장비는 관리자가 신입 직원에게 전달했다"),
            record(2, "관리자는 문하늘, 신입 직원은 김서준이었다")]
    assert not reader.read("김서준이 장비를 전달했다.", rows,
                           write=lambda *a, **kw: ("Gap: none\nNeeded: 1,2\nAnswer:", scores(9)),
                           choose=lambda *a: scores(9))
