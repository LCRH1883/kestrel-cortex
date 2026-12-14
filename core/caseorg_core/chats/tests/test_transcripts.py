"""Voice-note transcripts (C7f): the run, review, scope, search and the speech model record. The engine is a fake and
the model files are a few invented bytes: nothing is downloaded and no sound is decoded."""

import hashlib
import os

import pytest

from caseorg_core.cases.models import Proceeding
from caseorg_core.chats.models import ChatMediaFile, ChatTranscript, SpeechModel, TranscriptJob, TranscriptReview
from caseorg_core.chats.services import media_files, speech_engine, speech_models, transcribe_job, transcripts

from . import media_samples as M
from .test_api import chat_base, client, source_for, user  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db

NB = M.NB
V1, V2, VIDEO = M.VOICE, "PTT-20241013-WA0003.opus", "VID-20241013-WA0004.mp4"
CHAT = (
    f"2024-10-13, 12:06{NB}a.m. - Alex Doe: Running late\n"
    f"2024-10-13, 12:07{NB}a.m. - Sam Lee: {M.PHOTO} (file attached)\n"
    f"2024-10-13, 12:08{NB}a.m. - Sam Lee: {V1} (file attached)\n"
    f"2024-10-13, 12:09{NB}a.m. - Alex Doe: {V2} (file attached)\n"
    f"2024-10-13, 12:10{NB}a.m. - Alex Doe: {VIDEO} (file attached)\n"
)
MP4 = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + bytes(200)
FILES = {M.PHOTO: M.jpeg(10), V1: M.wav(0.25), V2: M.wav(0.5), VIDEO: MP4}
MODEL_FILES = {"config.json": b"{}", "model.bin": b"synthetic weights " * 40, "tokenizer.json": b'{"t": 1}',
               "vocabulary.txt": b"a\nb\n"}
SEGMENTS = [(0.0, 1.2, "안녕하세요"), (1.2, 2.5, "the blue heron landed")]
TEXT = "안녕하세요 the blue heron landed"


class FakeEngine:
    name = "fake-engine"

    def __init__(self):
        self.heard: list[str] = []  # sha256 of every stream it was given
        self.before = None  # called with the number of this call, before it answers
        self.error = None

    def available(self) -> bool:
        return True

    def transcribe(self, audio, *, model_dir, language, should_stop):
        assert (model_dir / "model.bin").is_file()
        self.heard.append(hashlib.sha256(audio.read()).hexdigest())
        if self.before:
            self.before(len(self.heard))
        if should_stop():
            raise speech_engine.Stopped()
        if self.error:
            raise self.error
        return speech_engine.Result(language=language or "ko", segments=list(SEGMENTS), duration=2.5,
                                    language_probability=None if language else 0.97)


@pytest.fixture
def models_root(settings, tmp_path):
    settings.SPEECH_MODELS_DIR = str(tmp_path / "models")
    speech_models._checked.clear()
    return tmp_path / "models"


@pytest.fixture
def speech(models_root, monkeypatch, user):
    """A speech model 'installed' from invented files, and the fake engine."""
    folder = speech_models.model_dir("small")
    folder.mkdir(parents=True)
    for name, data in MODEL_FILES.items():
        (folder / name).write_bytes(data)
    speech_models.adopt("small", user)
    engine = FakeEngine()
    monkeypatch.setattr(speech_engine, "engine", engine)
    monkeypatch.setattr(transcribe_job, "CHECK_EVERY_S", 0)
    return engine


@pytest.fixture
def chat(client):
    label = M.import_zip(client, M.make_zip(FILES, chat=CHAT))
    assert M.index(label) == "done"
    return label


def media(label, name) -> ChatMediaFile:
    return ChatMediaFile.objects.get(source=source_for(label), name=name)


def start(client, label, expect=202, **body):
    resp = client.post(f"{chat_base(label)}/transcripts/start", body, format="json")
    assert resp.status_code == expect, resp.content
    return resp.json()


