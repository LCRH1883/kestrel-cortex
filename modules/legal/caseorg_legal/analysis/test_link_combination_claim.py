"""Claim comparisons must preserve actor, action, timing and unsupported details."""

import pytest

from .services import link_combination_claim as claims
from .services import link_combination_events as events

RULE = "가람센터는 신청을 접수한 다음 날부터 주말을 포함해 3일 이내에 명단을 제출해야 한다."
LOG = "가람센터는 2025년 1월 30일에 신청을 접수했다. 2025년 2월 2일에는 명단을 제출했다."
FACT = "가람센터는 기한 내에 명단을 제출했다."


def yes(*args):
    return {"Y": -1, "N": -3}


@pytest.mark.parametrize("suffix", ["에", "에는", "에도"])
def test_subject_comes_from_log_and_citation_stays_exact(suffix):
    texts = (RULE, LOG.replace("에는", suffix))
    prompts = []

    def score(messages, answers):
        prompts.append(messages[-1]["content"])
        return yes()

    decision = events.assess(FACT, texts, score)
    assert decision.outcome == "supported"
    assert len(prompts) == 3
    assert all("실제 기록: 가람센터는 명단을 제출했다." in p for p in prompts[1:])
    assert all("2025" not in p and "기한" not in p for p in prompts)
    assert decision.events.done.excerpt(texts) == texts[1].split(". ")[1]


@pytest.mark.parametrize(("start", "done"), [
    ("다른센터는 신청을 접수했다.", "명단을 제출했다."),
    ("신청이 접수됐다.", "명단을 제출했다."),
    ("가람센터는 다른센터가 접수했다고 했다.", "명단을 제출했다."),
    ("가람센터는 신청을 접수했다.", "다른센터가 명단을 제출했다."),
    ("가람센터는 신청을 접수했다.", "명단을 제출할 예정이다."),
])
def test_do_not_invent_a_performer(start, done):
    assert claims.completion_text(FACT, RULE, start, done) == done


@pytest.mark.parametrize("detail", ["직접", "팩스로", "두 부", "3부", "일부", "원본", "담당자에게"])
def test_extra_claim_cannot_come_from_duty(detail):
    fact = FACT.replace("명단을", detail + " 명단을")
    rule = RULE.replace("명단을", detail + " 명단을")
    assert events.assess(fact, (rule, LOG), yes).outcome == "missing_detail"


def test_shared_details_and_different_recipients():
    assert not claims.unsupported_detail("센터가 전자우편으로 보냈다", "센터가 이메일로 보냈다")
    assert not claims.unsupported_detail("시청에게 보냈다", "시청에 보냈다")
    assert claims.unsupported_detail("시청에게 보냈다", "동시청에게 보냈다")


@pytest.mark.parametrize("phrase", ["기한이 지난 뒤에야", "기한을 넘겨", "기한이 지나서야"])
def test_late_phrase_is_removed_only_from_model_question(phrase):
    prompts = []

    def score(messages, answers):
        prompts.append(messages[-1]["content"])
        return yes()

    fact = FACT.replace("기한 내에", phrase)
    assert events.assess(fact, (RULE, LOG), score).outcome == "contradiction"
    assert all("지난 뒤" not in p and "기한" not in p for p in prompts)
    assert events.assess(fact, (RULE, LOG.replace("2월 2일", "2월 3일")), yes).outcome == "supported"


def test_claim_review_cannot_rescue_wrong_actor_object_or_uncertain_scores():
    def forbidden(*_):
        pytest.fail("Should not request another reading")

    text = "가람센터는 명단을 제출했다."
    for fact in ("다른센터는 명단을 냈다.", "가람센터는 초안을 냈다.", "가람센터는 명단을 직접 냈다."):
        assert claims.claim_review(fact, text, forbidden) is None
    for extra in ({}, {"Y": -1, "N": -1}, {"Y": float("nan"), "N": 0}):
        replies = iter((yes(), yes(), {"Y": -2, "N": -1}, extra))
        assert events.assess(FACT, (RULE, LOG), lambda *_: next(replies)).outcome == "uncertain_claim"
    for first in ((-1, 1, -1), (1, -1, -1)):
        scores = iter(first)
        assert events.assess(FACT, (RULE, LOG), lambda *_: {"Y": next(scores), "N": 0}).outcome != "supported"


def test_positive_review_still_requires_correct_calendar():
    def check(fact):
        scores = iter((1, 1, -1, 1))
        return events.assess(fact, (RULE, LOG), lambda *_: {"Y": next(scores), "N": 0}).outcome

    assert check(FACT) == "supported"
    assert check(FACT.replace("기한 내에", "늦게")) == "contradiction"


