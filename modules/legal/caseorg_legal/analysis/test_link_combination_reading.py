"""How groups of passages are chosen, asked about and understood, with a fake model. No database.

Accuracy is measured by tests/integration/qualify_combinations.py.
"""

from dataclasses import replace
from datetime import date
from types import SimpleNamespace

import pytest

from caseorg_core.ai.services import embedded

from .services import link_combination_question as question
from .services import link_combination_reading as reading
from .services.link_combination_fact import Turn, search_fact
from .services.link_combination_windows import WINDOW, windows

FACT = "Nina Holt agreed to rent the garage for $450."
SURE, UNSURE = {"Y": -0.01, "N": -5.0}, {"Y": -0.7, "N": -0.7}


def turn(number, text, thread="1", author="Omar Reyes", day=3):
    return Turn(thread, number, author, date(2026, 1, day), text, source="readable")


THREAD = [turn(0, "I can rent you the garage for 450 a month"), turn(1, "Did you see the match?"),
          turn(2, "Yes, we will take it", author="Nina Holt", day=4)]


class FakeModel:
    """Writes the prepared readings in turn, and is sure of every group of passages except the ones named."""

    def __init__(self, *readings, unsure=()):
        self.readings, self.unsure, self.asked = list(readings), unsure, []

    def write(self, messages, answers, *, until):
        self.asked.append(messages[-1]["content"])
        needed, gap = self.readings.pop(0)
        return f"Fact: a\nPassages: b\nGap: {gap}\nNeeded: {needed}\n{until}", SURE if gap == "none" else UNSURE

    def choose(self, messages, answers):
        asked = messages[-1]["content"]
        shown = tuple(number for number, row in enumerate(THREAD, 1) if row.text in asked)
        return UNSURE if len(shown) == 1 or shown in self.unsure else SURE

    def read(self):
        return reading.read(FACT, THREAD, write=self.write, choose=self.choose)


def test_the_needed_passages_are_kept_when_every_check_agrees():
    model = FakeModel(("1, 3", "none"), ("1, 2", "none"))
    assert model.read() == (0, 2)
    whole, chosen = model.asked
    assert THREAD[1].text in whole and THREAD[1].text not in chosen
    assert "3. Nina Holt, Sunday 2026-01-04: Yes, we will take it" in whole


@pytest.mark.parametrize("model", [
    FakeModel(("1, 3", "she has not said yes")),
    FakeModel(("-", "none")),
    FakeModel(("3", "none")),
    FakeModel(("1, 9", "none")),
    FakeModel(("1, 3", "none"), unsure=[(1, 3)]),
    FakeModel(("1, 3", "none"), unsure=[(1, 2, 3)]),
    FakeModel(("1, 3", "none"), ("2", "none")),
    FakeModel(("1, 3", "none"), ("1, 2", "another garage")),
])
def test_any_doubt_offers_nothing(model):
    assert model.read() == ()


def test_a_passage_that_is_enough_alone_needs_no_company():
    model = FakeModel(("1, 3", "none"))
    assert reading.read(FACT, THREAD, write=model.write, choose=lambda *args: SURE) == ()


def test_a_reading_that_does_not_keep_to_the_form_is_not_used():
    assert question.understood("Gap: none\nAnswer:", SURE) is None
    assert question.understood("Gap: none\nNeeded: 1, 2\nAnswer:", {}) is None
    found = question.understood("Gap: None.\nNeeded: 2 and 1\nAnswer:", SURE)
    assert found.shows and found.needed == (0, 1)


def test_the_answer_is_remembered_without_any_words(monkeypatch):
    kept = {}
    monkeypatch.setattr(reading, "cache", SimpleNamespace(get=kept.get, set=lambda key, value, seconds: kept.update({key: value})))
    monkeypatch.setattr(reading, "read", lambda fact, turns: (0, 2))
    assert reading.known(FACT, THREAD) is None
    assert reading.read_and_remember(FACT, THREAD) == (0, 2)
    assert list(kept.values()) == [[0, 2]] and "Nina" not in str(kept) and "garage" not in str(kept)

    def broken(fact, turns):
        raise embedded.EmbeddedInferenceError("gone")

    monkeypatch.setattr(reading, "read", broken)
    assert reading.read_and_remember(FACT, THREAD) == (0, 2)
    assert reading.read_and_remember(FACT, THREAD[:2]) is None and len(kept) == 1


def test_a_thread_is_read_whole_but_never_across_something_that_cannot_be_read():
    assert windows(search_fact(FACT), THREAD) == [tuple(THREAD)]
    hidden = Turn("1", 1, "", None, "")
    assert windows(search_fact(FACT), [THREAD[0], hidden, THREAD[2]]) == []


def test_long_threads_are_cut_and_other_threads_stay_apart():
    chat = [turn(number, f"message {number}") for number in range(20)]
    chat[9] = turn(9, THREAD[0].text)
    window, = windows(search_fact(FACT), chat)
    assert len(window) == WINDOW and window[0].order == 8
    assert windows(search_fact(FACT), [THREAD[0], turn(0, "unrelated words", thread="2")]) == []


