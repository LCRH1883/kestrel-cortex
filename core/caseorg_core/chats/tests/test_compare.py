"""Comparing two exports of one conversation (plan §9.1): the engine on synthetic pairs, no database."""

from datetime import datetime, timedelta, timezone

from ..services import compare as C

T0 = datetime(2024, 10, 13, 9, 0, tzinfo=timezone.utc)
SENDERS = ("alex", "sam")
NINE_H = 9 * 3600


def side_a(n=40):
    return [C.Row(seq=i + 1, sender=SENDERS[i % 2], at=T0 + timedelta(minutes=5 * i),
                  text=f"Message number {i + 1} about the lease and the keys") for i in range(n)]


def shifted(rows, seconds=NINE_H):
    return [C.Row(r.seq, r.sender, r.at + timedelta(seconds=seconds), r.text, r.seconds) for r in rows]


def renumber(rows):
    return [C.Row(n + 1, r.sender, r.at, r.text, r.seconds) for n, r in enumerate(rows)]


def by_a(rows):
    return {r["a"]: r for r in rows if r["a"]}


def test_normalise_reads_placeholders_marks_and_quotes_the_same():
    same = [("<Media omitted>", "IMG-20241013-WA0001.jpg (file attached)"), ("image omitted", "<attached: 0001.jpg>"),
            ("This message was deleted", "메시지가 삭제되었습니다."),
            ("It’s “fine”…", "‎It's  \"fine\"..."),
            ("ok <This message was edited>", "OK")]
    for x, y in same:
        assert C.normalise(x).key == C.normalise(y).key, (x, y)
    assert C.normalise("ok <This message was edited>").edited
    assert C.normalise("IMG-1.jpg (file attached)\nCaption here").key == "[media] caption here"


def test_the_clock_offset_is_proposed_from_unique_messages():
    a = side_a()
    est = C.estimate_offset(a, shifted(a))
    assert est["offset_seconds"] == NINE_H and est["confident"] and est["share"] == 1.0
    odd = shifted(a, 3 * 60 + 12)
    for r in a:
        object.__setattr__(r, "seconds", True)
    assert C.estimate_offset(a, odd)["offset_seconds"] == 192
    assert C.estimate_offset(a[:2], shifted(a[:2]))["confident"] is False  # too few to tell


def test_every_kind_of_difference_is_found():
    a = side_a()
    b = shifted(a)
    del b[15:18]  # three missing in the middle of their copy
    b[5] = C.Row(b[5].seq, b[5].sender, b[5].at, "Message number 6 about the lease and the car keys")
    b[8] = C.Row(b[8].seq, "sam" if b[8].sender == "alex" else "alex", b[8].at, b[8].text)
    b[10] = C.Row(b[10].seq, b[10].sender, b[10].at + timedelta(minutes=10), b[10].text)
    moved = b.pop(2)
    b.insert(25, moved)  # one message out of order
    b.insert(30, C.Row(0, "sam", b[29].at + timedelta(seconds=30), "A message only they have"))
    b = renumber(b[:-4])  # their copy ends four messages early
    rows = C.compare(a, b, C.Settings(offset_seconds=NINE_H))
    got = by_a(rows)
    assert got[1]["status"] == C.IDENTICAL
    assert got[6]["status"] == C.TEXT and ["insert", "car"] in got[6]["diff"]
    assert got[9]["status"] == C.SENDER
    assert got[11]["status"] == C.TIME and got[11]["time_delta"] == 600
    assert got[3]["status"] == C.ORDER
    assert [got[n]["status"] for n in (16, 17, 18)] == [C.ONLY_A] * 3
    assert [got[n]["status"] for n in (37, 38, 39, 40)] == [C.OUTSIDE] * 4  # after their copy ends
    assert [r["status"] for r in rows if r["a"] is None] == [C.ONLY_B]
    summary = C.summarise(rows)
    assert summary["counts"][C.ONLY_A] == 3 and summary["version"] == C.VERSION
    (run,) = [r for r in summary["runs"] if r["status"] == C.ONLY_A]
    assert run == {"status": C.ONLY_A, "count": 3, "from": 16, "to": 18, "middle": True}


def test_without_the_offset_matches_are_flagged_as_time_differs():
    a = side_a(10)
    rows = C.compare(a, shifted(a), C.Settings(offset_seconds=0, window_seconds=24 * 3600))
    assert {r["status"] for r in rows} == {C.TIME}


def test_weak_similarity_is_uncertain_and_unrelated_text_is_not_matched():
    a = [C.Row(1, "alex", T0, "Meet at the office at noon tomorrow please"),
         C.Row(2, "sam", T0 + timedelta(minutes=1), "Sure, see you there")]
    b = [C.Row(1, "alex", T0, "Meet at the station at five tomorrow"),
         C.Row(2, "sam", T0 + timedelta(minutes=1), "Completely different words entirely here")]
    rows = C.compare(a, b)
    assert by_a(rows)[1]["status"] == C.UNCERTAIN
    assert by_a(rows)[2]["status"] == C.ONLY_A and any(r["status"] == C.ONLY_B for r in rows)


def test_korean_and_repeated_messages():
    a = [C.Row(i + 1, "a", T0 + timedelta(minutes=i), t) for i, t in enumerate(["네", "서연씨 어제 왔어요", "네", "ㅋㅋ"])]
    b = [C.Row(i + 1, "a", T0 + timedelta(minutes=i), t) for i, t in enumerate(["네", "서연씨 어제 왔어요", "네", "ㅋㅋ"])]
    assert {r["status"] for r in C.compare(a, b)} == {C.IDENTICAL}  # repeated "네" aligned between anchors


def test_large_gaps_fall_back_to_matching_by_time():
    a = side_a(30)
    rows = C.compare(a, [C.Row(r.seq, r.sender, r.at, r.text + "!") for r in a], C.Settings(max_cells=10))
    assert {r["status"] for r in rows} == {C.TEXT}
