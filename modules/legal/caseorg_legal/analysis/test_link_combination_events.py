"""Safety checks for the offline Korean reader comparison."""

from dataclasses import replace

import pytest

from .services import link_combination_events as events

RULE = "공방은 원판을 받은 다음 날부터 주말을 포함해 3일 이내에 시안을 보내야 한다."
LOG = "2024년 2월 28일 공방이 원판을 받았다. 2024년 3월 2일 공방은 시안을 발송했다."
CLAIM = "공방은 기한 안에 시안을 보냈다."


def yes(messages, answers):
    return {"Y": -1, "N": -2}


@pytest.mark.parametrize("texts", [(RULE, LOG), (LOG, RULE)])
def test_events_before_clock(texts, monkeypatch):
    prompts = []
    original = events._period

    def clock(*args):
        assert len(prompts) == 3
        return original(*args)

    def judge(messages, answers):
        paragraph = messages[-1]["content"]
        assert all(word not in paragraph for word in ("2024", "다음 날", "기한", "3일"))
        prompts.append(paragraph)
        return yes(messages, answers)

    monkeypatch.setattr(events, "_period", clock)
    result = events.assess(CLAIM, texts, judge)
    assert result.outcome == "supported"
    condition, duty, start, done = result.events.excerpts(texts)
    assert "원판" in condition and "시안" in duty
    assert start + done == LOG
    assert "시안" not in prompts[0] and "원판" not in prompts[1]


@pytest.mark.parametrize("bad", [{}, {"Y": 1}, {"Y": float("nan"), "N": 0}, {"Y": 2, "N": 2}])
def test_uncertain_never_calculates(bad, monkeypatch):
    monkeypatch.setattr(events, "_period", lambda *_: pytest.fail("premature date calculation"))
    result = events.assess(CLAIM, (RULE, LOG), lambda *_: bad)
    assert result.outcome in ("invalid_scores", "uncertain_trigger")


@pytest.mark.parametrize("log", [
    LOG.replace("28일", "30일"), LOG.replace("2024년 ", ""), LOG + " 2024년 3월 5일 보완했다.",
    LOG.replace("2024년 3월 2일", "2024년 2월 27일"), LOG.replace(". ", " "),
])
def test_ambiguous_layout(log):
    assert events.extract((RULE, log)) is None


def test_wrong_ranges():
    texts = (RULE, LOG)
    auto = events.extract(texts)
    for span in (auto.start, events.Span(1, -1, 10), events.Span(1, 2, 900), auto.duty):
        with pytest.raises(ValueError):
            events.anchored(texts, replace(auto, done=span))


def test_calendar():
    texts = (RULE, LOG)
    assert events.assess("공방은 시안을 하루 늦게 보냈다.", texts, yes).outcome == "contradiction"
    inclusive = RULE.replace("다음 날", "당일")
    assert events.assess("공방은 시안을 하루 늦게 보냈다.", (inclusive, LOG), yes).outcome == "supported"
    assert events.assess("공방은 시안을 이틀 늦게 보냈다.", (inclusive, LOG), yes).outcome == "contradiction"
    assert events.assess(CLAIM, (RULE.replace("주말을 포함해 ", ""), LOG), yes).outcome == "unknown_time"
    assert events.assess(CLAIM, (RULE, LOG.replace("발송했다", "발송할 예정이다")), yes).outcome == "incomplete"


@pytest.mark.parametrize(("counting", "outcome"), [
    ("날과 주말을 포함해", "contradiction"),
    ("당일과 주말을 모두 포함해", "contradiction"),
    ("다음 날과 주말을 포함해", "supported"),
    ("이튿날 및 주말을 포함해", "supported"),
    ("다음 날부터 주말에도 일수를 세어", "supported"),
    ("날과 주말을 포함하지 않고", "unknown_time"),
    ("당일과 주말을 포함하되 다음 날부터", "unknown_time"),
])
def test_joint_counting_retains_original_sources(counting, outcome):
    rule = RULE.replace("다음 날부터 주말을 포함해", counting)
    texts = (rule, LOG)
    result = events.assess(CLAIM, texts, yes)
    assert result.outcome == outcome
    trigger, duty, start, done = result.events.excerpts(texts)
    assert rule.startswith(trigger) and rule.endswith(duty)
    assert start + done == LOG


