"""The on-device direction suggestion, with a fake model. Accuracy is measured by tests/integration/qualify_matching_sets.py."""

import math
import sys
from datetime import date
from pathlib import Path

import pytest
from django.core.exceptions import ImproperlyConfigured

from caseorg_core.ai.services import embedded, local_settings

from .services import link_ai_direction as ai
from .services import link_ai_direction_question as question
from .services import link_ai_direction_written as written
from .services.link_literal_direction import ASSERTION_RULE

FACT = "Dana Whitlock received the $3,500 deposit refund."
PASSAGE = "The $3,500 deposit refund landed in my account this morning."
KNOWN = {"writer": "Dana Whitlock", "document": "email", "on": date(2026, 5, 9)}
NOT_MACHINE, TO_MACHINE = {"Y": -6.0, "N": -0.1}, {"Y": -0.7, "N": -0.7}


def said(answer="S", sure=3.0):
    """The likelihoods the model would give when it is this sure of one answer."""
    return {letter: 0.0 if letter == answer else -sure - 0.7 for letter in question.ANSWERS}


class FakeModel:
    """Returns the prepared likelihoods in turn and remembers what it was asked."""

    def __init__(self, *results):
        self.results, self.asked = list(results), []

    def __call__(self, messages, answers):
        self.asked.append((messages, answers))
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


class FakeWriter(FakeModel):
    """Writes the prepared comparisons in turn: an answer letter and the gap it names."""

    def __call__(self, messages, answers, *, until):
        letter, gap = super().__call__(messages, answers)
        return f"Fact: a\nPassage: b\nGap: {gap}\n{until}", said(letter)


def agreeing(letter="S"):
    return FakeWriter((letter, "none"), (letter, "none"))


@pytest.fixture
def on(settings, monkeypatch):
    settings.CASEORG_AI_DIRECTION_LANGUAGES = "en,ko"
    settings.CASEORG_DOCUMENT_INTELLIGENCE_DISABLED = frozenset()
    monkeypatch.setattr(local_settings, "enabled", lambda key: key == "facts")
    monkeypatch.setattr(embedded, "available", lambda: True)
    return settings


def test_a_sure_answer_in_both_layouts_becomes_a_labelled_suggestion(on):
    model, writer = FakeModel(said(), said(), NOT_MACHINE), agreeing()
    result = ai.suggest(FACT, PASSAGE, **KNOWN, choose=model, write=writer)
    assert result == ai.DirectionSuggestion("supports", "", True, ai.AI_RULE, embedded.MODEL_ID)
    (first, letters), (second, _), (third, yes_no) = model.asked
    assert (letters, yes_no) == (("S", "C", "N"), ("Y", "N"))
    ours, theirs = first[-1]["content"], second[-1]["content"]
    assert ours.index("FACT:") < ours.index("PASSAGE") and theirs.index("PASSAGE") < theirs.index("FACT:")
    assert "written by Dana Whitlock on Saturday 2026-05-09" in ours and FACT in theirs
    assert third[-1]["content"] == PASSAGE  # The fact is left out, so it cannot colour the answer.
    assert [chat[-1]["content"] for chat, _ in writer.asked] == [ours, theirs]


def test_the_two_layouts_show_different_balanced_examples():
    shown = [question.messages(FACT, PASSAGE, writer="Dana Whitlock", layout=layout)[1:-1] for layout in question.LAYOUTS]
    assert sum(len(chat) for chat in shown) == 2 * len(question.EXAMPLES)
    for chat in shown:
        assert {message["content"] for message in chat if message["role"] == "assistant"} == set(question.ANSWERS)
    assert question.EXAMPLES[0][4] in shown[0][0]["content"] and question.EXAMPLES[1][4] in shown[1][0]["content"]


@pytest.mark.parametrize(("results", "reason"), [
    ((said("N"), said("N")), "model_unsure"),
    ((said("S"), said("C")), "model_unsure"),
    ((said("S", 0.6), said("S", 0.6)), "model_unsure"),
    ((said("S", 4.0), said("N", 4.0)), "model_unsure"),
    ((said(), said(), TO_MACHINE), "instruction"),
    ((embedded.EmbeddedInferenceError("gone"),), "model_unavailable"),
])
def test_any_doubt_gives_no_direction(on, results, reason):
    model = FakeModel(*results)
    assert ai.suggest(FACT, PASSAGE, **KNOWN, choose=model) == ai.DirectionSuggestion(None, reason)
    assert not model.results


