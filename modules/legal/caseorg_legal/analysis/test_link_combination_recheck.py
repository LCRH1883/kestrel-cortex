"""Reconsider uncertainty or copying errors once, without accepting partial support."""

import pytest

from .services.link_combination_reading import read
from .test_link_combination_bilingual import document
from .test_link_combination_semantic import CLAIM, LOG, LOG_QUOTE, RULE, RULE_QUOTE


def assess(responses):
    calls = []

    def write(messages, answers, *, until):
        calls.append(messages)
        text, score = responses[len(calls) - 1]
        return text, {"Y": score, "N": 0}

    turns = [document(1, RULE), document(2, LOG)]
    result = read(CLAIM, turns, write=write, choose=lambda *args: {"Y": -5, "N": 0})
    return bool(result), calls


def response(body="Link: 검토", score=7, gap="none"):
    return f"{body}\nGap: {gap}\nNeeded: 1, 2\nAnswer:", score


def quoted(log=LOG_QUOTE, rule=RULE_QUOTE, score=7):
    return response(f"1: {log}\n2: {rule}\nLink: 대조", score)


ACTION = ("Compare: 같은 행동\nGap: none\nAnswer:", 7)
REVIEW = "Start: 도자기를 꺼냈다\nDone: 가장자리를 갈았다"


@pytest.mark.parametrize("retry,ok", [
    (response(REVIEW), True),
    (response(REVIEW, 4), False),
    (response(REVIEW, 7, "대상이 다름"), False),
    (response("Done: 손질"), False),
])
def test_uncertainty_requires_two_strong_readings_and_the_action_check(retry, ok):
    result, calls = assess([response(score=4), retry, quoted(), ACTION])
    assert result == ok
    assert len(calls) == (4 if ok else 2)
    assert calls[0][0] != calls[1][0]
    assert all(RULE in turn[-1]["content"] and LOG in turn[-1]["content"] for turn in calls[:2])


@pytest.mark.parametrize("first", [response(score=2), response(score=-5),
                                   response(score=4, gap="실행 불확실"), ("Answer:", 4)])
def test_negative_or_incomplete_first_decision_cannot_retry(first):
    assert not assess([first])[0]


@pytest.mark.parametrize("original", [
    quoted(RULE_QUOTE, LOG_QUOTE),
    quoted(rule="가마에서 꺼낸 ... 가장자리를 다듬는다"),
    quoted(rule="가마에서 꺼낸 가장자리를 다듬는다"),
])
def test_copying_error_requires_new_exact_excerpts(original):
    result, calls = assess([response(), original, quoted(), ACTION, ACTION])
    swapped = original == quoted(RULE_QUOTE, LOG_QUOTE)
    assert result and len(calls) == (4 if swapped else 5)
    assert calls[1][0] != calls[2][0]
    assert calls[1][-1] == calls[2][-1]


@pytest.mark.parametrize("second", [
    quoted(RULE_QUOTE, LOG_QUOTE), quoted(score=4),
    quoted(rule="가마에서 꺼낸 ... 가장자리를 다듬는다"),
    quoted("도자기를 꺼냈다"), quoted("2026년 6월 8일"),
])
def test_second_copy_cannot_repeat_error_or_skip_action(second):
    result, calls = assess([response(), quoted(RULE_QUOTE, LOG_QUOTE), second])
    assert not result and len(calls) == 3


@pytest.mark.parametrize("bad", [quoted("다른 접시를 만들었다"), quoted(RULE_QUOTE, LOG_QUOTE, 4)])
def test_invented_or_weak_excerpts_do_not_trigger_copying(bad):
    assert not assess([response(), bad])[0]


def test_explicit_omission_after_a_single_korean_subject_needs_a_verified_suffix():
    from .services.link_combination_recheck import recoverable

    source = "제작소는 주문 다음 날부터 달력 기준 3일 이내에 제품을 발송해야 한다."
    rows = [("A", None, LOG), ("B", None, source)]

    def check(fragment):
        excerpt = f"1: {LOG_QUOTE}\n2: {fragment}\nGap: none\nNeeded: 1, 2\nAnswer:"
        return recoverable(excerpt, {"Y": 8, "N": 0}, rows, 5)

    assert check("제작소는 … 제품을 발송해야 한다")
    assert not check("다른곳은 … 제품을 발송해야 한다")
    assert not check("제작소는 … 제품을 반품해야 한다")
    assert not check("제품을 발송해야 한다 … 제작소는")


def test_uncertain_first_assessment_cannot_also_retry_bad_reverse_quote():
    result, calls = assess([response(score=4), response(REVIEW), quoted(RULE_QUOTE, LOG_QUOTE)])
    assert not result and len(calls) == 3


def test_return_of_copy_requires_matching_duty():
    from .services.link_combination_semantic import conflicting_performance

    def conflict(item):
        rows = [("A", None, f"행사 종료 다음 날부터 달력 기준 3일 안에 {item}을 반환한다."),
                ("B", None, "2026년 5월 1일 행사 종료. 2026년 5월 3일 작품의 복제본을 건넸다.")]
        return conflicting_performance("제때 돌려줬다.", rows)

    assert conflict("작품")
    assert not conflict("작품 복제본")


def test_missing_words_can_hide_a_different_trigger():
    from .services.link_combination_semantic import _trigger_conflict

    rule = "행사장 해체가 끝난 다음 날부터 달력 기준 3일 이내에 물품을 반환한다."
    assert _trigger_conflict(rule, "전시가 막을 내렸다")
    assert not _trigger_conflict(rule, "전시 종료 후 설치물을 철거했다")
    clipped = quoted(rule="가마에서 꺼낸 … 가장자리를 다듬는다")
    veto = ("Compare: 시작일 다름\nGap: 사건이 다름\nAnswer:", -6)
    result, calls = assess([response(), clipped, quoted(), ACTION, veto])
    assert not result and len(calls) == 5
    assert "도자기를 꺼냈다" in calls[-1][-1]["content"]


def test_starting_inspection_is_not_completing_it_even_without_a_classified_deadline():
    from .services.link_combination_semantic import conflicting_performance

    def conflict(event):
        rows = [("A", None, "점검을 마친 날을 첫날로 세어 주말을 포함한 3일 안에 통지한다."),
                ("B", None, f"2026년 5월 1일 {event}. 2026년 5월 3일 관리자가 통지했다.")]
        return conflicting_performance("기한 마지막 날에 통지했다.", rows, trigger_only=True)

    assert conflict("안전 점검을 시작했다")
    assert not conflict("안전 점검을 마쳤다")
    assert not conflict("점검을 시작하고 점검을 완료했다")
    assert not conflict("검사를 시작했다")
