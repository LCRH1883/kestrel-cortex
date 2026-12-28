"""Unsupported words, event roles and dates must not turn into links by themselves."""

import pytest

from .services.link_combination_reading import read
from .services.link_combination_semantic import candidate
from .test_link_combination_bilingual import document


RULE = "가마에서 꺼낸 다음 날부터 달력 기준 사흘 안에 그릇의 거친 가장자리를 다듬는다."
LOG = "2026년 6월 5일 도자기를 꺼냈다. 2026년 6월 8일 접시 테두리를 매끈하게 갈았다."
CLAIM = "접시의 모서리를 제때 손질했다."
RULE_QUOTE = "그릇의 거친 가장자리를 다듬는다"
LOG_QUOTE = "접시 테두리를 매끈하게 갈았다"


def compare(rule=RULE, log=LOG, fact=CLAIM):
    rows = [("A", None, rule), ("B", None, log)]
    result = candidate(fact, rows)
    assert result == candidate(fact, rows[::-1])
    return result


def test_calendar_can_disprove_but_cannot_supply_a_semantic_link():
    assert compare().semantic and compare().matches
    assert not compare(log=LOG.replace("8일", "9일")).matches
    assert compare(log=LOG.replace("8일", "9일"), fact="접시의 모서리를 늦게 손질했다.").matches
    assert compare(rule=RULE.replace("달력 기준 ", "")) is None
    assert compare(log=LOG + " 2026년 6월 9일 다시 갈았다.") is None
    assert compare(log=LOG.replace("8일", "5일")) is None
    assert compare(log=LOG.replace("갈았다", "갈 예정이다")) is None


@pytest.mark.parametrize("reverse,quote,first,second,alone,expected", [
    (False, LOG_QUOTE, 7, 7, -5, True),
    (True, LOG_QUOTE, 7, 7, -5, True),
    (False, "접시의 모서리를 손질했다", 7, 7, -5, False),
    (False, RULE_QUOTE, 7, 7, -5, False),
    (False, "도자기를 꺼냈다", 7, 7, -5, False),
    (False, "2026 년 6 월 8 일 " + LOG_QUOTE, 7, 7, -5, True),
    (False, "2026 년 6 월 9 일 " + LOG_QUOTE, 7, 7, -5, False),
    (False, "2026년 6월 8일", 7, 7, -5, False),
    (False, LOG.split(" 접시")[0], 7, 7, -5, False),
    (False, LOG_QUOTE, 4, 7, -5, False),
    (False, LOG_QUOTE, 7, 4, -5, False),
    (False, LOG_QUOTE, 7, 7, 5, False),
])
def test_only_two_strong_readings_with_verified_originals_can_suggest(reverse, quote, first, second, alone, expected):
    calls = []
    turns = [document(1, RULE), document(2, LOG)]
    if reverse:
        turns.reverse()

    def write(messages, answers, *, until):
        msg = messages[-1]["content"]
        calls.append(msg)
        if len(calls) == 3:
            assert RULE in msg and LOG_QUOTE in msg
            assert CLAIM not in msg and "2026" not in msg
            return "Compare: 같은 행동\nGap: none\nAnswer:", {"Y": 7, "N": 0}
        assert RULE in msg and LOG in msg and "2026-06-08" in msg
        a, b = (RULE_QUOTE, quote) if reverse else (quote, RULE_QUOTE)
        body = "Link: 5일 꺼내고 8일 연마" if len(calls) == 1 else f"1: {a}\n2: {b}\nLink: 접시의 가장자리를 다듬었다"
        return body + "\nGap: none\nNeeded: 1, 2\nAnswer:", {"Y": first if len(calls) == 1 else second, "N": 0}

    assert bool(read(CLAIM, turns, write=write, choose=lambda *args: {"Y": alone, "N": 0})) == expected
    if expected:
        assert len(calls) == 3
        assert (calls[0].index(LOG) < calls[0].index(RULE)) != (calls[1].index(LOG) < calls[1].index(RULE))


