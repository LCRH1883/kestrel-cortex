"""Korean record order and role checks use event times and evidence text, not file order."""

from datetime import date

import pytest

from .services.link_combination_order import event_order, named_roles

DAY = date(2026, 1, 2)
FACT = "계약 해지 의사를 전달한 뒤에도 광고를 송출했다."


def pair(left, right):
    return [("기록실", date(2026, 1, 5), left), ("김서우", DAY, right)]


@pytest.mark.parametrize(("notice", "broadcast", "expected"), [
    ("1월 2일 오후 4시", "오늘 오후 4시 10분", True),
    ("1월 2일 오후 4시 20분", "오늘 오후 4시 10분", False),
    ("1월 2일 16:10", "오늘 오후 4시 10분", None),
    ("1월 2일 오후 12시", "오늘 오전 11시 59분", False),
    ("1월 2일 오전 12시 반", "오늘 01:00", True),
    ("1월 2일 오전 1시", "어제 23:58", False),
    ("12월 31일", "오늘", True),
    ("1월 2일 오후 4시", "오늘 5시", None),
    ("오후 4시", "오늘 오후 4시 10분", None),
    ("1월 2일 오후 4시 80분", "오늘 17:00", None),
    ("1월 2일 15:20", "오늘 16:00부터 18:00까지", None),
    ("1월 2일 15:20", "오늘 16:00 예정", None),
    ("1월 2일 15:20", "오늘 16:00 UTC", None),
])
def test_notice_and_broadcast(notice, broadcast, expected):
    records = pair(f"{notice}에 해지 의사를 직접 전했습니다.", f"{broadcast} 광고를 내보냈습니다.")
    assert event_order(FACT, records) is expected
    assert event_order(FACT, records[::-1]) is expected


def test_before_uses_the_other_order_and_ambiguous_sources_are_not_decisive():
    fact = "계약 체결 전에 펌프를 교체했다."
    assert event_order(fact, pair("1월 3일 계약을 맺었다.", "1월 1일 교체했다.")) is True
    assert event_order(fact, pair("1월 3일 계약을 맺었다.", "1월 4일 교체했다.")) is False
    assert event_order(fact, pair("1월 3일 계약을 맺었다.", "1월 2일 접수, 1월 4일 교체했다.")) is None
    assert event_order(fact, pair("1월 3일 계약을 맺었다.", "계약 체결과 교체는 1월 5일.")) is None


def test_named_roles_do_not_use_writer_metadata_or_another_job():
    fact = "수령인은 김서우였다."
    assert named_roles(fact, pair("수령인은 박하늘입니다.", "김서우는 발신인이었다.")) is False
    assert named_roles(fact, pair("수령인: 김서우", "김서우 씨의 서명이다.")) is True
    assert named_roles(fact, pair("수령인: 김서우", "서명했다.")) is None
    assert named_roles(fact, pair("발신인은 박하늘이다.", "서명했다.")) is None
    assert named_roles(fact, pair("수령인: 김서우", "수령인: 박하늘")) is None


def test_conflicting_order_and_role_override_a_confident_model():
    from types import SimpleNamespace

    from .services.link_combination_fact import Turn
    from .services.link_combination_reading import read

    def proposal(fact, rows):
        turns = [Turn(str(i), i, by, on, text, source=SimpleNamespace(run=SimpleNamespace(pk=i)))
                 for i, (by, on, text) in enumerate(rows)]
        yes = {"Y": 0, "N": -7}

        def choose(messages, answers):
            return yes if all(row.text in messages[-1]["content"] for row in turns) else {"Y": -5, "N": 0}

        return read(fact, turns, write=lambda *a, **kw: ("Gap: none\nNeeded: 1,2\nAnswer:", yes), choose=choose)

    assert proposal(FACT, pair("1월 2일 16:20 통지했다.", "오늘 16:10 송출했다.")) == ()
    assert proposal(FACT, pair("1월 2일 16:00 통지했다.", "오늘 16:10 송출했다.")) == (0, 1)
    assert proposal("상자의 수령인은 김서우였다.", pair("상자 번호는 나무3이다.", "나무3의 수령인은 박하늘이다.")) == ()


def test_current_event_instead_of_settlement_or_repeat():
    fact = "손상을 확인하기 전에 고객이 결제했다."
    assert event_order(fact, pair("1월 2일 손상을 확인했다.", "결제일은 1월 3일이고 정산일은 1월 4일이다.")) is False
    fact = "수정을 요청한 시점은 광고를 처음 송출하기 전이다."
    records = pair("1월 2일 08시 15분에 요청했다.", "첫 송출은 1월 2일 08시 00분이며 두 번째 송출은 09시 30분이다.")
    assert event_order(fact, records) is False
    assert event_order(fact.replace("처음 ", ""), records) is None


def test_same_person_requires_full_name_and_distinct_roles_are_not_interchangeable():
    fact = "작성자와 서명자는 동일인이다."
    assert named_roles(fact, pair("작성자는 김영훈이다.", "서명자는 김영준이다.")) is False
    assert named_roles(fact, pair("작성자는 김영훈이다.", "서명자는 김영훈이다.")) is True
    assert named_roles(fact, pair("작성자는 김영훈이다.", "서명자는 김영준이 아닌 김영훈이다.")) is None
    assert named_roles("담당자는 최수민이었다.", pair("청구 담당자는 김영훈이며 계약 담당자는 최수민이다.", "계약서")) is None


