"""Audio and video evidence (plan CF8): detection, the reader's note, and the transcript run.

The speech engine is a fake and the model files are a few invented bytes: nothing is downloaded or decoded."""

import hashlib
import io
import wave
from pathlib import Path

import pytest

from caseorg_core.chats.services import speech_engine, speech_models
from caseorg_core.documents import detect, fixtures, media_transcribe
from caseorg_core.documents import media_type as content_type
from caseorg_core.documents.models import DocumentVersion, MediaTranscript, MediaTranscriptJob
from caseorg_core.extraction.models import ExtractionRun

from .tests import client, upload  # noqa: F401 (fixture)

Kind = DocumentVersion.Kind
MODEL_FILES = {"config.json": b"{}", "model.bin": b"synthetic weights " * 40, "tokenizer.json": b'{"t": 1}',
               "vocabulary.txt": b"a\nb\n"}
SEGMENTS = [(0.0, 2.0, "The meeting starts"), (6.0, 14.5, "the heron landed on the dock")]
WORDS = [[(0.0, 0.6, "The"), (0.6, 1.3, "meeting"), (1.3, 2.0, "starts")],
         [(6.0, 7.0, "the"), (7.0, 8.5, "heron"), (8.5, 10.0, "landed"), (10.0, 11.0, "on"), (11.0, 12.0, "the"),
          (12.0, 14.5, "dock")]]


def wav(seconds: float = 0.25) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(bytes(range(256)) * int(8000 * 2 * seconds / 256))
    return out.getvalue()


# ------------------------------------------------------------------ detection


@pytest.mark.parametrize("name,found,kind,media", [
    ("call.mp3", "audio/mpeg", Kind.AUDIO, "audio/mpeg"),
    ("call.wav", "audio/x-wav", Kind.AUDIO, "audio/wav"),
    ("memo.m4a", "video/mp4", Kind.AUDIO, "audio/mp4"),  # an .m4a is often identified as mp4
    ("memo.m4a", "audio/x-m4a", Kind.AUDIO, "audio/mp4"),
    ("clip.mp4", "video/mp4", Kind.VIDEO, "video/mp4"),
    ("clip.mov", "video/quicktime", Kind.VIDEO, "video/quicktime"),
])
def test_media_kinds_are_detected(monkeypatch, tmp_path, name, found, kind, media):
    monkeypatch.setattr(content_type, "from_path", lambda path: found)
    path = tmp_path / "f"
    path.write_bytes(b"x")
    assert detect.detect(path, name) == (kind, media)


@pytest.mark.parametrize("name,found", [("notes.mp3", "text/plain"), ("clip.mp4", "application/zip"),
                                        ("voice.opus", "audio/ogg")])
def test_media_needs_both_extension_and_content(monkeypatch, tmp_path, name, found):
    monkeypatch.setattr(content_type, "from_path", lambda path: found)
    path = tmp_path / "f"
    path.write_bytes(b"x")
    with pytest.raises(detect.UnsupportedFile):
        detect.detect(path, name)


def test_a_real_wav_is_detected_as_audio(tmp_path):
    path = tmp_path / "f"
    path.write_bytes(wav())
    assert detect.detect(path, "interview.wav") == (Kind.AUDIO, "audio/wav")


# ------------------------------------------------------------------ stored as evidence; transcript run


class FakeEngine:
    name = "fake-engine"

    def __init__(self):
        self.heard: list[str] = []
        self.asked_words = None

    def available(self) -> bool:
        return True

    def transcribe(self, audio, *, model_dir, language, should_stop, words=False):
        assert (model_dir / "model.bin").is_file()
        self.heard.append(hashlib.sha256(audio.read()).hexdigest())
        self.asked_words = words
        return speech_engine.Result(language=language or "en", segments=list(SEGMENTS), duration=15.0,
                                    language_probability=None if language else 0.9, words=WORDS)


