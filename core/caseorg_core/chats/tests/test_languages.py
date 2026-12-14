"""The language of each message: detection (lingua when it is installed, else "not available"), the rows beside the
messages, the filter, and the translation run leaving out what is already in the layer's language. All text is
invented; nothing leaves the test."""

import json

import pytest

from caseorg_core.chats.models import ChatMessage, ChatTranslation, MessageLanguage, TranslationJob
from caseorg_core.chats.services import imports, language_detect, languages, translate_job

from . import samples as S
from .test_api import VAN, chat_base, client, process, source_for, upload, user  # noqa: F401  (fixtures)
from .test_assist import answers, local_ai  # noqa: F401  (fixtures)
from .test_translations import make_layer, progress, start

pytestmark = pytest.mark.django_db

TEXTS = [
    "See you tomorrow at the station",  # 1 English
    "내일 역에서 만나요",  # 2 Korean
    "회의는 세 시에 시작합니다 please bring the signed contract",  # 3 both
    "ok",  # 4 too short
    "😀😀 ㅋㅋㅋ",  # 5 emoji and laughter
    "https://example.com/a/long/path/of/words see",  # 6 a link
    "Kim Min Su",  # 7 a name
    "12345 67890",  # 8 numbers
    "The invoice was sent on Monday morning",  # 9 English
]
CHAT = "".join(f"2024-10-13, 1:{i:02d}{S.NB}p.m. - {'Alex Doe' if i % 2 else 'Sam Lee'}: {t}\n"
               for i, t in enumerate(TEXTS))
EXPECTED = {1: ["en"], 2: ["ko"], 3: ["ko", "en"], 9: ["en"]}


class FakeDetector:
    """Hangul is Korean, anything else English, always sure. ``calls`` counts the texts it was asked about."""

    name = "fake-detector"

    def __init__(self):
        self.calls = 0

    def available(self) -> bool:
        return True

    def version(self) -> str:
        return "1"

    def known(self, codes):
        return tuple(sorted(codes))

    def confidences(self, text, languages):
        self.calls += 1
        korean = any("가" <= ch <= "힣" for ch in text)
        return [("ko", 1.0), ("en", 0.0)] if korean else [("en", 1.0), ("ko", 0.0)]


class NoDetector(FakeDetector):
    def available(self) -> bool:
        return False

    def confidences(self, text, languages):
        raise AssertionError("the detector is not installed")


@pytest.fixture
def detector(monkeypatch):
    fake = FakeDetector()
    monkeypatch.setattr(language_detect, "engine", fake)
    return fake


@pytest.fixture
def chat(client):
    result = upload(client, CHAT, timezone=VAN, self_name="Sam Lee")
    process(source_for(result["label"]))
    return result["label"]


def detected(label) -> dict[int, list[str]]:
    source = source_for(label)
    assert languages.run(source.id) == "done"
    return languages.by_seq(source.current_run_id, range(1, 50))


def messages(client, label, **params):
    got = client.get(f"{chat_base(label)}/messages", params)
    assert got.status_code == 200, got.content
    return got.json()


# ------------------------------------------------------------------ the detector itself


def test_lingua_tells_korean_english_and_mixed_and_never_guesses_short_text():
    pytest.importorskip("lingua")
    engine = language_detect.LinguaEngine()
    assert engine.available() and engine.version()
    both = language_detect.configured()
    assert both == ("en", "ko")
    found = [language_detect.detect(t, both) for t in TEXTS]
    assert [f.language for f in found] == ["en", "ko", "mul", "", "", "", "", "", "en"]
    assert found[2].parts == ("ko", "en") and found[0].confidence >= language_detect.MIN_CONFIDENCE
    assert found[3] == language_detect.UNKNOWN
    # A language the chat is translated into is told apart too; one the detector does not know is ignored.
    three = language_detect.configured(("fr-CA", "xx", "not a code"))
    assert three == ("en", "fr", "ko")
    assert language_detect.detect("On se voit demain matin à la gare centrale", three).language == "fr"


def test_what_is_not_text_is_left_out_and_short_text_is_unknown(detector):
    words = language_detect.words_by_script("Mail sam@example.com or @sam, see https://example.com 내일 3시 ㅋㅋ 😀")
    assert words == {"LATIN": ["Mail", "or", "see"], "HANGUL": ["내일", "시"]}
    both = ("en", "ko")
    for short in ("", "ok", "네", "김민수", "Kim Min Su", "lol haha", "10:30?", "👍"):
        assert language_detect.detect(short, both) == language_detect.UNKNOWN, short
    assert detector.calls == 0  # the detector is not even asked
    assert language_detect.detect("안녕하세요", both).language == "ko"
    assert language_detect.detect("thanks for the update today", both).language == "en"
    # Not sure enough is unknown too.
    detector.confidences = lambda text, langs: [("en", 0.6), ("ko", 0.4)]
    assert language_detect.detect("thanks for the update today", both) == language_detect.UNKNOWN