def test_cancelled_service_is_distinct_from_cancelled_refund():
    rule = "학원은 수업 취소 신청을 접수한 다음 날부터 주말을 포함해 3일 이내에 수강료를 돌려줘야 한다."
    log = "2024년 2월 28일 학원이 수업 취소 신청을 접수했다. 2024년 3월 2일 학원은 수강료를 환불했다."
    claim = "학원은 제때 수강료를 환불했다."
    assert events.assess(claim, (rule, log), yes).outcome == "supported"
    for bad in (log.replace("환불했다", "환불하려다 취소했다"), log.replace("접수했다", "접수할 예정이다")):
        assert events.assess(claim, (rule, bad), yes).outcome == "incomplete"


def test_handover_does_not_mean_late():
    assert events.assess("공방은 시안을 제때 넘겼다.", (RULE, LOG), yes).outcome == "supported"
    assert events.assess("공방은 기한을 넘겼다.", (RULE, LOG), yes).outcome == "contradiction"


@pytest.mark.parametrize(("required", "observed"), [("조명", "작품"), ("작품", "조명")])
def test_different_physical_objects_block_even_confident_answers(required, observed):
    rule = RULE.replace("시안", required)
    log = LOG.replace("시안", observed)
    assert events.assess(CLAIM.replace("시안", "작품"), (rule, log), yes).outcome == "object_mismatch"


def test_alias_and_generic_reference():
    assert not events._different_object("차량을 반환했다", "자동차를 반납해야 한다", "차량을 반환했다")
    assert not events._different_object("장비를 반납했다", "해당 물품을 반환해야 한다", "장비를 반납했다")
    assert events._incomplete("제출한", "신청했다", "제출할 계획이다")
    assert not events._incomplete("제출한", "신청했다", "운영 계획서를 보냈다")


def test_action_noun_does_not_replace_the_object():
    assert not events._different_object("명단을 등록했다", "명단을 등록해야 한다", "명단 등록을 마쳤다")
    assert events._different_object("명단을 등록했다", "명단을 등록해야 한다", "사진 등록을 마쳤다")
    assert events._event_text("기록상 하역 완료일은 2025년 3월 1일이다.") == "하역 완료"
    assert "예정" in events._event_text("하역 예정일은 2025년 3월 1일이다.")
    assert "아니었다" in events._event_text("하역일은 2025년 3월 1일이 아니었다.")


@pytest.mark.parametrize("fact", [
    "공방은 시안 발송을 기한 내에 마치지 못했다.",
    "공방은 시안 발송 기한을 놓쳤다.",
    "공방은 기한이 지나서야 시안을 발송했다.",
    "공방은 시안 발송을 정해진 기한을 넘겨 이행했다.",
])
def test_late_completion_still_requires_evidence(fact):
    assert events.assess(fact, (RULE, LOG), yes).outcome == "contradiction"
    late = LOG.replace("3월 2일", "3월 3일")
    assert events.assess(fact, (RULE, late), yes).outcome == "supported"
    assert events.assess(fact, (RULE, late.replace("발송했다", "발송할 예정이다")), yes).outcome == "incomplete"


def test_weekend_and_holidays_do_not_specify_first_day():
    rule = RULE.replace("다음 날부터 주말을", "공휴일과 주말을")
    assert events.extract((rule, LOG)) is None


def test_process_plus_medium_still_needs_semantic_confirmation():
    rule = RULE.replace("시안", "편곡본")
    log = LOG.replace("시안을", "편곡 악보를")
    claim = CLAIM.replace("시안", "편곡본")
    assert events.assess(claim, (rule, log), yes).outcome == "supported"
    no = lambda *_: {"Y": -2, "N": -1}
    assert events.assess(claim, (rule, log), no).outcome.startswith("uncertain")
    assert events.assess(claim, (rule, log.replace("편곡", "작사")), yes).outcome == "object_mismatch"


@pytest.mark.parametrize("separator", ["; ", "；", " / ", ", ", "\n", "。"])
def test_compact_log_keeps_exact_offsets_and_context(separator):
    first, second = LOG.split(". ")
    log = "공방 작업 일지. " + first + separator + second
    prompts = []

    def score(messages, answers):
        prompts.append(messages[-1]["content"])
        return yes(messages, answers)

    decision = events.assess(CLAIM, (RULE, log), score)
    assert decision.outcome == "supported"
    _, _, start, done = decision.events.excerpts((RULE, log))
    assert start + done == log and done == second
    assert "공방 작업 일지" in prompts[2] and "원판" not in prompts[2]