def listed(client, label):
    resp = client.get(f"{chat_base(label)}/transcripts")
    assert resp.status_code == 200, resp.content
    return resp.json()


def transcribed(client, label, **body) -> dict:
    transcribe_job.run(start(client, label, **body)["job_id"])
    return listed(client, label)


# ------------------------------------------------------------------ the run


def test_voice_notes_are_transcribed_and_segments_stored(client, chat, speech):
    before = listed(client, chat)
    assert before["counts"]["voice_notes"] == 2 and before["counts"]["videos"] == 1
    assert before["counts"]["voice_missing"] == 2 and before["model"] == "small" and before["transcripts"] == []
    out = transcribed(client, chat)
    job = out["job"]
    assert job["status"] == "done" and (job["done"], job["total"]) == (2, 2) and job["problems"] == []
    model = SpeechModel.objects.get(name="small")
    by_media = {t["media"]: t for t in out["transcripts"]}
    assert set(by_media) == {media(chat, V1).id, media(chat, V2).id}  # voice notes only: the video was not asked for
    t = by_media[media(chat, V1).id]
    assert t["status"] == "candidate" and t["status_label"] == "Not checked"
    assert t["text"] == TEXT and t["machine_text"] == TEXT and t["corrected"] is False
    assert t["segments"] == [[0.0, 1.2, "안녕하세요"], [1.2, 2.5, "the blue heron landed"]]
    assert t["language"] == "ko" and t["language_set"] is False
    assert t["engine"] == "fake-engine" and t["model"] == "small" and t["model_sha256"] == model.sha256
    assert t["audio_sha256"] == media(chat, V1).sha256 == hashlib.sha256(FILES[V1]).hexdigest()
    assert sorted(speech.heard) == sorted(hashlib.sha256(FILES[n]).hexdigest() for n in (V1, V2))
    assert out["counts"]["voice_missing"] == 0 and out["counts"]["video_missing"] == 1
    assert out["counts"]["candidate"] == 2


def test_rerun_adds_nothing_and_video_only_when_asked(client, chat, speech):
    transcribed(client, chat)
    again = start(client, chat, expect=400)
    assert "already has a transcript" in again["detail"] and len(speech.heard) == 2
    out = transcribed(client, chat, include_video=True)  # only the video is still missing
    assert out["job"]["status"] == "done" and (out["job"]["done"], out["job"]["total"]) == (3, 3)
    assert len(speech.heard) == 3 and speech.heard[-1] == hashlib.sha256(MP4).hexdigest()
    assert ChatTranscript.objects.count() == 3
    assert start(client, chat, expect=400, media_ids=[media(chat, V1).id])["detail"].startswith("Nothing to do")
    assert start(client, chat, expect=400, media_ids=[media(chat, M.PHOTO).id])["detail"].startswith("Only voice")
    assert start(client, chat, expect=404, media_ids=[999999])["detail"] == "No such file in this chat."


def test_one_file_and_a_language_set_by_hand(client, chat, speech):
    one = media(chat, V2)
    out = transcribed(client, chat, media_ids=[one.id], language="EN")
    (t,) = out["transcripts"]
    assert t["media"] == one.id and t["language"] == "en" and t["language_set"] is True
    assert out["job"]["total"] == 1 and out["counts"]["voice_missing"] == 1
    assert start(client, chat, expect=400, language="english")["detail"].startswith("Give the language")
    # The same file again with the language detected is another transcript; the newest is the one shown.
    out = transcribed(client, chat, media_ids=[one.id], again=True)
    (t,) = [x for x in out["transcripts"] if x["media"] == one.id]
    assert t["language"] == "ko" and t["others"] == 1 and ChatTranscript.objects.filter(media=one).count() == 2