@pytest.mark.parametrize("comparisons", [
    [("N", "none")],
    [("C", "none")],
    [("S", "a plan, not yet done")],
    [("S", "none"), ("N", "another person")],
    [("S", "none"), ("S", "only a part")],
    [embedded.EmbeddedInferenceError("gone")],
])
def test_a_written_comparison_that_disagrees_or_names_a_gap_takes_the_direction_away(on, comparisons):
    model, writer = FakeModel(said(), said(), NOT_MACHINE), FakeWriter(*comparisons)
    result = ai.suggest(FACT, PASSAGE, **KNOWN, choose=model, write=writer)
    assert result.direction is None and result.reason in {"model_unsure", "model_unavailable"}
    assert not model.results and not writer.results


def test_a_comparison_that_was_not_finished_counts_as_a_doubt():
    assert not written.agrees("supports", FACT, PASSAGE, write=lambda *args, **options: ("Fact: a", {}), **KNOWN)
    assert written.gap("Fact: a\nGap: None.\nAnswer:") == "none" and written.gap("Fact: a") is None


def test_korean_may_name_a_gap_once(on):
    for comparisons, direction in (([("S", "날짜가 다름"), ("S", "none")], "supports"), ([("S", "날짜가 다름")] * 2, None)):
        result = ai.suggest("윤하린은 합의서에 서명했다.", "합의서에 서명했습니다.", writer="윤하린",
                            choose=FakeModel(said(), said(), NOT_MACHINE), write=FakeWriter(*comparisons))
        assert result.direction == direction


def test_the_two_comparisons_show_different_examples_with_every_answer():
    chats = [written.messages(FACT, PASSAGE, layout=layout, **KNOWN)[1:-1] for layout in question.LAYOUTS]
    for chat in chats:
        assert {message["content"][-1] for message in chat if message["role"] == "assistant"} == set(question.ANSWERS)
    assert not {message["content"] for message in chats[0]} & {message["content"] for message in chats[1]}


def test_each_language_has_its_own_limit(on, monkeypatch):
    monkeypatch.setattr(ai, "SURE_ENOUGH", {"en": 2.0, "ko": 1.0})
    korean = ("윤하린은 합의서에 서명했다.", "합의서에 서명했습니다.")
    for fact, passage, direction in ((FACT, PASSAGE, None), (*korean, "supports"), (korean[0], "I signed it.", None)):
        model = FakeModel(said(sure=1.5), said(sure=1.5), NOT_MACHINE)
        assert ai.suggest(fact, passage, writer="윤하린 Dana Whitlock", choose=model,
                          write=agreeing()).direction == direction


def test_sureness_is_the_log_odds_against_all_other_answers():
    even = {"S": math.log(0.5), "C": math.log(0.25), "N": math.log(0.25)}
    assert question.sureness(even, "S") == pytest.approx(0)
    assert question.verdict([even, even]) == ("supports", pytest.approx(0))


def test_the_wording_rules_win_and_do_not_ask_the_model(on):
    model = FakeModel()
    result = ai.suggest("Dana received transfer R-1709.", "Dana did not receive transfer R-1709.", choose=model)
    assert (result.direction, result.ai_suggested, result.rule) == ("contradicts", False, ASSERTION_RULE)
    assert not model.asked


def test_it_is_off_until_a_language_is_switched_on(on):
    del on.CASEORG_AI_DIRECTION_LANGUAGES
    model = FakeModel()
    assert ai.switched_on(ai.SWITCH) == frozenset()
    assert ai.suggest(FACT, PASSAGE, **KNOWN, choose=model).reason == "off"
    on.CASEORG_AI_DIRECTION_LANGUAGES = "en"
    assert ai.enabled(FACT, PASSAGE)
    assert not ai.enabled("윤하린은 합의서에 서명했다.", "합의서에 서명했습니다.")
    assert not ai.enabled(FACT, "보증금 받았어요")  # Both languages of a mixed pair must be on.
    on.CASEORG_AI_DIRECTION_LANGUAGES = "en,fr"
    with pytest.raises(ImproperlyConfigured):
        ai.switched_on(ai.SWITCH)
    assert not model.asked


