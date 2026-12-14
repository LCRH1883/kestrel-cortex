"""Checks inside one export: times that go backwards, duplicates and unusual silences, on synthetic chats."""

from datetime import datetime, timedelta

import pytest

from caseorg_core.chats.services import integrity

from .test_api import VAN, chat_base, client, process, source_for, upload, user  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db
NB = " "
START = datetime(2024, 10, 13, 9, 0)


def line(at: datetime, n: int, text: str | None = None, sender: str | None = None) -> str:
    hour = at.hour % 12 or 12
    stamp = f"{at:%Y-%m-%d}, {hour}:{at.minute:02d}{NB}{'a.m.' if at.hour < 12 else 'p.m.'}"
    return f"{stamp} - {sender or ('Alex Doe' if n % 2 else 'Sam Lee')}: {text or f'Message {n} about the lease keys'}"


def chat(client, lines: list[str]) -> str:
    result = upload(client, "\n".join(lines) + "\n", name="chat.txt", timezone=VAN)
    process(source_for(result["label"]))
    return result["label"]


def flags(client, label, code="C1"):
    resp = client.get(f"{chat_base(label, code)}/integrity")
    assert resp.status_code == 200, resp.content
    return resp.json()


def test_a_clean_chat_has_no_flags(client):
    label = chat(client, [line(START + timedelta(minutes=5 * n), n) for n in range(1, 31)])
    d = flags(client, label)
    assert d["flags"] == [] and d["messages"] == 30 and d["counts"] == {"backwards": 0, "duplicate": 0, "silence": 0}
    assert [r["kind"] for r in d["rules"]] == ["backwards", "duplicate", "silence"]
    assert all(r["text"] for r in d["rules"])
    assert "not conclusions" in d["note"]


def test_backwards_time_duplicates_and_a_long_silence_are_flagged(client):
    times = [START + timedelta(minutes=5 * n) for n in range(1, 31)]
    lines = [line(t, n) for n, t in enumerate(times, 1)]
    lines[9] = line(times[9] - timedelta(minutes=30), 10)  # message 10 is timed before message 9
    lines.insert(20, lines[19])  # message 21 repeats message 20
    later = START + timedelta(days=4)
    lines += [line(later + timedelta(minutes=5 * n), 40 + n) for n in range(3)]  # four days of silence before 32
    d = flags(client, chat(client, lines))
    got = {(f["kind"], f["seq"], f["earlier_seq"]) for f in d["flags"]}
    assert got == {("backwards", 10, 9), ("duplicate", 21, 20), ("silence", 32, 31)}
    by = {f["kind"]: f for f in d["flags"]}
    assert by["backwards"]["label"] == "Time goes backwards"
    assert "25 minutes before message 9" in by["backwards"]["detail"]
    assert "same sender, time (to the minute) and text" in by["duplicate"]["detail"]
    assert by["silence"]["detail"].startswith("3 days 21 hours")
    assert "unusual for this chat" in by["silence"]["detail"]
    rule = next(r for r in d["rules"] if r["kind"] == "silence")
    assert rule["checked"] and rule["usual_seconds"] == 300 and rule["limit_seconds"] == 86400
    assert "(5 minutes)" in rule["text"] and "For this chat that is 1 day." in rule["text"]
    assert d["counts"]["silence"] == 1


def test_same_words_from_someone_else_or_at_another_time_are_not_duplicates(client):
    t = START
    label = chat(client, [line(t, 1, "ok", "Alex Doe"), line(t, 2, "ok", "Sam Lee"),
                          line(t + timedelta(minutes=1), 3, "ok", "Alex Doe"),
                          line(t + timedelta(minutes=1), 4, "something else", "Sam Lee"),
                          line(t + timedelta(minutes=1), 5, "OK ", "Alex Doe")])
    d = flags(client, label)
    assert [(f["kind"], f["seq"], f["earlier_seq"]) for f in d["flags"]] == [("duplicate", 5, 3)]
    assert "2 messages before it" in d["flags"][0]["detail"]
    silence = next(r for r in d["rules"] if r["kind"] == "silence")
    assert silence["checked"] is False and "too few" in silence["text"]


def test_integrity_is_scoped_to_the_proceeding(client):
    label = chat(client, [line(START, 1), line(START + timedelta(minutes=1), 2)])
    assert client.get(f"{chat_base(label, 'C2')}/integrity").status_code == 404


def test_the_silence_rule_needs_enough_gaps_and_names_its_limit():
    assert integrity.usual_gap([60.0] * 19) is None
    assert integrity.usual_gap([60.0] * 19 + [7200.0]) == 60.0  # one long silence does not move what is usual
    assert integrity.usual_gap([60.0] * 17 + [7200.0] * 3) == 7200.0
    assert integrity.span(3 * 86400 + 4 * 3600 + 5) == "3 days 4 hours" and integrity.span(61) == "1 minute 1 second"
