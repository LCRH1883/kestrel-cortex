"""The app's own date rule and figures against "They agree". Made-up statements."""

import pytest

from .services import statement_ai_answer as ai
from .services import statement_ai_checks as checks


def reason(first, second, day="2024-06-20", other="2024-06-25"):
    return checks.speaks_against_agreeing((first, "Ann", day), (second, "Bo", other))


@pytest.mark.parametrize("first, second", [
    ("The gate was fixed in May 2024.", "The gate was fixed on 9 May 2024."),
    ("The gate was fixed in May.", "The gate was fixed on 9 May."),
    ("The gate was fixed around 9 May 2024.", "The gate was fixed on 9 May 2024."),
    ("The gate was fixed on 9 May 2024.", "The gate was fixed on 11 May 2024."),
    ("문은 5월에 고쳤습니다.", "문은 5월 9일에 고쳤습니다."),
    ("문은 2024년 5월 9일에 고쳤습니다.", "문은 2024년 5월 11일에 고쳤습니다."),
])
def test_a_less_exact_or_another_date_is_never_agreement(first, second):
    assert reason(first, second) == reason(second, first) == "date"


@pytest.mark.parametrize("first, second", [
    ("The gate was fixed on 9 May 2024.", "It was 9 May 2024 when they fixed the gate."),
    ("The gate was fixed on 9 May.", "They fixed the gate on 9 May 2024."),
    ("문은 5월 9일에 고쳤습니다.", "5월 9일에 문을 고쳤어요."),
    ("The gate was fixed on 9 May 2024.", "They did fix the gate."),  # one date only
    ("The gate was fixed on 9 May 2024.", "Fixed on 9 May 2024, paid on 12 May 2024."),
    ("I came that Monday.", "Ann came that Monday."),  # which Monday is not in the quote
])
def test_the_same_date_or_no_second_date_says_nothing_against_it(first, second):
    assert reason(first, second) == reason(second, first) == ""


def test_another_amount_is_never_agreement():
    assert reason("I paid $400.", "Ann paid $450.") == "amount"
    assert reason("I paid $400.", "Ann paid $400.") == ""


def test_the_rule_wins_over_the_model_and_only_takes_agreement_away():
    first = ("The gate was fixed in May.", "Ann", "2024-06-20")
    exact, same = ("It was fixed on 9 May.", "Bo", "2024-06-25"), ("They fixed it in May.", "Bo", "2024-06-25")

    def certain(letter):
        return lambda messages, answers: {a: 0.0 if a == letter else -9.0 for a in answers}

    assert ai.ask_model(first, exact, choose=certain("A")) is None
    assert ai.ask_model(first, same, choose=certain("A")) == "agrees"
    assert ai.ask_model(first, exact, choose=certain("C")) == "conflicts"


@pytest.mark.parametrize("quote", [
    "I can't remember signing the return slip.",
    "I do not clearly recall whether Lee signed it.",
    "I have no recollection of any signature.",
    "I was not an eyewitness to the collision.",
    "We didn’t see Lee sign anything.",
    "I was unable to witness the signing.",
    "I was asleep and heard nothing.",
    "I am not sure who signed the return slip.",
    "I think Lee signed it.",
    "Lee might have signed.",
    "Did Lee sign the slip?",
    "누가 서명했는지는 기억이 잘 나지 않습니다.",
    "서명한 기억이 없습니다.",
    "계약서를 봤는지 기억이 안 납니다.",
    "누가 서명했는지 기억하지 못합니다.",
    "서명하는 장면은 직접 보지 못했습니다.",
    "저는 못 봤어요.",
    "문이 닫히는 소리를 못 들었습니다.",
    "누가 서명했는지 모르겠습니다.",
    "서명했을 수도 있습니다.",
    "서명한 것 같습니다.",
    "서명했나요？",
])
def test_uncertain_statements_cannot_support_either_suggestion(quote):
    def unexpected(*args):
        pytest.fail("The pair should be left to a person without asking the model")

    uncertain = (quote, "A", None)
    assertion = ("서명했습니다." if "서명" in quote else "Lee signed the slip.", "B", None)
    for pair in ((uncertain, assertion), (assertion, uncertain)):
        assert ai.ask_model(*pair, choose=unexpected) is None


@pytest.mark.parametrize("first, second, letter, answer", [
    ("I did not sign it.", "I watched Lee sign it.", "C", "conflicts"),
    ("I did not say who I was.", "Lee never gave a name.", "A", "agrees"),
    ("I remember signing.", "I saw Lee sign.", "A", "agrees"),
    ("I heard two shots.", "I heard both shots.", "A", "agrees"),
    ("서명하지 않았습니다.", "직접 서명했습니다.", "C", "conflicts"),
    ("서류를 읽고 서명했습니다.", "서류를 보지 않고 서명했습니다.", "C", "conflicts"),
    ("서명한 기억이 납니다.", "서명하는 장면을 봤습니다.", "A", "agrees"),
    ("수도관이 터졌습니다.", "수도관이 터진 것을 보았습니다.", "A", "agrees"),
])
def test_direct_assertions_and_denials_still_reach_the_reader(first, second, letter, answer):
    def certain(messages, choices):
        return {choice: 0.0 if choice == letter else -9.0 for choice in choices}

    assert ai.ask_model((first, "Lee", None), (second, "Kim", None), choose=certain) == answer