def test_settings_add_languages(detector, settings):
    settings.CHAT_LANGUAGES = "fr, ja;EN"
    assert language_detect.configured(("de-CH",)) == ("de", "en", "fr", "ja", "ko")


# ------------------------------------------------------------------ rows beside the messages


def test_rows_are_written_beside_the_messages_and_nothing_is_edited(client, chat, detector):
    source = source_for(chat)
    before = list(ChatMessage.objects.filter(run=source.current_run).order_by("seq").values())
    assert detected(chat) == EXPECTED
    assert list(ChatMessage.objects.filter(run=source.current_run).order_by("seq").values()) == before
    rows = {r.seq: r for r in MessageLanguage.objects.filter(run=source.current_run)}
    assert len(rows) == 9 and rows[4].language == "" and rows[3].language == "mul" and rows[3].parts == "ko,en"
    assert (rows[2].detector, rows[2].detector_version, rows[2].candidates) == ("fake-detector", "1", "en,ko")
    assert rows[2].raw_sha256 == before[1]["raw_sha256"] and rows[2].confidence == 1.0
    # Running it again adds nothing and asks nothing.
    asked = detector.calls
    assert languages.run(source.id) == "done" and detector.calls == asked
    assert MessageLanguage.objects.count() == 9
    # The messages carry their language as a word-able code; unknown ones carry none.
    shown = {m["seq"]: m["languages"] for m in messages(client, chat)["messages"]}
    assert shown == {**{n: [] for n in range(1, 10)}, **EXPECTED}

    out = client.get(f"{chat_base(chat)}/languages").json()
    assert out["available"] and out["languages"] == ["en", "ko"] and not out["stale"]
    assert (out["total"], out["detected"], out["pending"], out["mixed"], out["unknown"]) == (9, 9, 0, 1, 5)
    assert out["counts"] == [{"language": "en", "count": 2}, {"language": "ko", "count": 1}]


def test_language_filter_in_the_chat(client, chat, detector):
    detected(chat)
    seqs = lambda **p: [m["seq"] for m in messages(client, chat, **p)["messages"]]  # noqa: E731
    assert seqs(language="ko") == [2, 3] and seqs(language="en") == [1, 3, 9]  # a mixed message is in both
    assert seqs(language="mul") == [3] and seqs(language="unknown") == [4, 5, 6, 7, 8]
    assert seqs(language="en", q="invoice") == [9] and seqs(language="fr") == []
    assert seqs(q="station") == [1]  # the message search itself is unchanged
    assert client.get(f"{chat_base(chat)}/messages", {"language": "English!"}).status_code == 400


def test_a_long_chat_goes_on_in_a_follow_up_task_and_a_reread_gets_its_own_rows(client, chat, detector,
                                                                                monkeypatch):
    source, queued = source_for(chat), []
    monkeypatch.setattr(languages, "BATCH", 4)
    monkeypatch.setattr(languages, "_enqueue", queued.append)
    ticks = iter([0, 0, 0, 100, 100])
    monkeypatch.setattr(languages, "clock", lambda: next(ticks, 100))
    assert languages.run(source.id, budget_s=50) == "continuing" and queued == [source.id]
    assert MessageLanguage.objects.count() == 8
    monkeypatch.setattr(languages, "clock", lambda: 0)
    assert languages.run(source.id) == "done" and MessageLanguage.objects.count() == 9

    first = source.current_run_id
    imports.reparse(source)
    process(source)
    source.refresh_from_db()
    assert source.current_run_id != first
    assert client.get(f"{chat_base(chat)}/languages").json()["pending"] == 9
    queued.clear()
    assert client.post(f"{chat_base(chat)}/languages").status_code == 202
    assert languages.run(source.id) == "done"
    assert MessageLanguage.objects.filter(run_id=source.current_run_id).count() == 9
    assert MessageLanguage.objects.filter(run_id=first).count() == 9  # the earlier reading keeps its own