def test_missing_word_can_be_checked_but_duplicate_and_reversed_triggers_are_not_reopened():
    from .services.link_combination_trigger import triggered_deadline

    rule = "가마 개봉 다음 날부터 달력 기준 사흘 안에 접시를 연마해야 한다."

    def check(log):
        rows = [("A", None, rule), ("B", None, log)]
        return triggered_deadline("접시를 제때 연마했다.", rows, interpret=candidate)

    assert check(LOG).semantic
    assert check(LOG.replace("도자기를 꺼냈다", "가마 개봉")).semantic
    assert not check(LOG.replace("접시 테두리를 매끈하게 갈았다", "가마 개봉")).matches
    assert not check("2026년 6월 5일 가마 개봉. 2026년 6월 8일 가마 개봉.").matches


def test_dates_in_one_clause_cannot_be_assigned_roles_by_position():
    assert compare(log="2026년 6월 5일에서 2026년 6월 8일 사이에 손질했다.") is None


@pytest.mark.parametrize("gap,score", [("수신인 불일치", 7), ("none", -2), ("none", 0)])
def test_action_comparison_can_veto_two_positive_readings(gap, score):
    def write(messages, answers, *, until):
        msg = messages[-1]["content"]
        if "FACT:" not in msg:
            assert CLAIM not in msg and "검산" not in msg
            return f"Compare: 대조\nGap: {gap}\nAnswer:", {"Y": score, "N": 0}
        quotes = f"1: {LOG_QUOTE}\n2: {RULE_QUOTE}\n" if msg.index(LOG) < msg.index(RULE) else ""
        return quotes + "Link: 대조\nGap: none\nNeeded: 1, 2\nAnswer:", {"Y": 7, "N": 0}

    turns = [document(1, RULE), document(2, LOG)]
    assert not read(CLAIM, turns, write=write, choose=lambda *args: {"Y": -5, "N": 0})


def test_internal_review_cannot_establish_publication_even_if_model_agrees():
    from .services.link_combination_semantic import _same_action

    rows = [("A", None, "결과를 공개해야 한다."),
            ("B", None, "2026년 7월 1일 조사 종료. 2026년 7월 2일 내부 검토 자료에 결과를 실었다.")]
    assert not _same_action(rows, lambda *a, **kw: pytest.fail("explicit audience conflict"))


@pytest.mark.parametrize("gap,score,expected", [
    ("none", 7, True),
    ("단계가 다름", 7, False),
    ("none", 4, False),
])
def test_quote_spanning_both_events_requires_isolated_trigger_check(gap, score, expected):
    def write(messages, answers, *, until):
        msg = messages[-1]["content"]
        if "FACT:" in msg:
            excerpts = f"1: {LOG}\n2: {RULE_QUOTE}\n" if msg.index(LOG) < msg.index(RULE) else ""
            return excerpts + "Link: 대조\nGap: none\nNeeded: 1, 2\nAnswer:", {"Y": 7, "N": 0}
        if "실제 기록:" in msg:
            return "Compare: 일치\nGap: none\nAnswer:", {"Y": 7, "N": 0}
        assert RULE in msg and "도자기를 꺼냈다" in msg
        assert LOG_QUOTE not in msg and CLAIM not in msg and "검산" not in msg
        return f"Compare: 대조\nGap: {gap}\nAnswer:", {"Y": score, "N": 0}

    turns = [document(1, RULE), document(2, LOG)]
    assert bool(read(CLAIM, turns, write=write, choose=lambda *args: {"Y": -5, "N": 0})) == expected