@pytest.mark.parametrize("text", [
    "I heard that the doors were left open.",
    "We were told by the clerk that payment arrived.",
    "I cannot independently verify the amount.",
    "I have no first-hand knowledge of the delivery.",
    "건물이 팔렸다고 전해 들었습니다.",
    "창문을 열었다고 동생한테 들었어요.",
    "열쇠가 돌아왔다는 말을 들었습니다.",
    "서명 여부는 직접 확인하지 못했습니다.",
])
def test_secondhand_or_unverified_words_are_not_direct_observations(text):
    assert ai.ask_model((text, "A", None), ("I opened the door.", "B", None),
                        choose=lambda *_: pytest.fail("Unverified evidence reached the model")) is None


@pytest.mark.parametrize("weak", [
    {"A": -0.2, "C": -0.4, "N": -0.5},  # the top letter has less weight than the other two combined
    {"A": -0.2, "C": -0.2, "N": -7.0},
    {"A": -0.2, "C": -9.0},
    {"A": -0.2, "C": -9.0, "N": float("nan")},
    {},
])
def test_one_strong_vote_cannot_hide_a_split_or_incomplete_reverse_reading(weak):
    from .services.statement_ai_question import verdict
    strong = {"A": 0, "C": -9, "N": -9}
    assert verdict([strong, weak]) == verdict([weak, strong]) == ("not_settled", 0.0)
    assert verdict([strong, strong])[0] == "agrees"


@pytest.mark.parametrize("a,b", [
    ("We posted the original on Tuesday.", "I never received the original."),
    ("The notice was printed and put in the outgoing tray.", "I got no notice."),
    ("서류를 발송했습니다.", "그 서류는 받지 못했습니다."),
    ("We planned to open on Monday.", "The store opened on Monday."),
    ("예산을 승인할 예정입니다.", "승인을 받았습니다."),
])
def test_dispatch_and_plans_do_not_decide_what_happened(a, b):
    for left, right in ((a, b), (b, a)):
        assert ai.ask_model((left, "Lee", None), (right, "Park", None),
                            choose=lambda *_: pytest.fail("Different steps reached the model")) is None


def test_recheck_holds_examples_fixed_while_reversing_only_the_two_accounts():
    first, second = ("문을 열었습니다.", "이정원", None), ("정원 씨가 문을 여는 걸 봤어요.", "박서진", None)
    yes = {"A": 0, "C": -8, "N": -4}
    weak = {"A": -0.2, "C": -7, "N": 0}
    seen = []

    def choose(messages, answers):
        seen.append(messages)
        if len(seen) == 2:
            return weak
        return {key: yes[key] for key in answers}

    assert ai.ask_model(first, second, choose=choose) == "agrees"
    assert len(seen) == 4
    assert seen[2][:-1] == seen[3][:-1]
    for i in (0, 1):
        assert seen[i][-1] == seen[i + 2][-1]


@pytest.mark.parametrize("vote", [
    {"A": -1, "C": 0, "N": -7}, {"A": -7, "N": 0, "C": -9},
    {"A": 0, "N": float("nan"), "C": -7}, {"A": 0},
])
def test_additional_vote_cannot_override_conflict_or_bad_output(vote):
    yes = {"A": 0, "C": -8, "N": -5}
    weak = {"A": -0.2, "C": -7, "N": 0}
    votes = iter([yes, weak, {"A": 0, "N": -5}, vote])
    assert ai.ask_model(("조용했습니다.", "이정원", None), ("소리가 없었어요.", "박서진", None),
                        choose=lambda *_: next(votes)) is None


@pytest.mark.parametrize("reverse", [{"A": -1, "N": 0}, {"A": 0, "N": -0.2}])
def test_confirmation_needs_two_positive_votes_and_a_sufficient_total_margin(reverse):
    votes = iter([{"A": 0, "C": -8, "N": -2}, {"A": -0.2, "C": -7, "N": 0},
                  {"A": 0, "N": -2}, reverse])
    assert ai.ask_model(("문을 잠갔어요.", "이정원", None), ("정원 씨가 문을 잠갔습니다.", "박서진", None),
                        choose=lambda *_: next(votes)) is None
    assert next(votes, None) is None


def test_a_weak_english_agreement_is_left_for_review():
    votes = iter([{"A": 0, "C": -8, "N": -5}, {"A": -0.2, "C": -7, "N": 0}])
    assert ai.ask_model(("I opened the gate.", "Lee", None), ("Lee opened the gate.", "Park", None),
                        choose=lambda *_: next(votes)) is None


@pytest.mark.parametrize("reverse, expected", [
    ({"C": 0, "N": -2}, "conflicts"),
    ({"C": -1, "N": 0}, None),
    ({"C": 0, "N": -0.1}, None),
    ({"C": 0, "N": float("nan")}, None),
    ({"C": 0}, None),
])
def test_korean_conflicts_must_survive_a_check_for_different_contexts(reverse, expected):
    conflict = {"A": -8, "C": 0, "N": -5}
    votes = iter([conflict, conflict, {"C": 0, "N": -2}, reverse])
    prompts = []

    def choose(messages, letters):
        prompts.append(messages)
        return next(votes)

    result = ai.ask_model(("바구니가 비었습니다.", "안민희", None), ("바구니에 사과가 있었어요.", "김도혁", None),
                          choose=choose)
    assert result == expected
    assert len(prompts) == 4
    assert prompts[2][:-1] == prompts[3][:-1]
    for index in (0, 1):
        assert prompts[index][-1] == prompts[index + 2][-1]