@pytest.fixture
def speech(settings, tmp_path, monkeypatch, client):
    from django.contrib.auth import get_user_model

    settings.SPEECH_MODELS_DIR = str(tmp_path / "models")
    speech_models._checked.clear()
    folder = speech_models.model_dir("small")
    folder.mkdir(parents=True)
    for name, data in MODEL_FILES.items():
        (Path(folder) / name).write_bytes(data)
    speech_models.adopt("small", get_user_model().objects.get(username="tester"))
    engine = FakeEngine()
    monkeypatch.setattr(speech_engine, "engine", engine)
    return engine


@pytest.fixture
def recording(client, isolated_vault):
    data = wav(0.5)
    resp = upload(client, data, name="interview.wav")
    assert resp.status_code == 201, resp.content
    return resp.json()["label"], data


def base(label):
    return f"/api/proceedings/C1/evidence/{label}/versions/1"


@pytest.mark.django_db(transaction=True)
def test_a_recording_is_stored_as_evidence_with_a_player_note(client, recording):
    label, data = recording
    version = DocumentVersion.objects.get(evidence_item__label=label)
    assert version.kind == Kind.AUDIO and version.blob.media_type == "audio/wav"
    run = version.extraction_runs.get()
    assert run.status == ExtractionRun.Status.UNSUPPORTED and "transcript" in run.error
    resp = client.get(f"{base(label)}/file")
    assert resp.status_code == 200 and b"".join(resp.streaming_content) == data
    ranged = client.get(f"{base(label)}/file", HTTP_RANGE="bytes=0-3")  # the player seeks with ranges
    assert ranged.status_code == 206 and b"".join(ranged.streaming_content) == data[:4]


@pytest.mark.django_db(transaction=True)
def test_transcript_run_saves_timed_words_as_a_candidate(client, recording, speech):
    label, _ = recording
    before = client.get(f"{base(label)}/transcript").json()
    assert before == {"engine_available": True, "job": None, "transcript": None}
    resp = client.post(f"{base(label)}/transcript", {"language": "en"}, format="json")
    assert resp.status_code == 202, resp.content
    job_id = resp.json()["job"]["job_id"]
    assert client.post(f"{base(label)}/transcript", {}, format="json").status_code == 409  # one run at a time
    media_transcribe.run(job_id)
    media_transcribe.run(job_id)  # a repeated task does nothing
    out = client.get(f"{base(label)}/transcript").json()
    assert out["job"]["status"] == "done"
    t = out["transcript"]
    assert t["status"] == "candidate" and t["language"] == "en" and t["duration_s"] == 0.5
    assert t["text"] == "The meeting starts the heron landed on the dock"
    assert t["segments"][1][:3] == [6.0, 14.5, "the heron landed on the dock"]
    assert t["segments"][1][3][1] == [7.0, 8.5, "heron"]
    assert len(speech.heard) == 1 and speech.asked_words is True
    row = MediaTranscript.objects.get()
    assert row.machine_text == row.text and row.model_name == "small" and row.engine == "fake-engine"


@pytest.mark.django_db(transaction=True)
def test_transcript_needs_an_installed_model_and_a_recording(client, recording, isolated_vault, settings, tmp_path,
                                                             monkeypatch):
    label, _ = recording
    settings.SPEECH_MODELS_DIR = str(tmp_path / "none")
    monkeypatch.setattr(speech_engine, "engine", FakeEngine())
    resp = client.post(f"{base(label)}/transcript", {}, format="json")
    assert resp.status_code == 409 and "No speech model" in resp.json()["detail"]
    assert not MediaTranscriptJob.objects.exists()
    pdf = upload(client, fixtures.text_pdf([["Not a recording"]]), name="a.pdf").json()
    assert client.get(f"{base(pdf['label'])}/transcript").status_code == 404


@pytest.mark.django_db(transaction=True)
def test_transcript_is_scoped_to_the_case(client, recording, speech):
    label, _ = recording
    assert client.get(f"/api/proceedings/C2/evidence/{label}/versions/1/transcript").status_code == 404