def test_parenthesised_dates_and_context():
    log = "공방 기록 — 원판 수령(2024년 2월 28일), 시안 발송(2024년 3월 2일)."
    result = events.assess(CLAIM, (RULE, log), yes)
    assert result.outcome == "supported"
    assert result.events.done.excerpt((RULE, log)) == "시안 발송(2024년 3월 2일)."


def test_reverse_order_requires_named_event_and_preserves_sources():
    rule = RULE.replace("원판을 받은", "원판 수령")
    done = "2024년 3월 2일 공방은 시안을 발송했다. "
    start = "공방의 원판 수령일은 2024년 2월 28일이다."
    texts = (done + start, rule)
    result = events.assess(CLAIM, texts, yes)
    assert result.outcome == "supported"
    assert result.events.excerpts(texts)[2:] == (start, done)
    assert events.anchored(texts, result.events) == result.events
    for bad in ("원판 신청", "원판 미수령", "다른원판 수령"):
        assert events.extract((rule, done + start.replace("원판 수령", bad))) is None
    assert events._completion(result.events, CLAIM, "공방은 원판 수령", "공방은 원판을 받았다.", "시안을 발송했다.") == "시안을 발송했다."


def test_storage_location_is_distinct_from_deadline_exception():
    assert events.extract((RULE, LOG.replace("시안을", "별도 보관실로 시안을")))
    assert not events.extract((RULE + " 별도 기한 적용.", LOG))
    assert not events.extract((RULE, LOG.replace(". ", "; 재검토했다; ")))


@pytest.mark.parametrize("intro", [
    "다온공방 업무 지침에 따르면", "다온공방의 절차서에 따라", "다온공방 운영 규칙상",
    "다온공방 내규에 의하면", "다온공방 업무 기준에 의거하여",
])
def test_policy_source_preserved_in_reverse_order(intro):
    rule = RULE.replace("공방은 원판을 받은", intro + " 원판 수령")
    log = "2024년 3월 2일 시안을 발송했다. 원판 수령일은 2024년 2월 28일이다."
    spans = events.extract((rule, log))
    assert spans.trigger.excerpt((rule, log)).startswith(intro)
    assert spans.start.excerpt((rule, log)).startswith("원판 수령일")
    assert events.extract((rule, log.replace("원판 수령일", "수령일"))) is None
    assert events.extract((rule, log.replace("원판 수령일", "원판 발송일"))) is None


@pytest.mark.parametrize("separator", [" · ", "ㆍ", " • ", "‧", "→", "⇒", "|", "｜"])
def test_dated_list_entries_preserve_internal_punctuation(separator):
    log = LOG.replace("원판을", "원판 · 도안을").replace(". ", separator)
    texts = (RULE, log)
    spans = events.extract(texts)
    start, done = spans.excerpts(texts)[2:]
    assert start + done == log
    assert events._event_text(start).strip() == "공방이 원판 · 도안을 받았다"
    assert done.startswith("2024년 3월 2일")
    assert events.extract((RULE, log.replace(separator + "2024년", " 2024년"))) is None


def test_date_final_entries_require_two_distinct_named_events():
    log = "원판 수령 2024년 2월 28일, 시안 발송 2024년 3월 2일."
    spans = events.extract((RULE, log))
    assert spans.done.excerpt((RULE, log)) == "시안 발송 2024년 3월 2일."
    assert events.extract((RULE, log.replace("시안 발송 ", ""))) is None
    assert events.extract((RULE, log + " 이후 발송을 취소했다.")) is None


def test_calendar_note_is_counted_but_excluded_from_duty():
    rule = RULE.replace("주말을 포함해 ", "")
    texts = (rule + " 주말도 일수에 넣는다.", LOG)
    result = events.assess(CLAIM, texts, yes)
    assert result.outcome == "supported"
    assert result.events.duty.excerpt(texts).strip() == "시안을 보내야 한다."
    assert events.extract((rule + " 주말도 일수에 넣는다. 지급을 보류한다.", LOG)) is None
    assert events.extract((rule + " 주말은 제외한다.", LOG)) is None