@pytest.mark.parametrize("gap,second,score,retry,expected", [
    ("기간 조건 미확인", "none", 7, True, True),
    ("기간 조건 미확인", "none", 4, True, False),
    ("기한 정보 누락됨", "행위 불일치", 7, True, False),
    ("기간 조건 미확인 및 대상 불일치", "none", 7, False, False),
    ("수신인이 다름", "none", 7, False, False),
])
def test_only_missing_time_can_prompt_one_strong_action_recheck(gap, second, score, retry, expected):
    from .services.link_combination_semantic import _same_action

    calls = []

    def write(messages, answers, *, until):
        msg = messages[-1]["content"]
        calls.append(msg)
        assert RULE in msg and LOG_QUOTE in msg and CLAIM not in msg
        if len(calls) == 1:
            return f"Compare: 대조\nGap: {gap}\nAnswer:", {"Y": -7, "N": 0}
        assert msg.count(RULE_QUOTE) == 2
        return f"Compare: 대조\nGap: {second}\nAnswer:", {"Y": score, "N": 0}

    rows = [("A", None, RULE), ("B", None, LOG)]
    assert _same_action(rows, write, RULE_QUOTE, 5) == expected
    assert len(calls) == 1 + retry


@pytest.mark.parametrize("duty,record,conflict", [
    ("반품률을 발표한다", "반품 수량을 발표했다", True),
    ("원료 투입량을 발표한다", "원료 손실률을 발표했다", True),
    ("음성 파일을 제출한다", "전사본을 제출했다", True),
    ("녹취록을 제출한다", "녹음 원본을 제출했다", True),
    ("녹음 파일을 받아 녹취록을 제출한다", "녹취록을 제출했다", False),
    ("성공률을 발표한다", "성공 비율을 발표했다", False),
])
def test_explicit_direct_objects_are_compared_without_the_trigger(duty, record, conflict):
    from .services.link_combination_semantic import conflicting_performance

    rows = [("A", None, "확인 당일부터 주말 포함 3일 이내에 " + duty),
            ("B", None, "2026년 7월 1일 녹취록을 확인했다. 2026년 7월 2일 " + record)]
    assert conflicting_performance("제때 마쳤다.", rows) == conflict
    assert conflicting_performance("제때 마쳤다.", rows[::-1]) == conflict


def test_role_explicit_in_claim_and_duty_must_match_performer():
    from .services.link_combination_semantic import conflicting_performance

    def check(who):
        rows = [("A", None, "검사원은 도착 당일부터 주말 포함 3일 이내에 결과를 기록한다."),
                ("B", None, f"2026년 7월 1일 기사가 도착했다. 2026년 7월 2일 {who} 결과를 기록했다.")]
        return conflicting_performance("검사원이 제때 기록했다.", rows)

    assert check("기사가")
    assert not check("검사원이")
    assert not check("")


def test_venue_can_act_through_staff():
    from .services.link_combination_semantic import conflicting_performance

    rows = [("A", None, "공연장은 승인 당일부터 주말 포함 3일 이내에 예매를 시작한다."),
            ("B", None, "2026년 7월 1일 승인했다. 2026년 7월 2일 직원이 예매를 열었다.")]
    assert not conflicting_performance("공연장은 제때 예매를 시작했다.", rows)


@pytest.mark.parametrize("period", ["3일 이내에", "3일 이내", "3일 안에", "3일 내에"])
def test_full_rule_time_gap_rechecks_exact_duty_in_context(period):
    from .services.link_combination_semantic import _same_action

    duty = "고객에게 완성된 접시를 인도해야 한다"
    rule = f"공방은 소성한 다음 날부터 달력 기준 {period} {duty}."
    rows = [("A", None, rule), ("B", None, LOG.replace(LOG_QUOTE, "주문자에게 그릇을 건넸다"))]
    calls = []

    def write(messages, answers, *, until):
        msg = messages[-1]["content"]
        calls.append(msg)
        assert rule in msg and "주문자에게 그릇을 건넸다" in msg and "2026" not in msg
        if len(calls) == 1:
            return "Compare: 날짜 없음\nGap: 기간 조건 불명확\nAnswer:", {"Y": -7, "N": 0}
        assert f"\n의무: {duty}\n" in msg
        return "Compare: 전달했다\nGap: none\nAnswer:", {"Y": 7, "N": 0}

    assert _same_action(rows, write, rule.rstrip("."), 5)
    assert len(calls) == 2


