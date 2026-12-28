"""Paraphrases must refer to the same completed duty."""

import pytest

from .test_link_combination_trigger import check


@pytest.mark.parametrize("item, action, wording", [
    ("신청서를", "제출", "냈다"),
    ("회비를", "납부", "냈다"),
    ("결과를", "전달", "건넸다"),
    ("안내문을", "배포", "나눠 줬다"),
    ("장비를", "반납", "돌려주었다"),
    ("공문을", "발송", "우편으로 보냈다"),
    ("부품을", "교체", "갈아 끼웠다"),
    ("기록을", "삭제", "지웠다"),
])
def test_paraphrased_performance_keeps_the_original_cutoff(item, action, wording):
    rule = f"승인 다음 날부터 달력 기준 3일 안에 {item} {action}해야 한다."
    fact = f"{item} 제때 {action}했다."
    log = f"2026년 3월 1일 승인. 2026년 3월 4일 {item} {wording}."
    result = check(rule, log, fact)
    assert result.matches and result.completion == "timely"
    assert not check(rule, log.replace("4일", "5일"), fact).matches
    assert not check(rule, log + f" 3월 6일 {item} {action}했다.", fact).matches


@pytest.mark.parametrize("event", [
    "신청서를 작성했다", "신청서를 낼 예정이다", "신청서에 들어갈 회비를 냈다",
    "신청서를 못 냈다", "신청서를 안 냈다", "확인서를 냈다", "신청서를 냈다가 철회했다",
])
def test_payment_preparation_and_other_forms_are_not_filing(event):
    rule = "승인 다음 날부터 주말 포함 사흘 안에 신청서를 제출해야 한다."
    log = f"2026년 3월 1일 승인. 2026년 3월 3일 {event}."
    assert not check(rule, log, "신청서를 제때 제출했다.").matches


REFERENCE = "행사 종료일을 기준일로 한다. 직원은 안내문 발송을 기준일 다음 날부터 주말 포함 사흘 안에 마쳐야 한다."
RECORD = "2026년 5월 1일 행사를 마쳤다. 2026년 5월 4일 담당자가 안내문을 보냈다."
CLAIM = "안내문을 기한 안에 발송했다."


def test_explicit_reference_day_binds_to_the_named_event_in_either_order():
    result = check(REFERENCE, RECORD, CLAIM)
    assert result.matches and result.completion == "timely"
    assert "2026-05-04" in result.detail
    assert check(REFERENCE, " ".join(RECORD.split(". ")[::-1]), CLAIM).matches
    assert not check(REFERENCE, RECORD.replace("4일", "5일"), CLAIM).matches
    assert check(REFERENCE, RECORD.replace("4일", "5일"), "안내문을 늦게 발송했다.").matches


@pytest.mark.parametrize("change", ["안내문을 작성했다", "안내문을 보낼 예정이다", "발송을 시작했다", "행사를 마쳤다"])
def test_no_inference_from_date_order_alone(change):
    result = check(REFERENCE, RECORD.replace("안내문을 보냈다", change), CLAIM)
    assert not result or not result.matches


def test_reference_day_preserves_channel_and_group():
    rule = REFERENCE.replace("안내문 발송", "공식 홈페이지에 안내문 게시")
    log = RECORD.replace("담당자가 안내문을 보냈다", "파랑 팀이 공식 누리집에 안내문을 올렸다")
    claim = "파랑 팀이 안내문을 제때 게시했다."
    assert check(rule, log, claim).matches
    assert not check(rule, log.replace("공식 누리집", "내부 게시판"), claim).matches
    assert not check(rule, log.replace("파랑", "초록"), claim).matches