@pytest.mark.parametrize("extra", ["세 점을", "두 차례", "홈페이지에", "외부에", "크기별로", "출입구에"])
def test_added_information_is_not_in_the_record(extra):
    fact = FACT.replace("제출했다", extra + " 제출했다")
    assert events.assess(fact, (RULE, LOG), yes).outcome == "missing_detail"


def test_recipient_aliases_and_number():
    assert not claims.unsupported_detail("작가들에게 보냈다", "저자에게 보냈다")
    assert not claims.unsupported_detail("학생들에게 보냈다", "학생에게 보냈다")
    assert claims.unsupported_detail("학생들에게 보냈다", "교사에게 보냈다")
    assert claims.unsupported_detail("승인을 통보했다", "승인 여부를 통보했다")


def test_article_and_action_survive_deadline_masking():
    assert "제출" in events._action_claim("회사는 신청서 제출 기한을 넘겼다.")
    assert "발급" in events._action_claim("회사는 증명서 발급 기한을 지켰다.")
    for phrase in ("기한 준수", "늦지 않았다"):
        assert events.assess("가람센터의 명단 제출은 " + phrase, (RULE, LOG), yes).outcome == "supported"
        late = LOG.replace("2월 2일", "2월 4일")
        assert events.assess("가람센터의 명단 제출은 " + phrase, (RULE, late), yes).outcome == "contradiction"


@pytest.mark.parametrize(("claim", "done"), [
    ("수수료와 이자를 돌려줬다.", "환급금을 입금했다."),
    ("원장과 거래 명세서에 이름을 올렸다.", "원장에 이름을 등록했다."),
    ("수정 전자 계산서를 발급했다.", "전자 계산서를 발급했다."),
    ("작업 동영상을 보냈다.", "작업 사진을 전송했다."),
    ("현금 15만원을 지급했다.", "현금 5만원을 지급했다."),
])
def test_details_require_completion_evidence(claim, done):
    assert claims.unsupported_detail(claim, done)
    assert not claims.unsupported_detail(claim, claim)


@pytest.mark.parametrize(("claim", "done"), [
    ("채움사진관은 원본을 보냈다.", "원본을 전송했다."),
    ("마루영상 제작팀은 편집본을 납품했다.", "편집본을 납품했다."),
    ("기록 정정 기한을 넘겼다.", "기록을 바로잡았다."),
    ("작업 동영상을 보냈다.", "작업 비디오를 전송했다."),
])
def test_detail_checks_allow_paraphrases(claim, done):
    assert not claims.unsupported_detail(claim, done)


@pytest.mark.parametrize(("claim", "duty", "record"), [
    ("보증금 500만 원 반환", "보증금 반환", "보증금 반환"),
    ("최종 보고서를 제출했다", "보고서 제출", "보고서 제출"),
    ("주간 강좌 이수증을 발급했다", "이수증 발급", "이수증 발급"),
    ("계약서를 회의실에서 전달했다", "계약서 전달", "계약서 전달"),
    ("장비를 반환했다", "신입생에게 장비를 반환해야 한다", "장비 반환"),
    ("주문서를 보냈다", "단체 주문에 한해 주문서를 보내야 한다", "주문서 발송"),
])
def test_short_log_requires_qualifiers(claim, duty, record):
    assert claims.unsupported_detail(claim, record) or claims.missing_log_detail(claim, duty, record)


def test_unproven_recipient_blocks_short_log_before_scoring():
    log = "2025년 1월 30일 신청 접수; 2025년 2월 2일 명단 제출."
    rule = RULE.replace("명단을", "선생님에게 명단을")
    decision = events.assess(FACT, (rule, log), lambda *_: pytest.fail("recipient missing"))
    assert decision.outcome == "missing_detail"
    assert events.assess(FACT, (RULE, log), yes).outcome == "supported"


def test_log_heading_supplies_context_but_cannot_prove_extra_channel():
    rule = "해솔도서관 규정에 따르면 신청 접수 다음 날부터 주말을 포함해 3일 이내에 명단을 제출해야 한다."
    fact = "해솔도서관에서 기한 내에 명단을 제출했다."
    for log in (
        "[해솔도서관 업무 일지] 2025년 1월 30일 신청 접수 / 2025년 2월 2일 명단 제출 완료.",
        "해솔도서관에서 2025년 2월 2일에 명단을 제출했다. 신청 접수일은 2025년 1월 30일이다.",
    ):
        assert events.assess(fact, (rule, log), yes).outcome == "supported"
        for detail in ("외부 포털에", "공유 링크로", "체육회에"):
            changed = fact.replace("명단을", detail + " 명단을")
            assert events.assess(changed, (rule, log), yes).outcome == "missing_detail"