def test_the_linking_switch_and_this_machines_choice_also_stop_it(on, monkeypatch):
    on.CASEORG_DOCUMENT_INTELLIGENCE_DISABLED = {"evidence-linking"}
    assert not ai.enabled(FACT, PASSAGE)
    on.CASEORG_DOCUMENT_INTELLIGENCE_DISABLED = frozenset()
    assert ai.enabled(FACT, PASSAGE)
    monkeypatch.setattr(embedded, "available", lambda: False)
    assert not ai.enabled(FACT, PASSAGE)
    monkeypatch.setattr(embedded, "available", lambda: True)
    monkeypatch.setattr(local_settings, "enabled", lambda key: False)
    assert not ai.enabled(FACT, PASSAGE)


@pytest.mark.parametrize(("fact", "passage", "writer", "reason"), [
    ("Petra Lind paid the roofer.", "I paid the roofer this morning.", "Gus Tarrant", "person"),
    ("Nadia Osman paid the clinic.", "Statement for Samir. Paid in full.", "Harbour Dental", "person"),
    ("석지호는 정학 처분을 받았다.", "석지환 님은 정학 처분을 받았습니다.", "참나무고등학교", "person"),
    ("Petra Lind paid the roofer.", "I paid the roofer this morning.", "", "writer"),
    ("Petra Lind paid $2,200.", "I paid $220.", "Petra Lind", "amount"),
    ("김서연은 500만 원을 받았다.", "50만 원 받았어요.", "김서연", "amount"),
    ("Vector Freight lost shipment VF-2031.", "We lost shipment VF-2013.", "Vector Freight", "reference"),
    ("Vector Freight changed the lock on Unit 5.", "We changed the lock on Unit 15.", "Vector Freight", "place"),
    ("Vector Freight closed 48 Alder Street.", "We closed 84 Alder Street.", "Vector Freight", "place"),
    ("푸른관리는 502호 도어록을 바꿨다.", "1502호 도어록을 바꿨습니다.", "푸른관리", "place"),
])
def test_another_name_or_number_rules_a_passage_out_before_the_model_is_asked(on, fact, passage, writer, reason):
    model = FakeModel()
    result = ai.suggest(fact, passage, writer=writer, document="email", on=date(2026, 6, 20), choose=model)
    assert (result.direction, result.reason) == (None, reason) and not model.asked


@pytest.mark.parametrize(("fact", "passage", "writer"), [
    ("Ravi Menon was driving the van.", "Ravi was driving when we got hit. I was asleep.", "Joel Tran"),
    ("The inspector failed the electrical work.", "It did not pass inspection.", "City Inspections"),
    ("Petra Lind paid the roofer.", "Thank you for paying the roofer.", "Gus Tarrant"),
    ("Petra Lind paid $2,200.", "I paid the $2,200 and a $50 fee.", "Petra Lind"),
    ("김서연은 500만 원을 받았다.", "5,000,000원 받았습니다.", "김서연"),
    ("사고 당시 운전한 사람은 정우진이다.", "우진이 형이 운전하다가 사고 났어", "배민규"),
])
def test_ordinary_wording_about_the_same_people_and_numbers_reaches_the_model(on, fact, passage, writer):
    model = FakeModel(said(), said(), NOT_MACHINE)
    assert ai.suggest(fact, passage, writer=writer, on=date(2026, 6, 20), choose=model,
                      write=agreeing()).direction == "supports"


def test_long_or_empty_text_is_left_alone(on):
    for passage in ("", " ", "word " * 300):
        assert ai.suggest(FACT, passage, writer="Dana Whitlock", choose=FakeModel()).reason == "length"


def test_the_measurement_works_in_slices_and_states_the_switch_on_rule(tmp_path, monkeypatch):
    sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "tests" / "integration"))
    import matching_set_files as sets
    import qualify_matching_sets as runner

    pairs = [sets.Pair(f"x.{n}", "en", "dev", FACT, sets.Passage("email", "Dana Whitlock", KNOWN["on"], PASSAGE), "supports")
             for n in range(3)]
    monkeypatch.setattr(embedded, "choose", FakeModel(*[said(), said(), NOT_MACHINE] * 3))
    monkeypatch.setattr(embedded, "write_then_choose", FakeWriter(*[("S", "none")] * 6))
    answers = tmp_path / "answers.jsonl"
    rows, left = runner.ai_direction_rows(pairs, answers, -1)
    assert (rows, left) == ([], 3)
    rows, left = runner.ai_direction_rows(pairs, answers, 60)
    assert ([actual for _, actual in rows], left) == (["supports"] * 3, 0)
    assert runner.ai_direction_rows(pairs, answers, 60) == (rows, 0)  # Finished pairs are not asked again.
    assert runner.may_switch_on(sets.score_directions(rows), "en").startswith("not passed")
    good = sets.Tally(offered=150, right=150, expected=250, found=150)
    assert runner.may_switch_on({"en": good}, "en").startswith("PASSED")
    good.wrong, good.offered = 1, 151
    assert runner.may_switch_on({"en": good}, "en").startswith("not passed")