def test_documents_that_share_the_facts_words_are_read_together():
    letter = turn(0, "Garage rent agreement: 450 a month.", thread="a")
    answer = turn(0, "Nina Holt has signed for the garage.", thread="b", author="Lee Park", day=20)
    assert windows(search_fact(FACT), [letter, answer]) == [(letter, answer)]


def test_a_group_from_several_documents_takes_one_stretch_of_a_conversation():
    letter = turn(0, "Garage rent agreement: 450 a month.", thread="9:77:0", author="", day=20)
    before, after = turn(0, "the garage is 450", thread="4:0"), turn(3, "garage? yes, Nina Holt here", thread="4:1", day=4)
    window, = windows(search_fact(FACT), [before, after, letter])
    assert letter in window and (before in window) != (after in window)
    hole = Turn("4:0", 2, "Omar Reyes", None, "")  # An edited message, or one that is not text.
    window, = windows(search_fact(FACT), [before, hole, turn(3, after.text, thread="4:0", day=4), letter])
    assert len(window) == 2 and letter in window
    mails = [turn(0, before.text, thread="mail:v1"), turn(1, after.text, thread="mail:v2", day=4)]
    assert windows(search_fact(FACT), mails) == [tuple(mails)]


def test_short_thread_resumes_after_text_limit():
    rows = [turn(0, "garage " + "x" * 2120), turn(1, "garage " + "x" * 250),
            turn(2, "The garage is 450 a month."), turn(3, "Yes, I'll take it.")]
    groups = windows(search_fact(FACT), rows)
    assert tuple(rows[:2]) in groups
    assert any(rows[2] in group and rows[3] in group for group in groups)


def test_matching_last_message_is_read_with_its_reply():
    rows = [turn(i, "garage" if i in (0, WINDOW - 1) else "other") for i in range(WINDOW)]
    rows.append(turn(WINDOW, "Yes, agreed."))
    assert tuple(rows[-2:]) in windows(search_fact(FACT), rows)


def test_preamble_cannot_hide_match_after_date_gap():
    old = Turn("1", 0, "Jess", date(2024, 1, 1), "Hello", source="readable")
    rows = [turn(1, THREAD[0].text), turn(2, "Yes.")]
    assert windows(search_fact(FACT), [old, *rows]) == [tuple(rows)]


def test_reply_metadata_overrules_an_incorrect_model_pair_and_cached_answer():
    question = replace(THREAD[0], ids=("q",))
    other = replace(THREAD[1], ids=("other",))
    reply = replace(THREAD[2], reply_to=("q",))
    good = [question, other, reply]
    model = FakeModel(("1, 3", "none"), ("1, 2", "none"))
    assert reading.read(FACT, good, write=model.write, choose=model.choose) == (0, 2)
    for target in ("other", "unavailable"):
        wrong = [question, other, replace(reply, reply_to=(target,))]
        assert reading._key(FACT, wrong) != reading._key(FACT, good)
        model = FakeModel(("1, 3", "none"))
        assert reading.read(FACT, wrong, write=model.write, choose=model.choose) == ()


def test_explicit_reply_beyond_window_respects_gaps_and_duplicate_ids():
    question = replace(THREAD[0], ids=("q",))
    reply = replace(THREAD[2], order=12, reply_to=("q",))
    middle = [turn(n, "Other topic.") for n in range(1, 12)]
    def fits(rows):
        return (question, reply) in windows(search_fact(FACT), [question, *rows, reply])
    assert fits(middle)
    assert not fits([replace(middle[0], source=None), *middle[1:]])
    assert not fits([replace(middle[0], ids=("q",)), *middle[1:]])


def test_direct_reply_only_splits_out_when_context_will_not_fit():
    offer = replace(THREAD[0], ids=("a",))
    reply = replace(THREAD[2], reply_to=("a",))
    assert windows(search_fact(FACT), [offer, THREAD[1], reply]) == [(offer, THREAD[1], reply)]
    middle = [turn(i, "details " * 110) for i in range(1, 4)]
    later = replace(reply, order=4)
    assert windows(search_fact(FACT), [offer, *middle, later])[0] == (offer, later)


def test_korean_record_reading_requires_separate_sources_and_conversations():
    fact = "봄빛호에 설치한 장비는 검사 대상이다."
    first = replace(turn(0, "봄빛호 장비는 가형입니다."), source=SimpleNamespace(run=SimpleNamespace(pk=1)))
    last = replace(turn(1, "가형은 전부 검사합니다.", thread="2"), source=SimpleNamespace(run=SimpleNamespace(pk=2)))
    records = [first, last]
    for other in (replace(last, source=first.source), replace(last, thread=first.thread), replace(last, source=None)):
        assert reading._questions(fact, [first, other]) is question
        assert reading._key(fact, [first, other]) != reading._key(fact, records)
    assert reading._questions(FACT, records) is question
    assert reading._questions(fact, [first, replace(last, text="Check every unit.")]) is question

    model = FakeModel(("1, 2", "none"), ("1, 2", "none"))

    def check_records(messages, answers, **kwargs):
        assert "독립된 여러 기록" in messages[0]["content"]
        if kwargs:
            return model.write(messages, answers, **kwargs)
        return SURE if all(row.text in messages[-1]["content"] for row in records) else UNSURE

    assert reading.read(fact, records, write=check_records, choose=check_records) == (0, 1)
    doubtful = FakeModel(("1, 2", "대상이 다름"))
    assert reading.read(fact, records, write=doubtful.write, choose=check_records) == ()