def test_another_set_of_languages_is_worked_out_again(client, chat, detector):
    detected(chat)
    asked = detector.calls
    make_layer(client, chat, method="manual", target_language="fr-CA")  # a new language to tell apart
    out = client.get(f"{chat_base(chat)}/languages").json()
    assert out["languages"] == ["en", "fr", "ko"] and out["stale"]
    assert detected(chat) == EXPECTED and detector.calls == 2 * asked
    assert set(MessageLanguage.objects.values_list("candidates", flat=True)) == {"en,fr,ko"}
    assert not client.get(f"{chat_base(chat)}/languages").json()["stale"]


def test_without_the_detector_it_is_not_available_and_nothing_breaks(client, chat, monkeypatch, local_ai, answers,
                                                                     django_capture_on_commit_callbacks):
    monkeypatch.setattr(language_detect, "engine", NoDetector())
    source = source_for(chat)
    assert languages.run(source.id) == "unavailable" and not MessageLanguage.objects.exists()
    out = client.get(f"{chat_base(chat)}/languages").json()
    assert not out["available"] and out["version"] == "" and (out["detected"], out["pending"]) == (0, 9)
    assert client.post(f"{chat_base(chat)}/languages").status_code == 409
    assert all(m["languages"] == [] for m in messages(client, chat)["messages"])
    assert messages(client, chat, language="ko")["messages"] == []
    # A translation run sends every message, as before.
    layer = make_layer(client, chat)
    assert layer["same_language"] == 0
    answers.append(json.dumps({"translations": {str(n): f"EN {n}" for n in range(1, 10)}}))
    translate_job.run(start(client, chat, layer, django_capture_on_commit_callbacks))
    job = progress(client, chat, layer)["job"]
    assert (job["status"], job["done"], job["total"], job["same_language"]) == ("done", 9, 9, 0)


def test_the_real_package_missing_means_not_available(monkeypatch):
    monkeypatch.setattr(language_detect.importlib.util, "find_spec", lambda name: None)
    engine = language_detect.LinguaEngine()
    assert not engine.available()
    monkeypatch.setattr(language_detect, "engine", engine)
    assert language_detect.configured(("fr",)) == ("en", "fr", "ko")


def test_another_case_gets_404(client, chat, detector):
    detected(chat)
    other = chat_base(chat, "C2")
    assert client.get(f"{other}/languages").status_code == 404
    assert client.post(f"{other}/languages").status_code == 404
    assert client.get(f"{other}/messages", {"language": "ko"}).status_code == 404


# ------------------------------------------------------------------ the translation run


def test_the_translation_run_does_not_send_messages_already_in_the_target_language(
        client, chat, detector, local_ai, answers, django_capture_on_commit_callbacks):
    detected(chat)
    layer = make_layer(client, chat)  # into English: messages 1 and 9 are English already
    assert (layer["total"], layer["same_language"]) == (9, 2)
    rest = [2, 3, 4, 5, 6, 7, 8]  # Korean, mixed and unknown are sent
    answers.append(json.dumps({"translations": {str(n): f"EN {n}" for n in rest}}))
    job_id = start(client, chat, layer, django_capture_on_commit_callbacks)
    translate_job.run(job_id)
    job = progress(client, chat, layer)["job"]
    assert (job["status"], job["done"], job["total"], job["same_language"]) == ("done", 7, 7, 2)
    assert job["problems"] == [] and job["skipped"] is None
    sent = json.loads(answers.prompts[0][1])
    assert [m["n"] for m in sent["translate"]] == rest
    assert sorted(ChatTranslation.objects.filter(layer_id=layer["id"]).values_list("seq", flat=True)) == rest
    # Nothing is left, and the refusal says why two messages have no translation.
    again = client.post(f"{chat_base(chat)}/translations/{layer['id']}/start")
    assert again.status_code == 400 and "2 already in the layer's language are not sent" in again.json()["detail"]
    # A translation can still be typed for one of them; it then counts as translated, not as left out.
    typed = client.post(f"{chat_base(chat)}/translations/{layer['id']}/text", {"seq": 1, "text": "Same"}, format="json")
    assert typed.status_code == 200
    assert translate_job._load(TranslationJob.objects.get(job_id=job_id).layer, "local_ai")[3] == 1

    # Into Korean, the Korean message stays and the English ones go; they are still there as context.
    korean = make_layer(client, chat, target_language="ko")
    assert korean["same_language"] == 1
    answers.append(json.dumps({"translations": {str(n): f"KO {n}" for n in (1, 3, 4, 5, 6, 7, 8, 9)}}))
    translate_job.run(start(client, chat, korean, django_capture_on_commit_callbacks))
    sent = json.loads(answers.prompts[1][1])
    assert 2 not in [m["n"] for m in sent["translate"]]
    assert progress(client, chat, korean)["job"]["same_language"] == 1