def test_stop_and_resume(client, chat, speech):
    job_id = start(client, chat)["job_id"]
    base = chat_base(chat)

    def stop_during_the_second(n):
        if n == 2:
            assert client.post(f"{base}/transcripts/cancel").json()["cancel_requested"] is True

    speech.before = stop_during_the_second
    transcribe_job.run(job_id)
    speech.before = None
    job = listed(client, chat)["job"]
    assert job["status"] == "cancelled" and (job["done"], job["total"]) == (1, 2)
    assert ChatTranscript.objects.count() == 1  # the file being worked on is not half-saved
    transcribe_job.run(job_id)  # a repeated task does nothing
    assert len(speech.heard) == 2
    out = transcribed(client, chat)  # starting again only does the one that is missing
    assert out["job"]["status"] == "done" and (out["job"]["done"], out["job"]["total"]) == (2, 2)
    assert len(speech.heard) == 3 and ChatTranscript.objects.count() == 2
    assert client.post(f"{base}/transcripts/cancel").status_code == 409


def test_a_queued_run_stops_at_once_and_only_one_run_at_a_time(client, chat, speech):
    job_id = start(client, chat)["job_id"]
    assert start(client, chat, expect=409)["detail"].startswith("A transcription run")
    assert client.post(f"{chat_base(chat)}/transcripts/cancel").json()["status"] == "cancelled"
    transcribe_job.run(job_id)
    assert not speech.heard and TranscriptJob.objects.get(job_id=job_id).status == "cancelled"


def test_a_long_chat_goes_on_in_a_follow_up_task(client, chat, speech):
    job_id = start(client, chat)["job_id"]
    transcribe_job.run(job_id, budget_s=-1)  # the time for one task is used up after the first file
    job = TranscriptJob.objects.get(job_id=job_id)
    assert job.status == "running" and job.done == 1 and len(speech.heard) == 1
    transcribe_job.run(job_id)  # a second first task does nothing while it is running
    assert len(speech.heard) == 1
    transcribe_job.run(job_id, follow_up=True)
    job.refresh_from_db()
    assert job.status == "done" and job.done == 2 and len(speech.heard) == 2


def test_a_file_that_cant_be_read_is_skipped_and_listed(client, chat, speech, monkeypatch):
    real = media_files.open_media

    def drive_unplugged(m):
        if m.name == V1:
            raise OSError("volume not mounted")
        return real(m)

    monkeypatch.setattr(media_files, "open_media", drive_unplugged)
    out = transcribed(client, chat)
    job = out["job"]
    assert job["status"] == "done" and (job["done"], job["total"]) == (1, 2)
    (problem,) = job["problems"]
    assert problem["name"] == V1 and problem["media"] == media(chat, V1).id
    assert problem["reason"].startswith("The stored file can't be read")
    assert [t["media"] for t in out["transcripts"]] == [media(chat, V2).id] and len(speech.heard) == 1
    monkeypatch.setattr(media_files, "open_media", real)  # the drive is back: only the missing file is done
    out = transcribed(client, chat)
    assert out["job"]["problems"] == [] and out["counts"]["voice_missing"] == 0 and len(speech.heard) == 2


def test_sound_that_cant_be_decoded_and_a_changed_file_are_listed(client, chat, speech, monkeypatch):
    speech.error = speech_engine.SpeechError("No sound could be read from this file.")
    out = transcribed(client, chat, media_ids=[media(chat, V1).id])
    assert out["job"]["status"] == "done" and out["job"]["problems"][0]["reason"].startswith("No sound")
    speech.error = None
    ChatMediaFile.objects.filter(id=media(chat, V2).id).update(sha256="0" * 64)
    out = transcribed(client, chat, media_ids=[media(chat, V2).id])
    assert out["job"]["problems"][0]["reason"] == "The file read from the export is not the one that was listed."
    assert ChatTranscript.objects.count() == 0


def test_no_model_or_changed_model_files_refuse_the_run(client, chat, speech):
    folder = speech_models.model_dir("small")
    (folder / "model.bin").write_bytes(b"other bytes of another length")
    speech_models._checked.clear()
    assert "not the ones that were recorded" in start(client, chat, expect=409)["detail"]
    client.post("/api/settings/speech-models/small/remove")
    assert "No speech model is installed" in start(client, chat, expect=409)["detail"]
    assert not folder.exists() and not speech.heard


