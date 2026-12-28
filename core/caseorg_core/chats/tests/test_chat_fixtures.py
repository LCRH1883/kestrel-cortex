"""Every synthetic export in tests/fixtures/chats is read exactly as its known answers say."""

import json
import sys
import time
from pathlib import Path

import pytest

from caseorg_core.chats.parsers import engine, profiles
from caseorg_core.chats.services import parse, sources

INTEGRATION = Path(__file__).resolve().parents[4] / "tests" / "integration"
if not INTEGRATION.is_dir():  # the app image alone does not hold the repository's tests folder
    pytest.skip("The repository's tests folder is not mounted", allow_module_level=True)
sys.path.insert(0, str(INTEGRATION))

import chat_fixtures as made  # noqa: E402

ANSWERS = json.loads((made.FOLDER / "answers.json").read_text(encoding="utf-8"))


def read(path, answer) -> engine.ParseResult:
    chat = sources.open_chat_file(path)
    key, scores = parse.sniff(chat.data)
    assert key == answer["profile"], scores
    result = engine.parse(chat.data, profiles.get(key), engine.Options(
        timezone=answer["timezone"], self_name=answer["self_name"], media_names=chat.media_names))
    for m in result.messages:  # what is shown can always be found again in the original
        assert engine.hashlib.sha256(chat.data[m.byte_start:m.byte_end]).hexdigest() == m.raw_sha256
    return result


def seen(m) -> dict:
    [*files] = m.media_refs
    assert len(files) <= 1
    return {"at": m.local.isoformat() if m.local else None, "sender": m.sender, "kind": m.kind, "text": m.body,
            **({"edited": True} if m.edited else {}), **({"file": files[0]["name"], "present": files[0]["present"]} if files else {})}


def test_the_files_are_what_the_generator_makes():
    assert [name for name, data in made.files().items() if (made.FOLDER / name).read_bytes() != data] == []
    assert {p.name for p in made.FOLDER.iterdir()} - {"README.md", ".gitattributes"} == set(made.files())


@pytest.mark.parametrize("name", ANSWERS)
def test_known_answers(name):
    answer = ANSWERS[name]
    result = read(made.FOLDER / name, answer)
    assert [seen(m) for m in result.messages] == answer["messages"]
    assert len(result.messages) == answer["count"] and result.unrecognised == 0
    assert sorted(w["code"] for w in result.warnings) == answer["warnings"]
    assert {k: result.meta.get(k) for k in answer["meta"]} == answer["meta"]
    if answer["self_name"]:
        assert {m.direction for m in result.messages if m.sender == answer["self_name"]} == {"sent"}


def test_the_same_chat_exported_twice_reads_the_same_as_far_as_the_first_goes():
    first, again = (read(made.FOLDER / n, ANSWERS[n]).messages for n in (
        "whatsapp-android-canada.txt", "whatsapp-android-canada-exported-again.txt"))
    assert len(again) == len(first) + 6 and again[:len(first)] == first


def test_overlapping_teams_files_share_message_ids():
    one, two = (read(made.FOLDER / n, ANSWERS[n]).messages for n in ("teams-purview-part-1.html", "teams-purview-part-2.html"))
    ids = [m.external_id for m in one]
    both = [m for m in two if m.external_id in ids]
    assert len(both) == 4
    for m in both:
        other = one[ids.index(m.external_id)]
        assert (other.body, other.sent_at, other.handle) == (m.body, m.sent_at, m.handle)


def test_two_phones_in_different_time_zones_give_the_same_moments():
    seoul, vancouver = (read(made.FOLDER / n, ANSWERS[n]).messages for n in (
        "whatsapp-phone-in-seoul.txt", "whatsapp-phone-in-vancouver.txt"))
    assert [(m.sent_at, m.sender, m.body) for m in seoul] == [(m.sent_at, m.sender, m.body) for m in vancouver]
    assert all(a.local != b.local for a, b in zip(seoul, vancouver, strict=True))


def test_the_repeated_hour_is_flagged_on_each_message():
    name = "whatsapp-clock-change.txt"
    status = [m.tz_status for m in read(made.FOLDER / name, ANSWERS[name]).messages]
    assert status == ["ok"] + ["ambiguous"] * 4 + ["ok"] * 4


@pytest.mark.parametrize("style", ["whatsapp", "kakao", "sms", "teams"])
def test_a_very_long_chat(style, tmp_path):
    chat = made.long_chat(style)
    path = tmp_path / chat.name
    path.write_bytes(chat.data)
    started = time.monotonic()
    result = read(path, chat.answers())
    elapsed = time.monotonic() - started
    assert len(result.messages) == 20_000 and result.unrecognised == 0
    assert [(m.local, m.sender, m.body) for m in result.messages] == [(m.at, m.who, m.text) for m in chat.messages]
    assert elapsed < 60, elapsed  # catches work that grows with the square of the length