@pytest.mark.parametrize("fact, passage, reason", [
    ("느티꽃집은 견우진이 주문한 장미 대신 백합을 배달했다.", "견유진 고객님, 백합을 배달했습니다.", "person"),
    ("세입자 황보석은 6월분 월세를 제때 냈다.", "6월분 월세 보냈습니다.", "timing"),
])
def test_korean_partial_evidence_stops_before_inference(fact, passage, reason):
    result = ai.ask_model(fact, passage, writer="느티꽃집", choose=lambda *_: pytest.fail("asked model"))
    assert result.direction is None and result.reason == reason


@pytest.mark.parametrize("fact, passage, writer, reason", [
    ("Sam Vale paid the fee on time.", "I paid the fee.", "Sam Vale", "timing"),
    ("최시우는 관리비를 기한 내에 납부했다.", "관리비 냈습니다.", "최시우", "timing"),
    ("Hannah Lake received the camera.", "I received the camera.", "Hannah Park", "person"),
    ("이소영은 보증금을 돌려받았다.", "보증금을 받았습니다.", "박소영", "person"),
])
def test_partial_timing_or_name_match_is_not_enough(fact, passage, writer, reason):
    result = ai.ask_model(fact, passage, writer=writer, choose=lambda *_: pytest.fail("asked model"))
    assert result.direction is None and result.reason == reason


@pytest.mark.parametrize(("fact", "passage"), [
    ("문화센터에는 복사기가 한 대뿐이다.", "문화센터에서 가동 중인 복사기는 한 대입니다."),
    ("전시장 승강기는 두 대뿐이다.", "전시장에 현재 운행 중인 승강기는 두 대다."),
    ("The depot has only two trucks.", "Two trucks are in service at the depot."),
    ("The hotel has exactly one lift.", "The hotel has one working lift."),
    ("지민이 빌린 책 중 한 권도 연체되지 않았다.", "지민이가 빌린 소설은 전부 제때 반납했어."),
    ("모든 직원이 출석했다.", "정규직 직원은 모두 출석했다."),
    ("The clerk filed every document.", "The clerk filed all the invoices."),
    ("The library received all the books on time.", "All the novels were returned on time."),
])
def test_support_for_a_subset_does_not_cover_the_whole_claim(on, fact, passage):
    result = ai.suggest(fact, passage, writer="Office",
                        choose=FakeModel(said(), said(), NOT_MACHINE), write=agreeing())
    assert result.direction is None and result.reason == "scope"


@pytest.mark.parametrize(("fact", "passage", "answer"), [
    ("전시장 승강기는 가동 중인 것이 한 대뿐이다.", "전시장에 운행 중인 승강기는 하나다.", "S"),
    ("문화센터에는 복사기가 한 대뿐이다.", "문화센터에 복사기가 총 한 대 있고 가동 중이다.", "S"),
    ("The depot has only two working trucks.", "Only two depot trucks are in service.", "S"),
    ("The depot has only two trucks.", "Three trucks are in service at the depot.", "C"),
    ("지민이 빌린 책 중 한 권도 연체되지 않았다.", "지민이 빌린 소설 한 권은 연체됐다.", "C"),
    ("모든 직원이 출석했다.", "정규직 직원과 계약직 직원을 포함한 직원 전체가 출석했다.", "S"),
    ("The clerk filed every document.", "The clerk filed all the documents, including the invoices.", "S"),
    ("The library received all the books on time.", "One novel was returned late.", "C"),
])
def test_a_matching_scope_or_counterexample_still_gets_the_full_review(on, fact, passage, answer):
    result = ai.suggest(fact, passage, writer="Office",
                        choose=FakeModel(said(answer), said(answer), NOT_MACHINE), write=agreeing(answer))
    assert result.direction == question.ANSWERS[answer]