# ------------------------------------------------------------------ review


def test_correction_is_kept_beside_the_machine_text(client, chat, speech, user):
    out = transcribed(client, chat)
    t = out["transcripts"][0]
    url = f"{chat_base(chat)}/transcripts/{t['id']}"
    fixed = client.post(f"{url}/text", {"text": "  안녕하세요, the blue heron landed.  "}, format="json").json()
    assert fixed["text"] == "안녕하세요, the blue heron landed." and fixed["machine_text"] == TEXT
    assert fixed["corrected"] is True and fixed["status"] == "candidate" and fixed["segments"] == t["segments"]
    checked = client.post(f"{url}/decide", {"status": "checked"}, format="json").json()
    assert checked["status"] == "checked" and checked["status_label"] == "Checked"
    assert checked["decided_by"] == user.get_username() and checked["decided_at"]
    rejected = client.post(f"{url}/decide", {"status": "rejected"}, format="json").json()
    assert rejected["status"] == "rejected"
    again = client.post(f"{url}/text", {"text": "Second correction", "checked": True}, format="json").json()
    assert again["status"] == "checked" and again["machine_text"] == TEXT
    log = client.get(url).json()["reviews"]
    assert [(r["old_status"], r["status"]) for r in log] == [
        ("candidate", "candidate"), ("candidate", "checked"), ("checked", "rejected"), ("rejected", "checked")]
    assert log[0]["old_text"] == TEXT and log[0]["new_text"] == "안녕하세요, the blue heron landed."
    assert log[3]["new_text"] == "Second correction" and all(r["decided_by"] == user.get_username() for r in log)
    assert client.post(f"{url}/text", {"text": "   "}, format="json").status_code == 400
    assert client.post(f"{url}/decide", {"status": "approved"}, format="json").status_code == 400
    review = TranscriptReview.objects.first()
    review.new_text = "changed"
    with pytest.raises(ValueError):
        review.save()
    with pytest.raises(ValueError):
        review.delete()


def test_a_rejected_transcript_is_not_asked_of_the_same_model_again(client, chat, speech):
    out = transcribed(client, chat)
    for t in out["transcripts"]:
        client.post(f"{chat_base(chat)}/transcripts/{t['id']}/decide", {"status": "rejected"}, format="json")
    out = listed(client, chat)
    assert out["counts"]["rejected"] == 2 and out["counts"]["voice_missing"] == 0
    assert start(client, chat, expect=400)["detail"].startswith("Nothing to do")
    # A file whose transcript was rejected is still to do for a model that has not tried it.
    assert not transcripts.covered(list(ChatTranscript.objects.all()[:1]), "f" * 64, "")
    assert transcripts.checked_by_message(Proceeding.objects.get(code="C1"), source_for(chat)) == {}


def test_checked_transcripts_by_message_for_a_fixed_copy(client, chat, speech):
    out = transcribed(client, chat)
    t = next(x for x in out["transcripts"] if x["media"] == media(chat, V1).id)
    client.post(f"{chat_base(chat)}/transcripts/{t['id']}/decide", {"status": "checked"}, format="json")
    by_message = transcripts.checked_by_message(Proceeding.objects.get(code="C1"), source_for(chat))
    assert list(by_message) == [3] and by_message[3][0]["name"] == V1 and by_message[3][0]["model"] == "small"


# ------------------------------------------------------------------ scope, search, comparison