def test_already_uses_purchase_time_instead_of_later_printing():
    fact = "배송사가 대체편을 제안했을 때 고객은 이미 표를 산 상태였다."
    left = "1월 2일 오후 세 시 반에 제안했습니다."
    good = pair(left, "오늘 15시 20분에 결제를 마쳤고, 16시 20분에 표를 받았습니다.")
    bad = pair(left, "오늘 15시 45분에 결제를 마쳤고, 16시 20분에 표를 받았습니다.")
    assert event_order(fact, good) is True
    assert event_order(fact, good[::-1]) is True
    assert event_order(fact, bad) is False


def test_comparison_and_relative_offsets():
    fact = "등록보다 조회가 먼저 이뤄졌다."
    assert event_order(fact, pair("1월 3일에 등록했다.", "1월 2일에 조회했다.")) is True
    assert event_order(fact, pair("1월 3일에 등록했다.", "1월 2일 이틀 뒤 조회했다.")) is None


def test_name_bridge_excludes_titles_metadata_and_near_names():
    from .services.link_combination_order import shared_name

    assert shared_name(pair("이정화가 접수했다.", "이정화 씨의 서명입니다."))
    assert not shared_name(pair("이정화가 접수했다.", "이정희 씨의 서명입니다."))
    assert not shared_name(pair("담당자가 전달했다.", "담당자는 접수했다."))
    assert not shared_name(pair("김서우가 접수했다.", "접수 완료."))
    assert named_roles("선장이 선착장 관리인의 가족이다.", pair("선장은 한지수였다.", "한지수 씨는 누나다.")) is True


def test_midnight_and_bounds_use_event_times_in_either_record_order():
    fact = "경보가 울리고 나서 전원을 연결했다."
    left = "1월 1일 밤 11시 55분 경보가 울렸다."
    for right, expected in (("오늘 새벽 1시", True), ("1월 1일 23:54", False)):
        rows = pair(left, f"{right} 전원을 연결했다.")
        assert event_order(fact, rows) is expected
        assert event_order(fact, rows[::-1]) is expected

    fact = "작업이 끝나기 전에 장비가 도착했다."
    left = "1월 2일 늦어도 오후 3시에는 끝났으며 오후 2시까지 계속 진행 중이었다."
    for when, expected in (("2일 14:30", False), ("2일 13:30", None), ("2월 2일 14:30", None)):
        rows = pair(left, f"{when} 장비가 도착했다.")
        assert event_order(fact, rows) is expected
        assert event_order(fact, rows[::-1]) is expected


def test_title_is_tied_to_actor_and_not_just_another_person_in_roster():
    from .services.link_combination_order import role_actor

    fact = "위원장이 자료를 제출했다."
    roster = "위원장 문하늘과 대표자 이서준이 참석했다."
    for name, expected in (("문하늘", True), ("이서준", False)):
        rows = pair(roster, f"자료를 제출한 사람은 {name}입니다.")
        assert role_actor(fact, rows) is expected
        assert role_actor(fact, rows[::-1]) is expected
    assert role_actor(fact, pair(roster, "자료를 검토한 사람은 이서준입니다.")) is None
    assert role_actor(fact, pair(roster, "대신 제출한 사람은 이서준입니다.")) is None


def test_explicit_event_pairs_require_the_correct_direction():
    from .services.link_combination_order import event_order

    rows = [("갑", None, "2025-04-30에 현장을 조사했다."), ("을", None, "2025-05-01에 비용을 제시했다.")]
    for pair in (rows, rows[::-1]):
        assert event_order("비용 제시 시점은 현장 조사 전이었다.", pair) is False
        assert event_order("현장 조사부터 비용 제시까지 24시간 걸렸다.", pair) is True


@pytest.mark.parametrize(("log", "conflict"), [
    ("2024년 8월 5일에 접수했고 8월 9일에 작업을 마쳤다.", False),
    ("2024년 8월 5일에 접수했고 8월 10일에 작업을 마쳤다.", True),
    ("2024년 8월 9일에 작업을 마치고 8월 12일에 인도했다.", False),
    ("작업을 마쳤다. 2024년 8월 7일에 인도했다.", True),
    ("2024년 8월 6일에 완료하고 8월 8일에 재작업도 완료했다.", True),
])
def test_completion_deadline_uses_the_action_date_in_either_order(log, conflict):
    from .services.link_combination_order import time_conflict

    rule = "서비스 보증은 2024년 8월 9일까지입니다."
    for rows in ([rule, log], [log, rule]):
        assert time_conflict("보증 기간 내에 작업을 마쳤다.", rows) is conflict


@pytest.mark.parametrize(("time", "conflict"), [
    ("오후 1시 10분", False),
    ("오후 1시 20분", True),
    ("오후 1시 21분", True),
    ("1시 10분", True),
    ("오후 1시 10분쯤", True),
])
def test_rank_checks_the_actor_of_the_specific_action(time, conflict):
    from .services.link_combination_order import time_conflict

    fact = "먼저 도착한 팀이 현수막을 걸었다."
    times = f"북쪽 팀은 {time}에, 남쪽 팀은 같은 날 오후 1시 20분에 도착했다."
    work = "현수막은 북쪽 팀이 걸었다. 남쪽 팀은 짐을 옮겼다."
    assert time_conflict(fact, [times, work]) is conflict
    assert time_conflict(fact, [work, times]) is conflict
    assert time_conflict(fact, [times, work.replace("북쪽", "남쪽과 북쪽")])


def test_superlative_with_three_candidate_times_is_withheld():
    from .services.link_combination_order import time_conflict

    rows = ["오전 11시 40분에 청팀, 낮 12시 55분에 홍팀, 오후 1시에 백팀이 끝냈다.", "홍팀만 조명을 썼다."]
    assert time_conflict("가장 늦게 끝낸 팀은 조명을 썼다.", rows)
    assert time_conflict("제일 먼저 끝낸 팀은 조명을 썼다.", rows[::-1])
    assert not time_conflict("홍팀은 조명을 썼다.", rows)
