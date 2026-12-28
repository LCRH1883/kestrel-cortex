"""Different words can refer to one item, but a shared noun alone is insufficient."""

import pytest

from .services.link_combination_objects import alternatives, canonical, object_conflict
from .test_link_combination_trigger import check


@pytest.mark.parametrize("item, other, verb, done", [
    ("명단을", "명부를", "제출", "냈다"),
    ("안내문을", "안내장을", "배포", "나눠 줬다"),
    ("출입증을", "출입카드를", "반납", "돌려주었다"),
    ("복사본을", "사본을", "전달", "건넸다"),
    ("문건을", "문서를", "발송", "보냈다"),
])
def test_object_and_performance_may_both_be_paraphrased(item, other, verb, done):
    rule = f"승인 다음 날부터 달력 기준 사흘 안에 {item} {verb}해야 한다."
    log = f"2026년 4월 2일 승인. 2026년 4월 5일 {other} {done}."
    claim = f"{item} 기한 내에 {verb}했다."
    answer = check(rule, log, claim)
    assert answer.matches and answer.completion
    assert item[:-1] in answer.detail and other[:-1] in answer.detail
    assert not check(rule, log.replace("5일", "6일"), claim).matches


def test_prefixes_and_version_words_survive_normalisation():
    assert canonical("승객명부") == canonical("승객명단") != canonical("직원명단")
    assert object_conflict("승객 명단을 제출", "직원 명부를 냈다")
    assert object_conflict("원본 문서", "사본 문건")
    assert object_conflict("최종본 명단", "초안 명부")
    assert not object_conflict("확정본 명단", "최종본 명부")
    assert alternatives("안내장을 배부", "안내문을 나눠 줬다") == [("안내장", "안내문")]


@pytest.mark.parametrize("wrong", ["직원 명부를 냈다", "승객 명부를 작성했다", "승객 명부를 낼 예정이다"])
def test_similar_item_or_incomplete_action_does_not_count(wrong):
    rule = "승인 다음 날부터 달력 기준 사흘 안에 승객 명단을 제출해야 한다."
    log = f"2026년 4월 2일 승인. 2026년 4월 5일 {wrong}."
    assert not check(rule, log, "승객 명단을 기한 내에 제출했다.").matches


def test_audio_only_is_not_evidence_of_a_video_upload():
    fact = "회의 영상을 제때 올렸다."
    rule = "회의 종료 다음 날부터 달력 기준 사흘 안에 영상을 업로드한다."
    log = "2026년 4월 2일 회의 종료. 2026년 4월 4일 음성 파일만 업로드했다."
    assert not check(rule, log, fact).matches
    assert check(rule, log.replace("음성 파일만", "영상을"), fact).matches


@pytest.mark.parametrize("rule, actual, expected", [
    ("참가비를 반환한다", "등록비 환불을 완료했다", True),
    ("참가비의 반환을 승인한다", "등록비 환불을 완료했다", False),
    ("참가비를 반환한다", "등록비 환불을 승인했다", False),
    ("참가비를 반환한다", "등록비 환불을 요청했다", False),
    ("참가비를 반환한다", "등록비 환불을 완료했다. 2026년 6월 5일 환불을 취소했다", False),
])
def test_a_refund_rule_is_distinct_from_permission_or_a_request(rule, actual, expected):
    text = f"행사 취소 확정 다음 날부터 달력 기준 3일 안에 {rule}."
    log = f"2026년 6월 1일 행사 취소 확정. 2026년 6월 4일 {actual}."
    result = check(text, log, "참가비를 제때 돌려줬다.")
    assert bool(result and result.matches) == expected


def test_recipient_and_deadline_must_both_match():
    fact = "주최 측에 선수 명단을 제때 제출했다."
    rule = "선발 다음 날부터 토·일만 제외한 이틀 안에 주관처에 선수 명단을 제출한다."
    log = "2026년 4월 3일 선수 선발. 2026년 4월 7일 조직위원회에 선수 명부를 넘겼다."
    assert check(rule, log, fact).matches
    assert not check(rule.replace("주관처", "학교"), log, fact).matches
    assert not check(rule, log.replace("7일", "8일"), fact).matches


def test_paraphrase_shows_the_original_phrases_without_weakening_reverse_review():
    from .services.link_combination_reading import read
    from .test_link_combination_bilingual import document

    fact = "참가비를 제때 돌려줬다."
    rule = "취소 확정 다음 날부터 달력 기준 3일 안에 참가비를 반환한다."
    log = "2026년 6월 1일 취소 확정. 2026년 6월 4일 등록비 환불을 완료했다."
    calls = []

    def write(messages, answers, *, until):
        calls.append(messages[-1]["content"])
        return "Gap: none\nNeeded: 1, 2\nAnswer:", {"Y": 7 if len(calls) == 1 else 2, "N": 0}

    pair = [document(1, rule), document(2, log)]
    assert not read(fact, pair, write=write, choose=lambda *args: {"Y": -5, "N": 0})
    assert len(calls) == 2
    assert all("‘등록비’ / ‘환불’" in msg and "‘참가비’ / ‘반환’" in msg for msg in calls)
    assert calls[0].index(rule) < calls[0].index(log)
    assert calls[1].index(rule) > calls[1].index(log)
