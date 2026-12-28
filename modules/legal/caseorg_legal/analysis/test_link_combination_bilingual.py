"""Independent bilingual evidence must agree on a unique reference in both orders."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from .services import link_combination_bilingual as bilingual
from .services import link_combination_reading as reading
from .services.link_combination_fact import Turn


def document(index, text, kind="pdf"):
    source = SimpleNamespace(run=SimpleNamespace(pk=index, version=SimpleNamespace(kind=kind)))
    return Turn(str(index), 0, "", None, text, source=source)


FACT = "The school auditorium has an accessible entrance."
ROOM = document(1, "The school auditorium is room BR-411.")
ACCESS = document(2, "BR-411에는 경사로가 설치되어 있습니다.")


def test_link_uses_body_text_and_exact_codes_or_quoted_names():
    assert bilingual.linked([ROOM, ACCESS])
    assert bilingual.linked([document(1, "The school uses the name “열린 강당”."),
                             document(2, "시설 안내서에는 ‘열린 강당’으로 등록되어 있습니다.")])
    for code in ("BR-4112", "BR-411A", "BR-411-B", "XBR-411"):
        assert not bilingual.linked([document(1, f"The room is {code}."), ACCESS])
    assert not bilingual.linked([document(1, "Rooms BR-411 and BR-420."), document(2, "BR-411과 BR-420의 출입구")])
    assert not bilingual.linked([ROOM, document(2, "The entrance for BR-411 is on the left.")])
    assert not bilingual.linked([replace(ROOM, author="BR-411", text="Our room is here."), ACCESS])


def test_thread_reply_same_source_and_messages_do_not_use_or_share_the_new_key():
    key = reading._key(FACT, [ROOM, ACCESS])
    for other in (replace(ACCESS, thread=ROOM.thread), replace(ACCESS, reply_to=("x",)),
                  replace(ACCESS, source=ROOM.source), replace(ACCESS, source=None),
                  *(document(2, ACCESS.text, kind) for kind in ("email", "chat", "mailbox"))):
        assert not bilingual.linked([ROOM, other])
        assert reading._key(FACT, [ROOM, other]) != key


def assess(*, votes=(1, 1), alone=-2, reverse="BR-411", gap="none", second=7, last=7, first=7):
    writes = []
    scores = iter([*votes, alone, alone, alone, alone])

    def write(messages, answers, *, until):
        writes.append(messages[-1]["content"])
        score = (first, second, last)[len(writes) - 1]
        notes = f"Reference: {reverse}\nGap: {gap}" if len(writes) == 3 else "Gap: none"
        return f"{notes}\nNeeded: 1, 2\n{until}", {"Y": score, "N": 0}

    def choose(messages, answers):
        return {"Y": next(scores), "N": 0}

    result = reading.read(FACT, [ROOM, ACCESS], write=write, choose=choose)
    return result, writes


def test_two_strong_rechecks_confirm_a_borderline_pair_and_reopen_the_same_sources():
    result, writes = assess(votes=(-0.3, 1.4))
    assert result == (0, 1)
    assert len(writes) == 3
    assert writes[1].index(ROOM.text) < writes[1].index(ACCESS.text)
    assert writes[2].index(ACCESS.text) < writes[2].index(ROOM.text)


@pytest.mark.parametrize("options", [
    {"votes": (-1, -2)}, {"votes": (-2, 1)}, {"votes": (-3, 4)}, {"alone": 4},
    {"reverse": "BR-414"}, {"reverse": "BR-411\nReference: BR-411"}, {"gap": "only planned"},
    {"first": 4}, {"second": 4}, {"last": 4},
])
def test_no_suggestion_with_negative_votes_missing_link_or_weak_confirmation(options):
    assert assess(**options)[0] == ()


@pytest.mark.parametrize("fact,span,events", [
    ("화물차가 주차된 사이에 택배가 도착했다.", "화물차는 오전 9시 10분부터 9시 35분까지 주차했다.",
     "The courier arrived at 9:45 a.m. The postman had arrived at 9:18 a.m."),
    ("The gate opened during the inspection.", "The inspection ran from 13:00 to 14:30.",
     "창문은 13:45에 열었다. 대문은 15:00에 열었다."),
])
def test_competing_event_times_are_withheld_in_either_order(fact, span, events):
    left, right = document(1, span), document(2, events)
    for pair in ([left, right], [right, left]):
        assert bilingual.ambiguous_pairs(fact, pair) == ((0, 1),)
        assert bilingual.ambiguous_pairs(fact, [ROOM, *pair]) == ((1, 2),)
        messages = [*pair]
        messages[1] = replace(pair[1], thread=pair[0].thread)
        assert not bilingual.ambiguous_pairs(fact, messages)
        assert reading._key(fact, pair) != reading._key(fact, messages)

        def write(messages, choices, *, until):
            if choices == ("A", "B", "N"):
                return "Time: 15:00\nAnswer:", {"A": 0, "B": 8, "N": 0}
            return "Gap: none\nNeeded: 1, 2\nAnswer:", {"Y": 9, "N": 0}

        votes = iter([8, 8, -5, -5, -5, -5])
        assert reading.read(fact, pair, write=write, choose=lambda *_: {"Y": next(votes), "N": 0}) == ()


def test_one_event_time_or_unrelated_timing_does_not_block_a_pair():
    span = document(1, "The visit lasted from 09:00 until 10:00.")
    one = document(2, "배송 기사가 9시 30분에 왔다. 도착 시각은 9시 30분이다.")
    assert not bilingual.ambiguous_pairs("A delivery came during the visit.", [span, one])
    other = document(2, "9시 10분에 편지, 9시 30분에 소포가 왔다.")
    assert not bilingual.ambiguous_pairs("The courier delivered a parcel.", [span, other])
    assert not bilingual.ambiguous_pairs("A delivery came during the visit.", [
        document(1, "The guard arrived at 09:00 and ate at 10:00."), other])


SPAN = "The art exhibition ran from 14:05 to 15:45."
EVENTS = "배달 차량은 13:55에 출발했다. 작품은 14:25에 전시장에 도착했다."
DURING = "The artwork arrived during the exhibition."


def test_confirming_the_time_requires_the_same_minute_with_choices_reversed():
    for pair in ([document(1, SPAN), document(2, EVENTS)], [document(2, EVENTS), document(1, SPAN)]):
        asked = []
        votes = iter([8, 8, -5, -5, -5, -5])

        def write(messages, choices, *, until):
            if choices != ("A", "B", "N"):
                return "Gap: none\nNeeded: 1, 2\nAnswer:", {"Y": 9, "N": 0}
            assert until == "Answer:"
            assert all("14:05" not in row["content"] and "15:45" not in row["content"] for row in messages)
            asked.append(messages[-1]["content"])
            chosen = "B" if len(asked) == 1 else "A"
            return "Time: 14:25\nAnswer:", {letter: 8 if letter == chosen else 0 for letter in choices}

        assert reading.read(DURING, pair, write=write, choose=lambda *_: {"Y": next(votes), "N": 0}) == (0, 1)
        assert ["A: 13:55" in row for row in asked] == [True, False]
        assert all(EVENTS in row for row in asked)


@pytest.mark.parametrize(("start", "end"), [
    ("23:55", "01:10"), ("11:00", "13:55"), ("13:55", "15:00"), ("12:30", "15:00"),
    ("14:25", "15:00"), ("14:05", "14:25"), ("14:26", "15:00"), ("2:05", "3:45"),
    ("14:05", "15:45 UTC"), ("14:05", "15:45 the next day"), ("14:05", "15:45 KST"),
])
def test_do_not_resolve_time_zone_overnight_or_unclear_intervals(start, end):
    span = f"The exhibition ran from {start} to {end}."
    assert not bilingual.confirm_time(DURING, span, EVENTS, lambda *_: pytest.fail("unclear interval"), 5)


@pytest.mark.parametrize("second", [
    ("Time: 14:25\nAnswer:", {"A": 0, "B": 7, "N": 0}),
    ("Time: 13:55\nAnswer:", {"A": 7, "B": 0, "N": 0}),
    ("Time: 14:25\nAnswer:", {"A": 4, "B": 0, "N": 0}),
    ("Time: 14:25\nAnswer:", {"A": 8, "B": 0}),
    ("Time: 14:25\nAnswer:", {"A": float("nan"), "B": 0, "N": 0}),
    ("", {}),
])
def test_time_and_vote_must_both_agree_in_the_second_layout(second):
    responses = iter([("Time: 14:25\nAnswer:", {"A": 0, "B": 7, "N": 0}), second])
    assert not bilingual.confirm_time(DURING, SPAN, EVENTS, lambda *a, **kw: next(responses), 5)


@pytest.mark.parametrize(("short", "backward", "answer"), [
    ((0.9, 1.1), 7, (0, 1)),
    ((0.9, 1.1), 4, ()),
    ((-1, -2), 8, ()),
    ((-2, 1.5), 7, ()),
])
def test_borderline_interval_needs_the_reversed_claim_and_both_clock_votes(short, backward, answer):
    pair = [document(1, SPAN), document(2, EVENTS)]
    readings = []
    votes = iter([*short, -4, -4, -4, -4])

    def write(messages, choices, *, until):
        text = messages[-1]["content"]
        if choices == ("A", "B", "N"):
            selected = "A" if "A: 14:25" in text else "B"
            return "Time: 14:25\nAnswer:", {key: 6 if key == selected else 0 for key in choices}
        readings.append(text.index(SPAN) < text.index(EVENTS))
        return "Gap: none\nNeeded: 1, 2\nAnswer:", {"Y": 7 if len(readings) == 1 else backward, "N": 0}

    assert reading.read(DURING, pair, write=write, choose=lambda *_: {"Y": next(votes), "N": 0}) == answer
    if answer:
        assert readings == [True, False]


UNMARKED = (document(1, "The blue canoe was assigned to the coast patrol."),
            document(2, "파란 카누는 정비소에 맡겼다."))
CLAIM = "The coast patrol's canoe went to the workshop."
QUOTES = "1: 파란 카누는 정비소에 맡겼다\n2: blue canoe was assigned to the coast patrol"


def verify(rows=UNMARKED, *, quotes=QUOTES, first=7, second=7, votes=(1, 1), single=-2, gap="none"):
    writes = []
    scores = iter([*votes, single, single, single, single])

    def write(messages, answers, *, until):
        writes.append(messages[-1]["content"])
        note = "Gap: none" if len(writes) == 1 else f"{quotes}\nGap: {gap}"
        return f"{note}\nNeeded: 1, 2\n{until}", {"Y": first if len(writes) == 1 else second, "N": 0}

    result = reading.read(CLAIM, rows, write=write, choose=lambda *_: {"Y": next(scores), "N": 0})
    return result, writes


def test_two_originals_needed_and_checked_in_reverse_without_a_shared_code():
    result, writes = verify()
    assert result == (0, 1) and len(writes) == 2
    assert writes[-1].index(UNMARKED[1].text) < writes[-1].index(UNMARKED[0].text)
    assert verify(rows=(UNMARKED[1], UNMARKED[0]), quotes="1: blue canoe\n2: 파란 카누는 정비소에 맡겼다")[0] == (0, 1)


@pytest.mark.parametrize("options", [
    {"quotes": "1: 파란 카누를 팔았다\n2: blue canoe"},
    {"quotes": "1: blue canoe\n2: 파란 카누는 정비소에 맡겼다"},
    {"quotes": QUOTES + "\nGap: none"}, {"quotes": "1: 파란 카누는 정비소에 맡겼다"},
    {"votes": (0, 1)}, {"votes": (-1, 2)}, {"first": 4}, {"first": 5, "second": 4},
    {"second": 3}, {"single": 4}, {"gap": "identity missing"}, {"second": float("nan")},
])
def test_mismatched_or_weak_connection_is_never_enough(options):
    assert not verify(**options)[0]


def test_code_mismatch_conversations_and_ambiguous_times_do_not_get_a_second_chance():
    en, ko = UNMARKED
    key = reading._key(CLAIM, UNMARKED)
    for rows in (
        (replace(en, text=en.text + " HF-744"), replace(ko, text=ko.text + " HF-747")),
        (en, replace(ko, text=ko.text + " 13:00, 14:00")),
        (en, replace(ko, reply_to=("message",))),
        (en, document(1, ko.text)), (en, document(2, ko.text, "email")),
        (en, document(2, ko.text, "chat")), (en, document(2, ko.text, "mailbox")),
    ):
        assert not bilingual.unlinked_records(rows)
        assert reading._key(CLAIM, rows) != key
        assert not verify(rows)[0]


@pytest.mark.parametrize("left,right", [
    ("두 열차의 출발 시각은 같았다. 급행만 도중에 정차했다.", "급행의 운행 시간은 팔 분 짧았지만 정차 시간은 십이 분이었다."),
    ("The express saved 8 minutes of travel time.", "급행은 도중에 12분 동안 멈췄다."),
])
def test_elapsed_time_may_reverse_an_active_time_lead(left, right):
    turns = [document(1, left), document(2, right)]
    for pair in (turns, turns[::-1]):
        assert not reading.read("급행이 먼저 도착했다.", pair, write=lambda *_args, **_kw: pytest.fail("Unverified sum"))


def test_single_delay_and_ordinary_timestamps_are_not_compound_durations():
    from .services.link_combination_intervals import interrupted_comparison
    assert not interrupted_comparison("먼저 떠났다.", ["지연은 5분이었다.", "출발 시각은 16:30이었다."])
    assert not interrupted_comparison("열차는 정차했다.", ["정차 시간은 5분이었다.", "이후 8분간 달렸다."])
    assert not interrupted_comparison("먼저 떠났다.", ["10분간 달렸다.", "15분간 달렸다."])