@pytest.mark.parametrize("quote,gap,score", [
    ("3일 이내에 그릇을 반환해야 한다", "none", 7),
    ("all", "none", 4),
    ("all", "수령인 불일치", 8),
])
def test_duty_check_needs_whole_rule_and_strong_unqualified_confirmation(quote, gap, score):
    from .services.link_combination_semantic import _same_action

    rule = "소성한 다음 날부터 달력 기준 3일 이내에 그릇을 반환해야 한다."
    rows = [("A", None, rule), ("B", None, LOG)]

    def write(messages, answers, *, until):
        if "전체 규정:" in messages[-1]["content"]:
            assert quote == "all"
            return f"Compare: 대조\nGap: {gap}\nAnswer:", {"Y": score, "N": 0}
        return "Compare: 시점 미상\nGap: 기간 조건 미확인\nAnswer:", {"Y": -7, "N": 0}

    assert not _same_action(rows, write, rule if quote == "all" else quote, 5)


@pytest.mark.parametrize("clause,expected", [
    ("공방이 2026년 8월 3일에 고객에게 보냈다", "공방이 고객에게 보냈다"),
    ("2026년 8월 3일에 공방이 보냈다", "공방이 보냈다"),
    ("공방이 보낸 날은 2026년 8월 3일이다", "공방이 보낸 날은 해당일이다"),
    ("2026년 8월 3일에도 배송되지 않았다", "해당일에도 배송되지 않았다"),
])
def test_date_masking_respects_korean_particles(clause, expected):
    from .services.link_combination_semantic import _without_date

    assert _without_date(clause, "2026년 8월 3일") == expected


@pytest.mark.parametrize("actual,conflict", [
    ("수리 비용을 확정했다", True),
    ("수리 일정을 결정했다", False),
    ("수리 일정과 금액을 협의했다", False),
])
def test_date_and_price_agreements_start_different_deadlines(actual, conflict):
    from .services.link_combination_semantic import conflicting_performance

    rule = "방문 일자를 확정한 다음 날부터 주말 포함 3일 안에 비용을 확정한다."
    record = f"2026년 8월 7일 비용을 확정했다. 2026년 8월 4일 {actual}."
    rows = [("A", None, rule), ("B", None, record)]
    assert conflicting_performance("비용을 제때 정했다.", rows) == conflict


def test_date_after_subject_needs_trigger_confirmation_even_with_action_only_quote():
    from .services.link_combination_semantic import reading

    log = LOG.replace("2026년 6월 8일", "공방은 2026년 6월 8일에")
    rows = [("A", None, RULE), ("B", None, log)]
    seen = []

    def write(messages, answers, *, until):
        msg = messages[-1]["content"]
        seen.append(msg)
        if len(seen) == 1:
            return (f"1: {RULE_QUOTE}\n2: {LOG_QUOTE}\nLink: 확인\nGap: none\nNeeded: 1, 2\nAnswer:",
                    {"Y": 8, "N": 0})
        if len(seen) == 2:
            assert f"공방은 {LOG_QUOTE}" in msg
            return "Compare: 일치\nGap: none\nAnswer:", {"Y": 8, "N": 0}
        assert "도자기를 꺼냈다" in msg and LOG_QUOTE not in msg
        return "Compare: 불일치\nGap: 사건 불일치\nAnswer:", {"Y": -8, "N": 0}

    assert reading(CLAIM, rows, 1, "검산", write, 5) is None
    assert len(seen) == 3


def test_physical_return_alone_does_not_prove_notice_received():
    from .services.link_combination_semantic import _trigger_conflict

    rule = "해지 통지를 받은 다음 날부터 주말 포함 5일 안에 대금을 돌려준다."
    assert _trigger_conflict(rule, "장비를 돌려받았다")
    assert not _trigger_conflict(rule, "장비를 돌려받고 해지 통지도 받았다")
    assert not _trigger_conflict(rule, "계약 해지 안내를 수령했다")
