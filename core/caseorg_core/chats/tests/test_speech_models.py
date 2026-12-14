"""Speech models (C7f): offered, downloaded only on request, each file's sha256 recorded, a download that goes on
where it stopped. The download site is a fake that serves a few invented bytes: nothing is fetched from anywhere."""

import hashlib

import pytest

from caseorg_core.chats.models import SpeechModel
from caseorg_core.chats.services import speech_models
from caseorg_core.chats.services.speech_fetch import ModelError, RemoteFile

from .test_api import client, user  # noqa: F401  (fixtures)
from .test_transcripts import MODEL_FILES, models_root  # noqa: F401  (fixture)

pytestmark = pytest.mark.django_db


class FakeSite:
    """A download site that serves invented files, counts what it is asked, and can break."""

    def __init__(self, files=None, stated=None):
        self.files = dict(MODEL_FILES if files is None else files)
        self.stated = stated or {}  # name -> the sha256 the site states
        self.asked: list[tuple[str, int]] = []
        self.break_after = None  # bytes of model.bin after which the connection drops, once

    def listing(self, repo, revision=None):
        files = [RemoteFile(n, len(d), self.stated.get(n, hashlib.sha256(d).hexdigest() if n == "model.bin" else ""))
                 for n, d in self.files.items()]
        return revision or "rev-1", [*files, RemoteFile("README.md", 10)]

    def fetch(self, repo, revision, name, dest, offset, on_bytes):
        self.asked.append((name, offset))
        data = self.files[name][offset:]
        with open(dest, "ab" if offset else "wb") as out:
            for i in range(0, len(data), 100):
                if name == "model.bin" and self.break_after is not None and offset + i >= self.break_after:
                    self.break_after = None
                    raise ModelError("The download was interrupted.")
                out.write(data[i:i + 100])
                out.flush()
                on_bytes(100)


@pytest.fixture
def site(models_root, monkeypatch):
    fake = FakeSite()
    monkeypatch.setattr(speech_models, "fetcher", fake)
    monkeypatch.setattr(speech_models, "PROGRESS_EVERY_S", 0)
    return fake


def model_state(client, name="small"):
    data = client.get("/api/settings/speech-models").json()
    return data, next(m for m in data["models"] if m["name"] == name)


def test_models_are_offered_but_never_downloaded_by_themselves(client, site, models_root):
    data, small = model_state(client)
    assert [m["name"] for m in data["models"]] == ["small", "large-v3-turbo", "large-v3"]
    assert [m["name"] for m in data["models"] if m["recommended"]] == ["large-v3-turbo"]
    assert small["status"] == "none" and small["status_label"] == "Not downloaded" and small["approx_bytes"] > 0
    assert data["folder"] == {"path": str(models_root), "ok": True, "detail": ""} and data["default"] is None
    assert site.asked == [] and SpeechModel.objects.count() == 0


def test_download_records_each_files_sha256(client, site):
    resp = client.post("/api/settings/speech-models/small/download")
    assert resp.status_code == 202 and model_state(client)[1]["status"] == "queued" and site.asked == []
    assert client.post("/api/settings/speech-models/small/download").status_code == 409
    assert speech_models.download("small") == "installed"
    data, small = model_state(client)
    assert small["status"] == "installed" and data["default"] == "small"
    assert small["revision"] == "rev-1" and small["repo"] == "Systran/faster-whisper-small"
    assert {f["name"]: f["sha256"] for f in small["files"]} == {
        n: hashlib.sha256(d).hexdigest() for n, d in MODEL_FILES.items()}
    assert small["sha256"] == speech_models.manifest_sha256(small["files"])
    assert small["size"] == small["done_bytes"] == sum(len(d) for d in MODEL_FILES.values())
    folder = speech_models.model_dir("small")
    assert sorted(p.name for p in folder.iterdir()) == sorted(MODEL_FILES)  # the README was not fetched
    assert speech_models.download("small") == "skipped"  # a repeated task does nothing
    assert client.post("/api/settings/speech-models/small/download").status_code == 409
    row, where = speech_models.ready()
    assert row.name == "small" and where == folder


def test_an_interrupted_download_goes_on_where_it_stopped(client, site):
    site.break_after = 300
    client.post("/api/settings/speech-models/small/download")
    assert speech_models.download("small") == "failed"
    _, small = model_state(client)
    assert small["status"] == "failed" and "interrupted" in small["error"] and 0 < small["done_bytes"] < small["size"]
    part = speech_models.model_dir("small") / "model.bin.part"
    assert part.stat().st_size == 300
    assert client.post("/api/settings/speech-models/small/download").status_code == 202
    assert speech_models.download("small") == "installed"
    assert ("model.bin", 300) in site.asked and site.asked.count(("config.json", 0)) == 1
    assert (speech_models.model_dir("small") / "model.bin").read_bytes() == MODEL_FILES["model.bin"]
    assert not part.exists()


def test_a_download_can_be_stopped_and_runs_on_in_follow_up_tasks(client, site, monkeypatch):
    client.post("/api/settings/speech-models/small/download")
    assert speech_models.download("small", budget_s=-1) == "continuing"  # one task's time is used up
    assert SpeechModel.objects.get(name="small").status == "downloading"
    assert client.post("/api/settings/speech-models/small/cancel").json()["models"][0]["cancel_requested"] is True
    assert speech_models.download("small", follow_up=True) == "cancelled"
    assert model_state(client)[1]["status"] == "cancelled"
    assert client.post("/api/settings/speech-models/small/cancel").status_code == 409
    client.post("/api/settings/speech-models/small/download")
    assert speech_models.download("small") == "installed"


def test_a_file_damaged_in_the_download_is_removed_not_installed(client, site):
    site.stated = {"model.bin": "0" * 64}
    client.post("/api/settings/speech-models/small/download")
    assert speech_models.download("small") == "failed"
    _, small = model_state(client)
    assert small["status"] == "failed" and "damaged" in small["error"] and small["files"] == []
    assert not (speech_models.model_dir("small") / "model.bin").exists()
    with pytest.raises(ModelError):
        speech_models.ready()


def test_unknown_models_and_a_folder_inside_the_store_are_refused(client, site, settings):
    assert client.post("/api/settings/speech-models/tiny/download").status_code == 404  # not offered for download
    assert client.post("/api/settings/speech-models/nonsense/download").status_code == 404
    assert client.post("/api/settings/speech-models/small/explode").status_code == 404
    assert client.post("/api/settings/speech-models/small/check").status_code == 400  # nothing was copied in
    settings.SPEECH_MODELS_DIR = str(settings.VAULT_DIR / "models")
    resp = client.post("/api/settings/speech-models/small/download")
    assert resp.status_code == 400 and "inside the evidence store" in resp.json()["detail"]
    assert site.asked == [] and not (settings.VAULT_DIR / "models").exists()


def test_a_model_copied_in_by_hand_is_taken_into_use(client, models_root):
    folder = speech_models.model_dir("tiny")
    folder.mkdir(parents=True)
    for name, data in MODEL_FILES.items():
        (folder / name).write_bytes(data)
    resp = client.post("/api/settings/speech-models/tiny/check")
    assert resp.status_code == 200, resp.content
    tiny = next(m for m in resp.json()["models"] if m["name"] == "tiny")
    assert tiny["status"] == "installed" and tiny["copied_in"] is True and len(tiny["files"]) == 4
    assert resp.json()["default"] == "tiny"