@pytest.mark.parametrize(("amount", "total", "share", "conflict"), [
    ("삼십만 원", "백이십만 원", "사분의 일", False),
    ("삼십만 원", "백이십만 원", "절반", True),
    ("300,000원", "60만원", "50%", False),
    ("300,000원", "60만원", "25%", True),
    ("1억 원", "이억 원", "이분의 일", False),
    ("10만원", "30만원", "일부", False),
    ("10만원", "30만원 중 10만원", "절반", False),
])
def test_korean_share_check(amount, total, share, conflict):
    from .services.link_combination_korean import conflicting_share

    rows = [("회계", None, f"수입은 {total}입니다."), ("대표", None, f"수입의 {share}을 배정했다.")]
    assert conflicting_share(f"배정액은 {amount}이다.", rows) is conflict


@pytest.mark.parametrize(("fact", "record", "conflict"), [
    ("한울섬행 첫 배가 결항됐다.", "한울섬에서 나오는 배입니다.", True),
    ("한울섬으로 가는 여객선", "한울섬에서 출항한 여객선", True),
    ("덕진역에서 출발한 기차", "덕진역행 열차", True),
    ("한울섬행 첫 배", "한울섬으로 향하는 첫 배", False),
    ("한울섬행 첫 배", "한울섬에서 근무한다.", False),
    ("한울섬행 첫 배", "새한울섬에서 출항한 배", False),
    ("한울섬행 첫 배", "한울섬에서 출항한 뒤 한울섬으로 돌아가 한울섬에 도착했다.", False),
])
def test_explicit_route_mismatch(fact, record, conflict):
    assert reading.reversed_route(fact, [("담당", None, record)]) is conflict


@pytest.mark.parametrize(("initial", "reverse", "first", "second", "accepted"), [
    (1, 1, 7, 7, True),
    (1, -2, 7, 7, False),
    (0, 2, 7, 7, False),
    (1, 2, 1, 7, False),
    (1, 2, 7, 1, False),
    (3, -2, 1, 1, True),  # ordinary high-confidence path
])
def test_borderline_korean_records_need_two_strong_readings_and_both_orders(initial, reverse, first, second, accepted):
    rows = [
        replace(turn(i, text, thread=str(i)), source=SimpleNamespace(run=SimpleNamespace(pk=i)))
        for i, text in enumerate(("수령한 공구의 번호는 별빛32입니다.", "별빛32는 검사에 합격했습니다."))
    ]
    assessments = iter((first, second))
    orders = []

    def write(messages, answers, *, until):
        return "Gap: none\nNeeded: 1,2\nAnswer:", {"Y": 0, "N": -next(assessments)}

    def choose(messages, answers):
        block = messages[-1]["content"]
        if any(row.text not in block for row in rows):
            return {"Y": -6, "N": 0}
        backwards = block.index(rows[1].text) < block.index(rows[0].text)
        orders.append(backwards)
        return {"Y": 0, "N": -(reverse if backwards else initial)}

    fact = "수령한 공구는 검사에 합격했다."
    assert reading.read(fact, rows, write=write, choose=choose) == ((0, 1) if accepted else ())
    assert orders == [False, False] + ([True, True] if initial == 1 and first == second == 7 else [])
    assert not reading.read(FACT, rows, write=lambda *args, **kwargs: ("Gap: none\nNeeded: 1,2", SURE),
                            choose=lambda *args: {"Y": 0, "N": -1})


def test_reverse_check_cannot_average_away_a_negative_answer():
    scores = iter(({"Y": 0, "N": -5}, {"Y": -1, "N": 0}))
    assert reading._sure(lambda *_: next(scores), reading.records, "운송이 끝났다.", [], unanimous=True) < 0


@pytest.mark.parametrize(("texts", "eligible"), [
    (("장비 별42는 신품입니다.", "별42를 수리했습니다."), True),
    (("장비 별42는 신품입니다.", "별421을 수리했습니다."), False),
    (("6호기가 멈췄다.", "6호기를 수리했다."), True),
    (("탑승일은 3월 11일이다.", "2026년 3월 11일 결항했다."), True),
    (("오후 5시 출항했다.", "오후 6시 입항했다."), True),
    (("3월 1일 9시", "3월 2일 10시"), False),
    (("작업은 2시간 걸렸다.", "지연은 3시간이다."), False),
    (("모터 검사 완료", "모터 옆 기기 수리"), False),
    (("번호 A-123 검사", "번호 A-123 수리", "다른 장비"), False),
])
def test_borderline_retry_requires_textual_connection(texts, eligible):
    assert reading.comparable_records([("기록", date(2026, 3, 12), text) for text in texts]) is eligible
