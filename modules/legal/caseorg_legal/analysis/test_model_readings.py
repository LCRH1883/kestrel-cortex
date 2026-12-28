"""A malformed model reply must never supply a confidence margin or pick evidence by accident."""

import pytest

from .services import link_ai_direction as direction
from .services import link_ai_direction_written as written
from .services import link_combination_question as question
from .services import statement_ai_question as comparison
from .test_link_ai_direction import FACT, KNOWN, NOT_MACHINE, PASSAGE, FakeModel, agreeing, said
from .test_link_combination_reading import SURE, FakeModel as Combination


@pytest.mark.parametrize("bad", [
    "Gap: none\nGap: different person\nNeeded: 1, 2\nAnswer:",
    "Gap: missing\nGap: none\nNeeded: 1,2\nAnswer:",
    "Gap: none\nNeeded: 1, 2\nNeeded: 3,4\nAnswer:",
    "Gap: none\nNeeded: 1,2\nAnswer: N",
    "Gap: none\nNeeded: 1,2\nAnswer:\nAnswer:",
    "Gap: none\nNeeded: 1,2\nOther: conflict\nAnswer:",
    "Gap: \nNeeded: 1,2\nAnswer:",
    "Gap: none\nNeeded: 1,2", None, [],
])
def test_a_reading_requires_one_complete_unambiguous_decision(bad):
    assert question.understood(bad, SURE) is None


@pytest.mark.parametrize("selection", ["-1, 2", "1, 1, 2", "1.2", "0,1,2", "1 or 2", "exclude 2, 1", "1; maybe 2",
                                       "1, 2?", "1-2", "1, " + "9" * 5000])
def test_needed_is_a_list_of_positive_passage_numbers(selection):
    assert question.understood(f"Gap: none\nNeeded: {selection}\nAnswer:", SURE) is None


@pytest.mark.parametrize("scores", [
    {"Y": 8}, {"Y": 8, "N": 0, "X": 0}, {"Y": True, "N": -9}, {"Y": "8", "N": 0},
    {"Y": float("inf"), "N": 0}, {"Y": 8, "N": float("nan")}, {"N": 0, "Y": 10**5000}, [],
])
def test_invalid_short_votes_cannot_clear_the_instruction_check_or_the_passage_checks(scores):
    assert question.understood("Gap: none\nNeeded: 1,2\nAnswer:", scores) is None
    answer = direction.ask_model(FACT, PASSAGE, **KNOWN, choose=FakeModel(said(), said(), scores), write=agreeing())
    assert answer.direction is None
    reader = Combination(("1, 3", "none"), ("1, 2", "none"))
    reader.choose = lambda *args: scores
    assert reader.read() == ()


@pytest.mark.parametrize("bad", [None, "x", True, float("inf"), float("nan")])
def test_a_broken_direction_or_statement_vote_abstains(bad):
    model = FakeModel({**said(), "C": bad}, said(), NOT_MACHINE)
    assert direction.ask_model(FACT, PASSAGE, **KNOWN, choose=model, write=agreeing()).direction is None
    assert comparison.verdict([{"A": 8, "N": 0, "C": bad}] * 2) == ("not_settled", 0.0)


def test_one_named_gap_allowed_in_korean_cannot_excuse_malformed_comparisons():
    for malformed in ["Gap: none\nGap: order differs\nAnswer:", "Fact: first\nAnswer:", "Gap:\nAnswer:", None]:
        answers = iter([(malformed, said()), ("Gap: none\nAnswer:", said())])
        assert not written.agrees("supports", FACT, PASSAGE, write=lambda *a, **k: next(answers), gaps=1, **KNOWN)


def test_confirmed_korean_or_english_lists_can_use_ordinary_separators():
    for selection in ["1, 2", "2 and 1", "1 및 2", "1、2", "1, and 2"]:
        found = question.understood(f"Gap: None.\r\nNeeded: {selection}\r\nAnswer:", SURE)
        assert found and found.needed == (0, 1) and found.shows
