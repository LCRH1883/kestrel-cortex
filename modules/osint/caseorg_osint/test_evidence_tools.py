from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, transaction
from django.test import TestCase

from caseorg_core.workspaces.models import Matter

from .documents.scope import original_path
from .models import Acquisition, AuditEntry, Entity, Investigation


class EvidenceToolsTests(TestCase):
    def setUp(self):
        self.enterContext(self.settings(OSINT_VAULT_DIR=Path(self.enterContext(TemporaryDirectory()))))
        self.user = get_user_model().objects.create_user(username="synthetic")
        self.client.force_login(self.user)
        self.inv = Investigation.objects.create(owner=self.user, title="Survey", matter=Matter.objects.create())
        self.base = f"/api/investigations/{self.inv.pk}"
        self.data = b"Pat Jones\nBeacon Works Ltd\n42 Ferry Road\ncontact@example.test\n+1 555 123 4567"
        self.upload = self.save("one.txt")
        self.source = Acquisition.objects.get(pk=self.upload["id"])
        self.url = self.base + f"/originals/{self.source.pk}"

    def save(self, name):
        response = self.client.post(self.base + "/originals?bulk=1", {
            "file": SimpleUploadedFile(name, self.data), "request_id": str(uuid4()), "limitations": "Sample batch"})
        self.assertIn(response.status_code, [200, 201], response.content)
        return response.json()

    def test_bulk_duplicate_and_integrity_recheck(self):
        self.assertTrue(self.upload["saved"])
        self.assertFalse(self.save("copy.txt")["saved"])
        self.assertEqual(Acquisition.objects.count(), 1)
        self.assertEqual(self.client.get(self.url + "/integrity").json()["state"], "verified")
        original_path(self.inv.matter_id, self.source.sha256).unlink()
        self.assertEqual(self.client.get(self.url + "/integrity").json()["state"], "unavailable")
        self.assertEqual(self.client.get(self.base + "/suggestions").json()["items"], [])

    def test_suggestions_are_opt_in_exact_and_permission_scoped(self):
        url = self.base + "/suggestions"
        items = self.client.get(url).json()["items"]
        self.assertEqual([i["category"] for i in items], ["person", "company", "address", "email", "phone"])
        self.assertFalse(Entity.objects.exists())

        def approve(item):
            return self.client.post(url, item, content_type="application/json")

        self.assertEqual(approve({**items[0], "value": "Wrong Name"}).status_code, 400)
        self.assertEqual(approve(items[3]).status_code, 201)
        self.assertEqual(approve(items[3]).status_code, 200)
        self.assertEqual(Entity.objects.get().anchor.quote, "contact@example.test")
        Acquisition.objects.update(read_allowed=False)
        self.assertEqual(approve(items[0]).status_code, 404)
        self.assertFalse(self.client.get(url).json()["items"])
        self.assertTrue(self.save("new.txt")["saved"])

    def test_machine_suggestions_pin_verified_pixels_and_recording_times(self):
        from io import BytesIO
        from PIL import Image
        from .models import Transcription, TranscriptLine, VisualReading
        from .test_recordings import sound

        image = BytesIO()
        Image.new("RGB", (40, 20), "blue").save(image, "PNG")
        self.data = image.getvalue()
        photo = self.save("test.png")["id"]
        digest = self.client.get(self.base + f"/originals/{photo}/visual/1")["X-Preview-SHA256"]
        VisualReading.objects.create(acquisition_id=photo, number=1, text="Lee Parker", preview_sha256=digest,
            lines=[dict(text="Lee Parker", x=2, y=1, width=30, height=15)])
        self.data = sound()
        audio = self.save("sample.wav")["id"]
        reading = Transcription.objects.create(acquisition_id=audio, model_name="tiny", revision="synthetic")
        TranscriptLine.objects.create(transcription=reading, number=1, text="Pat Jones", start=25, end=550)
        url = self.base + "/suggestions"
        for source, kind in (("ocr", "region"), ("speech", "media")):
            item, = self.client.get(url, {"reading": source}).json()["items"]
            self.assertEqual(self.client.post(url, item, content_type="application/json").status_code, 400)
            reply = self.client.post(url, {**item, "confirmed": True}, content_type="application/json")
            self.assertEqual(reply.status_code, 201, reply.content)
            anchor = Entity.objects.get(pk=reply.json()["id"]).anchor
            self.assertEqual(anchor.kind, kind)
            self.assertFalse(anchor.quote)
            if source == "ocr":
                self.assertEqual(anchor.region["width"], 30)
            else:
                self.assertEqual((anchor.start, anchor.end), (25, 550))

    def test_audit_zero_cursor_shows_latest_actions(self):
        self.save("copy.txt")
        for path in (self.base + "/audit", "/api/audit"):
            with self.subTest(path=path):
                latest = self.client.get(path).json()["items"]
                self.assertEqual(len(latest), 2)
                self.assertEqual(self.client.get(path, {"before": 0}).json()["items"], latest)
                older = self.client.get(path, {"before": latest[0]["id"]}).json()["items"]
                self.assertEqual(older, latest[1:])

    def test_action_log_is_owner_only_and_append_only(self):
        self.assertEqual(b"".join(self.client.get(self.url + "/file").streaming_content), self.data)
        self.client.post(self.url + "/trash")
        result = self.client.get(self.base + "/audit")
        self.assertTrue(any("Download" in item["action"] for item in result.json()["items"]))
        self.assertNotIn(b"one.txt", result.content)
        self.assertEqual(self.client.delete(f"/api/trash/original/{self.source.pk}").status_code, 200)
        self.assertEqual(self.client.get(self.base + "/audit").json()["items"][0]["action"],
                         "Permanent deletion · original")
        with self.assertRaises(DatabaseError), transaction.atomic():
            AuditEntry.objects.update(action="changed")
        self.client.force_login(get_user_model().objects.create_user(username="other"))
        self.assertEqual(self.client.get(self.base + "/audit").status_code, 404)
        self.assertEqual(self.client.get("/api/audit").json()["items"], [])
