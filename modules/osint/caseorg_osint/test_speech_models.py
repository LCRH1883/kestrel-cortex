"""Never fetch a model in CI. A few bytes stand in for the fixed public download."""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from . import speech_models as models


class SpeechModelTests(TestCase):
    path = "/api/speech-models"
    data = b"synthetic test file"

    def setUp(self):
        self.enterContext(self.settings(SPEECH_MODELS_DIR=Path(self.enterContext(TemporaryDirectory()))))
        fake = models.Model("abc", {"model.bin": (len(self.data), sha256(self.data).hexdigest())})
        self.enterContext(patch.dict(models.MODELS, {"base": fake}))
        self.jobs, self.requests = [], []
        self.enterContext(patch.object(models, "enqueue", lambda *args: self.jobs.append(args)))
        self.enterContext(patch.object(models.HubFetcher, "fetch", side_effect=self.fetch))
        self.client.force_login(get_user_model().objects.create_user(username="reader"))

    def fetch(self, repo, revision, filename, dest, offset, progress):
        self.requests.append((repo, revision, filename, offset))
        with dest.open("ab") as stream:
            for part in (self.data[offset:offset + 4], self.data[offset + 4:]):
                stream.write(part)
                stream.flush()
                progress(len(part))

    def act(self, **values):
        return self.client.post(self.path, {"action": "download", "model": "base", **values},
                                content_type="application/json")

    def test_explicit_download_is_fixed_verified_and_rechecked(self):
        response = self.client.get(self.path)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(response.json()["models"][0]["state"], "absent")
        self.assertEqual(self.act(model="https://invalid.example").status_code, 400)
        self.assertFalse(self.jobs or self.requests)
        self.assertEqual(self.act().json()["models"][0]["state"], "downloading")
        self.act()
        job, = self.jobs
        models.download(*job)
        self.assertEqual(self.requests, [("Systran/faster-whisper-base", "abc", "model.bin", 0)])
        self.assertEqual(models.status("base")["state"], "ready")
        models.download(*job)
        self.act()
        self.assertEqual(len(self.jobs), 1)
        (models.folder("base") / "model.bin").write_bytes(b"x" * len(self.data))
        self.assertFalse(models.installed("base"))
        self.client.logout()
        self.assertEqual(self.act().status_code, 403)
        self.assertEqual(self.client.get(self.path).status_code, 403)

    def test_pause_then_resume_from_verified_size(self):
        self.act()
        with patch.object(models, "SLICE_SECONDS", -1):
            models.download(*self.jobs[0])
        self.assertEqual(models.status("base")["received"], 4)
        self.act(action="pause")
        self.assertEqual(models.status("base")["state"], "absent")
        self.act()
        models.download(*self.jobs[1])  # obsolete task
        models.download(*self.jobs[2])
        self.assertEqual([call[-1] for call in self.requests], [0, 4])
        self.assertTrue(models.installed("base"))

    def test_corrupt_partial_cannot_be_loaded_or_left_stuck(self):
        self.act()
        directory = models.folder("base")
        directory.mkdir(parents=True)
        partial = directory / "model.bin.part"
        partial.write_bytes(b"bad")
        models.download(*self.jobs[-1])
        self.assertIn("verification", models.status("base")["error"])
        self.assertFalse(partial.exists() or models.installed("base"))
        self.act()
        models.download(*self.jobs[-1])
        self.assertTrue(models.installed("base"))
