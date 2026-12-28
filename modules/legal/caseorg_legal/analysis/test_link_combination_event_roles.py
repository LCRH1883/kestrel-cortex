"""The duty bearer and the party supplying the trigger can be different."""

import pytest

from .services import link_combination_events as events
from .services.link_combination_event_roles import organisation_conflict, owner

RULE = "하늘 기록원은 승인일을 하루째로 세어 토요일과 일요일을 포함한 3일 이내에 사본을 발송해야 한다."
CLAIM = "하늘 기록원은 사본을 제때 발송했다."
LOG = "2024년 3월 1일에 승인이 났다. 2024년 3월 3일에 하늘 기록원이 사본을 보냈다."


def yes(*args):
    return {"Y": -1, "N": -3}


@pytest.mark.parametrize("other", ["하늘 홍보실", "바다 기록원", "하늘 기록원 동부지점"])
@pytest.mark.parametrize("position", [0, 1, 2])
def test_responsible_organisation_mismatch(other, position):
    texts = [CLAIM, RULE, LOG]
    texts[position] = texts[position].replace("하늘 기록원", other)

    def forbidden(*args):
        pytest.fail("Conflicting organisations should stop before scoring")

    assert events.assess(texts[0], texts[1:], forbidden).outcome == "organisation_mismatch"


def test_roles_and_spacing():
    assert owner("하늘 기록원은 승인팀이 승인한") == "하늘기록원"
    assert owner("하늘 기록원에게 사본을 보냈다.") == ""
    assert not organisation_conflict(CLAIM, "하늘기록원은 심사팀이 승인한", "하늘 기록원이 심사팀에 발송했다")
    assert not organisation_conflict(CLAIM, "심사팀이 승인한", "하늘 기록원이 발송했다")
    assert not organisation_conflict(CLAIM, "하늘 기록원은 접수한", "사본은 하늘 기록원이 발송했다")


@pytest.mark.parametrize("texts", [(RULE, LOG), (LOG, RULE)])
def test_scoped_trigger_review(texts):
    calls = []

    def score(messages, answers):
        calls.append(messages[-1]["content"])
        return {"Y": -3, "N": -1} if len(calls) == 1 else yes()

    result = events.assess(CLAIM, texts, score)
    assert result.outcome == "supported"
    assert result.events.trigger.excerpt(texts).strip() == "하늘 기록원은 승인"
    assert len(calls) == 4 and "승인" in calls[-1]
    assert all(word not in calls[-1] for word in ("기록원", "발송", "토요일", "2024", "3일"))
    assert events.assess(CLAIM, (RULE, LOG.replace("3월 3일", "3월 4일")), yes).outcome == "contradiction"


@pytest.mark.parametrize("phrase", ["승인 신청을 냈다", "승인을 요청했다", "승인이 보류됐다", "승인이 거부됐다"])
def test_request_cannot_establish_approval(phrase):
    assert events.assess(CLAIM, (RULE, LOG.replace("승인이 났다", phrase)), yes).outcome == "trigger_stage"


def test_unknown_or_negative_second_reading_cannot_pass():
    for check in ({}, {"N": -1, "Y": -1}, {"Y": -2, "N": -1}):
        scores = iter([{"Y": -2, "N": -1}, yes(), yes(), check])
        result = events.assess(CLAIM, (RULE, LOG), lambda *_: next(scores))
        assert result.outcome == "uncertain_trigger"


def test_no_second_chance_for_missing_trigger_or_weak_action():
    for log, scores in [
        (LOG.replace("승인이 났다", "심사를 시작했다"), [0, 1, 1]),
        (LOG, [0, 0, 1]),
        (LOG.replace("승인이 났다", "승인 검토를 시작했다"), [0, 1, 1]),
    ]:
        margins = iter(scores)
        result = events.assess(CLAIM, (RULE, log), lambda *_: {"Y": next(margins), "N": 0})
        assert result.outcome.startswith("uncertain")


def test_weekend_does_not_supply_start_convention():
    assert events.extract((RULE.replace("일을 하루째로 세어", ""), LOG)) is None


def test_topic_after_duration_and_unfamiliar_organisation():
    rule = "승인 다음 날부터 주말을 포함한 3일 이내에 다온중학교 진로부는 사본을 발송해야 한다."
    log = "2024년 3월 1일 승인이 났다. 2024년 3월 3일 사본을 발송했다."
    fact = "다온중학교 진로부는 사본을 제때 발송했다."
    assert events.assess(fact, (rule, log), yes).outcome == "supported"
    assert events.assess(fact, (rule.replace("진로부", "연구부"), log), yes).outcome == "organisation_mismatch"
    assert organisation_conflict("다온정밀은 발송했다", "다온정공은 승인", "발송했다")
    assert not organisation_conflict("다온정밀은 발송했다", "지원팀이 승인한", "발송했다", "다온정밀은 발송해야 한다")


def test_elapsed_days_cannot_come_from_inside_a_name():
    fact = "하루상점은 기한을 넘겼다."
    rule = RULE.replace("하늘 기록원", "하루상점")
    log = LOG.replace("하늘 기록원이", "하루상점이").replace("3월 3일", "3월 6일")
    assert events.assess(fact, (rule, log), yes).outcome == "supported"
    assert events.assess(fact.replace("넘겼다", "하루 넘겼다"), (rule, log), yes).outcome == "contradiction"


def test_passive_trigger_requires_matching_object_and_completed_stage():
    rule = "지원팀은 휴학을 승인한 날의 다음 날부터 주말을 포함한 3일 이내에 사본을 발송해야 한다."
    claim = "지원팀은 제때 사본을 발송했다."
    log = "2024년 3월 1일 휴학이 승인됐다. 2024년 3월 3일 사본을 발송했다."

    def assess(text):
        replies = iter([-1, 1, 1, 1])
        return events.assess(claim, (rule, text), lambda *_: {"Y": next(replies), "N": 0}).outcome

    assert assess(log) == "supported"
    assert assess(log.replace("휴학", "복학")) == "uncertain_trigger"
    assert assess(log.replace("승인됐다", "신청됐다")) == "uncertain_trigger"


def test_possessive_claim_cannot_substitute_a_department():
    assert organisation_conflict("다온산업의 발송은 늦었다", "다온산업 설계실은 승인", "다온산업은 발송했다")
    assert not organisation_conflict("다온산업의 발송은 늦었다", "다온산업은 승인", "다온산업은 발송했다")


def test_omitted_performer_with_different_organisation_is_uncertain():
    assert organisation_conflict("공연팀은 발송했다", "공연팀은 접수", "발송했다", start="편집팀이 접수했다")
    assert not organisation_conflict("공연팀은 발송했다", "공연팀은 심사 결과를 받은", "발송했다",
                                     start="심사 결과가 도착했다")


def test_action_noun_is_distinct_from_object():
    assert not events._different_object("보고서 제출을 마쳤다", "보고서 제출을 마쳐야 한다", "보고서를 냈다")
    assert events._different_object("보고서 제출을 마쳤다", "보고서 제출을 마쳐야 한다", "신청서를 냈다")
