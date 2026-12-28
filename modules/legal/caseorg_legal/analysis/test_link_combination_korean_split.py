"""A split vote cannot supply missing evidence or change the sources of a Korean fact."""

from dataclasses import replace

import pytest

from .services import link_combination_reading as reading
from .test_link_combination_bilingual import document

FACT = "수리소에 간 트럭은 빵집에서 쓰던 차다."
ONE = document(1, "The bakery used the yellow truck for deliveries.")
TWO = document(2, "노란 트럭은 수리소에 들어갔다.")
PAIR = (ONE, TWO)
FIRST = "Gap: none\nNeeded: 1, 2\nAnswer:"
SECOND = """1: 노란 트럭은 수리소에 들어갔다
2: bakery used the yellow truck
Link: 빵집에서 사용한 노란 트럭이 수리소에 갔다
Gap: none
Needed: 1, 2
Answer:"""


def review(turns=PAIR, fact=FACT, *, first=FIRST, second=SECOND, votes=(-1, 1), alone=(-2, -1, -1, -2),
           initial=6, reverse=7, focused=(2, 1)):
    calls = []
    scores = iter([*votes, *focused, *alone])

    def write(messages, answers, *, until):
        calls.append(messages[-1]["content"])
        if len(calls) == 1:
            return first, {"Y": initial, "N": 0}
        return second, {"Y": reverse, "N": 0}

    def choose(messages, answers):
        return {"Y": next(scores), "N": 0}

    return reading.read(fact, turns, write=write, choose=choose), calls


def test_requires_both_originals_and_opposite_order_in_the_follow_up():
    result, calls = review()
    assert result == (0, 1)
    assert len(calls) == 2
    assert calls[0].index(ONE.text) < calls[0].index(TWO.text)
    assert calls[1].index(TWO.text) < calls[1].index(ONE.text)


def test_korean_only_pair_can_also_resolve_a_split():
    bakery = document(1, "빵집은 노란 트럭으로 배달을 했다.")
    response = SECOND.replace("bakery used the yellow truck", "빵집은 노란 트럭으로 배달을 했다")
    assert review((bakery, TWO), second=response, focused=(-2, -2), alone=(1, 1, -2, -2, -2, -2))[0] == (0, 1)


@pytest.mark.parametrize("options", [
    {"votes": (-1, -1)}, {"votes": (-4, 2)}, {"votes": (-1, 0.2)},
    {"focused": (-1, -1)}, {"focused": (-3, 1)}, {"focused": (1, float("nan"))},
    {"initial": 3}, {"first": FIRST.replace("none", "unresolved identity")},
    {"first": FIRST.replace("1, 2", "1")}, {"alone": (-3, 4, -1, -1)},
    {"alone": (-3, -4, -1, float("nan"))},
    {"fact": "수리소까지 가는 데 한 시간 걸렸다."},
    {"fact": "The bakery truck went to the repair shop."},
    {"turns": (ONE, replace(TWO, thread=ONE.thread))},
    {"turns": (ONE, replace(TWO, reply_to=("message",)))},
    {"turns": (ONE, document(1, TWO.text))},
    {"turns": (ONE, document(2, TWO.text, "chat"))},
    {"turns": (replace(ONE, text=ONE.text + " XY-123"), replace(TWO, text=TWO.text + " XY-987"))},
])
def test_never_reopen_a_veto_or_retry_ineligible_pairs(options):
    result, calls = review(**options)
    assert not result and len(calls) <= 1


@pytest.mark.parametrize("options", [
    {"second": SECOND.replace("yellow", "white")},
    {"second": SECOND.replace("Link:", "Guess:")},
    {"second": SECOND.replace("none", "not clear")},
    {"second": SECOND.replace("1, 2", "1")},
    {"second": SECOND.replace("노란 트럭은 수리소에 들어갔다", "bakery used the yellow truck")},
    {"second": SECOND + "\nAnswer:"},
    {"reverse": 5.9}, {"reverse": float("nan")},
])
def test_reverse_reading_requires_two_checked_quotes_and_a_strong_vote(options):
    assert not review(**options)[0]


@pytest.mark.parametrize("offset", ["납품은 나흘 늦어졌다.", "운송은 2일 연기됐다.", "We shipped three days later."])
def test_a_duration_only_in_one_source_still_prevents_the_retry(offset):
    result, calls = review((ONE, replace(TWO, text=TWO.text + " " + offset)))
    assert not result and len(calls) == 1


def test_near_tie_requires_both_independent_quote_checks():
    simple = SECOND.replace("Link: 빵집에서 사용한 노란 트럭이 수리소에 갔다\n", "")
    for last, margin, expected in (
        (simple, 5, (0, 1)), (simple, 3, ()), (simple.replace("yellow", "red"), 8, ()),
        (simple.replace("none", "wrong owner"), 8, ()), (simple, float("nan"), ()),
    ):
        calls = []
        responses = iter(((FIRST, 7), (SECOND, 6), (last, margin)))
        scores = iter((-0.3, 0.2, -1, -2, -3, -1))

        def write(messages, answers, *, until):
            calls.append(messages)
            text, score = next(responses)
            return text, {"Y": score, "N": 0}

        assert reading.read(FACT, PAIR, write=write, choose=lambda *_: {"Y": next(scores), "N": 0}) == expected
        assert len(calls) == 3 and SECOND not in str(calls[-1])


def test_clipped_phrase_is_never_used_as_a_quote():
    truck = replace(ONE, text="The bakery used the yellow delivery truck for fairs.")
    pair = (truck, TWO)
    clipped = "1: 노란 트럭은 수리소에 들어갔다\n2: bakery used the yellow truck\n" + FIRST
    exact = SECOND.replace("yellow truck", "yellow delivery truck")
    for copied, final, expected in (
        (clipped, exact, (0, 1)), (clipped, SECOND, ()),
        (clipped.replace("yellow", "red"), exact, ()),
        (clipped.replace("none", "wrong truck"), exact, ()),
    ):
        responses = iter((FIRST, copied, final))
        scores = iter((1, 2, -2, -2, -2, -2))

        def write(messages, answers, *, until):
            assert "bakery used the yellow truck" not in messages[-1]["content"]
            return next(responses), {"Y": 7, "N": 0}

        assert reading.read(FACT, pair, write=write, choose=lambda *_: {"Y": next(scores), "N": 0}) == expected
