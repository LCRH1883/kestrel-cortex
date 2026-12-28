from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
import wave

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from caseorg_core.workspaces.models import Matter

from . import upload_limits
from .documents import scope
from .models import Investigation
from .original_models import Acquisition, SourceAnchor
from .recordings import clock


def sound(seconds=1):
    out = BytesIO()
    with wave.open(out, "wb") as file:
        file.setparams((1, 2, 8000, 0, "NONE", ""))
        file.writeframes(bytes(range(256)) * (16000 * seconds // 256))
    return out.getvalue()


class RecordingTests(TestCase):
    def setUp(self):
        self.vault = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(self.settings(OSINT_VAULT_DIR=self.vault))
        self.owner = get_user_model().objects.create_user(username="listener")
        self.client.force_login(self.owner)
        self.inv = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Harbour")
        self.base = f"/api/investigations/{self.inv.pk}/originals"

    def upload(self, data, name="call.wav"):
        return self.client.post(self.base, {"request_id": str(uuid4()), "file": SimpleUploadedFile(name, data)})

    def saved(self, *args):
        response = self.upload(*args)
        self.assertEqual(response.status_code, 201, response.content)
        return f"{self.base}/{response.json()['id']}"

    def play(self, item, asked=None):
        response = self.client.get(item + "/recording", headers={"Range": asked} if asked else {})
        return response, b"".join(response.streaming_content) if response.streaming else response.content

    def cite(self, item, start, end, **more):
        return self.client.post(item + "/anchors", {"kind": "media", "start": start, "end": end, **more},
                                content_type="application/json")

    def test_playback_ranges(self):
        data = sound()
        item, size = self.saved(data), len(data)
        response, body = self.play(item)
        self.assertEqual((response.status_code, response["Content-Type"], response["Accept-Ranges"]), (200, "audio/wav", "bytes"))
        self.assertEqual(body, data)
        self.assertIn("sandbox", response["Content-Security-Policy"])
        for asked, start, end in (("bytes=0-1", 0, 1), ("bytes=100-", 100, size - 1), ("bytes=-50", size - 50, size - 1),
                                  ("bytes=5-999999999", 5, size - 1)):
            response, body = self.play(item, asked)
            self.assertEqual((response.status_code, response["Content-Range"]), (206, f"bytes {start}-{end}/{size}"), asked)
            self.assertEqual((body, int(response["Content-Length"])), (data[start:end + 1], len(body)), asked)
        for asked in (f"bytes={size}-", "bytes=9-3", "bytes=-0"):
            response, _ = self.play(item, asked)
            self.assertEqual((response.status_code, response["Content-Range"]), (416, f"bytes */{size}"), asked)
        for asked in ("bytes=0-1,4-5", "bytes=-", "lines=1-2"):
            self.assertEqual(self.play(item, asked)[0].status_code, 200, asked)

    def test_playback_rechecks_access_and_a_changed_file(self):
        item = self.saved(sound())
        with patch.object(scope, "open_verified", wraps=scope.open_verified) as check:
            for _ in range(3):
                self.play(item, "bytes=0-1")
            self.assertEqual(check.call_count, 1)
        stored = next(self.vault.glob("*/blobs/*/*"))
        stored.chmod(0o600)
        stored.write_bytes(b"x" * stored.stat().st_size)
        self.assertEqual(self.play(item, "bytes=0-1")[0].status_code, 409)
        note = self.saved(b"words", "note.txt")
        self.assertEqual(self.play(note)[0].status_code, 404)
        other = get_user_model().objects.create_user(username="someone-else")
        self.client.force_login(other)
        self.assertEqual(self.play(item)[0].status_code, 404)
        self.client.force_login(self.owner)
        Acquisition.objects.filter(pk=item.rsplit("/", 1)[1]).update(read_allowed=False)
        self.assertEqual(self.play(item)[0].status_code, 404)

    def test_cite_a_moment(self):
        item = self.saved(sound())
        first = self.cite(item, 200, 750)
        self.assertEqual((first.status_code, first.json()["locator"]), (201, "Recording 0:00.2–0:00.8"))
        again = self.cite(item, 200, 750)
        self.assertEqual((again.status_code, again.json()["id"]), (200, first.json()["id"]))
        self.assertEqual(scope.verify_anchor(first.json()["id"], self.inv, self.owner).start, 200)
        for start, end, more in ((750, 750, {}), (800, 750, {}), (0, 10**10, {}), (0, 100, {"page": 1})):
            self.assertEqual(self.cite(item, start, end, **more).status_code, 400)
        self.assertEqual(self.cite(self.saved(b"words", "note.txt"), 0, 100).status_code, 400)
        self.assertEqual(SourceAnchor.objects.count(), 1)
        self.assertEqual([clock(n) for n in (0, 5950, 59960, 750_500, 3_723_000)], ["0:00.0", "0:06.0", "1:00.0", "12:30.5", "1:02:03.0"])

    def test_a_moment_reaches_a_report(self):
        item = self.saved(sound())
        self.client.patch(item, {"report_allowed": True}, content_type="application/json")
        anchor = self.cite(item, 0, 500).json()["id"]
        root = f"/api/investigations/{self.inv.pk}"
        finding = self.client.post(root + "/findings", {
            "title": "The caller names the pier", "body": "Heard at the start.", "confidence": "medium", "rationale": "",
            "citations": [{"anchor_id": anchor, "role": "supports"}]}, content_type="application/json")
        self.assertEqual(finding.status_code, 201, finding.content)
        preview = self.client.post(root + "/reports/preview", {"title": "Call", "finding_ids": [finding.json()["id"]]},
                                   content_type="application/json")
        self.assertEqual(preview.status_code, 200, preview.content)
        self.assertIn("Recording 0:00.0–0:00.5", preview.content.decode())

    def test_only_recordings_may_be_large(self):
        with patch.object(upload_limits, "MAX_UPLOAD", 1000), patch.object(upload_limits, "MAX_RECORDING", 20_000):
            self.assertEqual(self.upload(sound()).status_code, 201)
            self.assertEqual(self.upload(sound(), "call.txt").status_code, 413)
            self.assertEqual(self.upload(sound(2)).status_code, 413)
            # Another import never takes the larger limit, whatever the file is called.
            table = self.client.post(f"/api/investigations/{self.inv.pk}/datasets/preview", {"file": SimpleUploadedFile("table.wav", sound())})
            self.assertEqual(table.status_code, 413, table.content)
        self.assertEqual(Acquisition.objects.count(), 1)