def test_another_case_gets_404(client, chat, speech):
    out = transcribed(client, chat)
    t = out["transcripts"][0]["id"]
    other = chat_base(chat, "C2")
    assert client.get(f"{other}/transcripts").status_code == 404
    assert client.post(f"{other}/transcripts/start", {}, format="json").status_code == 404
    assert client.post(f"{other}/transcripts/cancel").status_code == 404
    assert client.get(f"{other}/transcripts/{t}").status_code == 404
    assert client.post(f"{other}/transcripts/{t}/text", {"text": "x"}, format="json").status_code == 404
    assert client.post(f"{other}/transcripts/{t}/decide", {"status": "checked"}, format="json").status_code == 404
    assert ChatTranscript.objects.get(id=t).status == "candidate" and TranscriptJob.objects.count() == 1
    # A transcript is only found through its own chat.
    second = M.import_zip(client, M.make_zip({V1: M.wav(0.75)}, chat=CHAT), name="other.zip")
    assert client.get(f"{chat_base(second)}/transcripts/{t}").status_code == 404
    assert client.post(f"{chat_base(second)}/transcripts/{t}/decide", {"status": "checked"},
                       format="json").status_code == 404


def test_transcripts_are_searched_as_transcripts_never_as_message_text(client, chat, speech):
    transcribed(client, chat)
    found = client.get("/api/proceedings/C1/search", {"q": "blue heron"}).json()["results"]
    hits = [r for r in found if r["kind"] == "chat_transcript"]
    assert len(hits) == 2 and {h["title"] for h in hits} == {f"Transcript of {V1}", f"Transcript of {V2}"}
    hit = next(h for h in hits if h["title"].endswith(V1))
    assert hit["label"] == chat and hit["url"] == f"/c/C1/chats/{chat}?v=1&gen={source_for(chat).current_run.generation}&msg=3"
    assert hit["snippet"].startswith("Transcript · small · not checked: ")
    assert not [r for r in found if r["kind"] != "chat_transcript" and "heron" in (r.get("excerpt") or "")]
    elsewhere = client.get("/api/proceedings/C2/search", {"q": "blue heron"}).json()["results"]
    assert not [r for r in elsewhere if r["kind"] == "chat_transcript"]
    messages = client.get(f"{chat_base(chat)}/messages", {"q": "heron"}).json()
    assert messages["messages"] == []  # the message search reads messages only
    for t in ChatTranscript.objects.all():
        transcripts.decide(transcript_id=t.id, status="rejected", user=None)
    found = client.get("/api/proceedings/C1/search", {"q": "blue heron"}).json()["results"]
    assert not [r for r in found if r["kind"] == "chat_transcript"]


def test_the_comparison_ignores_transcripts(client, chat, speech):
    other = M.import_zip(client, M.make_zip({**FILES, V2: M.wav(0.75)}, chat=CHAT), name="theirs.zip")
    assert M.index(other) == "done"
    args = {"a": chat, "b": other}
    before = client.get("/api/proceedings/C1/chats/compare", args)
    assert before.status_code == 200, before.content
    transcribed(client, chat)
    assert client.get("/api/proceedings/C1/chats/compare", args).json() == before.json()


# ------------------------------------------------------------------ the real engine, only where a model is present


def test_real_tiny_model_if_present(client, chat, settings, user):
    """Runs only with faster-whisper installed and SPEECH_TEST_MODELS_DIR naming a models folder that holds
    ``faster-whisper/tiny``. The sound is the synthetic tone of the samples: what matters is that it is decoded,
    run through the model and saved with the model's sha256."""
    root = os.environ.get("SPEECH_TEST_MODELS_DIR")
    if not root or not speech_engine.FasterWhisperEngine().available():
        pytest.skip("no real speech model on this machine")
    settings.SPEECH_MODELS_DIR = root
    speech_models._checked.clear()
    if not (speech_models.model_dir("tiny") / "model.bin").is_file():
        pytest.skip("no real speech model on this machine")
    row = speech_models.adopt("tiny", user)
    out = transcribed(client, chat, model="tiny", media_ids=[media(chat, V2).id])
    assert out["job"]["status"] == "done" and out["job"]["problems"] == [], out["job"]
    (t,) = out["transcripts"]
    assert t["engine"] == "faster-whisper" and t["model"] == "tiny" and t["model_sha256"] == row.sha256
    assert isinstance(t["segments"], list) and t["language"]
