from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from caseorg_core.workspaces.models import Matter

from .acquisitions import capture
from .documents.scope import original_path
from .models import Acquisition, Investigation
from .report_models import Finding


class FileCompareTests(TestCase):
    def setUp(self):
        self.enterContext(self.settings(OSINT_VAULT_DIR=Path(self.enterContext(TemporaryDirectory()))))
        self.user = get_user_model().objects.create_user(username="synthetic-compare")
        self.client.force_login(self.user)
        self.inv = Investigation.objects.create(owner=self.user, matter=Matter.objects.create(), title="Schedule")
        self.root = f"/api/investigations/{self.inv.pk}"
        self.left = self.upload("North 🟢 berth\nopens at 09:00 on Sunday")
        self.path = f"{self.root}/originals/{self.left.pk}/compare"

    def upload(self, text, **fields):
        return capture(self.inv, self.user, SimpleUploadedFile("notice.txt", text.encode()),
                       dict(request_id=uuid4(), **fields))[0]

    def test_directional_selection_pins_both_files_and_checks_the_reviewed_revision(self):
        right = self.upload("North 🟢 berth\nopens at 11:00 on Sunday", previous=self.left.pk)
        pair = {"other_original": right.pk}
        comparison = self.client.get(self.path, pair).json()
        self.assertTrue(comparison["same_series"])
        self.assertEqual(comparison["changed_pages"], [1])
        self.assertEqual([row["kind"] for row in comparison["report_changes"]], ["text", "payload"])
        self.assertIn("09:00", comparison["text"]["changes"][0]["before"])
        keys = [row["key"] for row in comparison["report_changes"]]

        def save(selected):
            return self.client.post(self.path, {**pair, "change_keys": selected}, content_type="application/json")

        self.assertEqual(save(keys + ["0" * 64]).status_code, 409)
        self.assertFalse(Finding.objects.exists())
        result = save(keys)
        self.assertEqual(result.status_code, 201, result.content)
        ids = result.json()["ids"]
        self.assertEqual(save(keys).json()["ids"], ids)
        finding = Finding.objects.get(pk=ids[0])
        pins = {c.capture_side: c.anchor for c in finding.citations.all()}
        self.assertEqual(pins["baseline"].acquisition_id, self.left.pk)
        self.assertEqual(pins["comparison"].acquisition_id, right.pk)
        self.assertIn("berth\nopens at 09:00", pins["baseline"].quote)
        self.assertIn("11:00", pins["comparison"].quote)
        draft = {"title": "Opening time", "finding_ids": ids}
        preview = self.root + "/reports/preview"
        self.assertEqual(self.client.post(preview, draft, content_type="application/json").status_code, 404)
        Acquisition.objects.filter(investigation=self.inv).update(report_allowed=True)
        self.assertEqual(len(self.client.post(preview, draft, content_type="application/json").json()["sources"]), 4)
        finding.body = "Reviewed schedule"
        finding.save(update_fields=["body"])
        self.assertEqual(save(keys).status_code, 409)
        self.assertEqual(self.client.get(self.path, pair).json()["report_changes"][0]["body"], finding.body)

    def test_same_bytes_missing_reading_and_withdrawn_or_damaged_evidence(self):
        copy = self.upload("North 🟢 berth\nopens at 09:00 on Sunday")
        self.assertEqual(self.client.get(self.path, {"other_original": copy.pk}).json()["report_changes"], [])
        self.assertEqual(self.client.get(self.path, {"other_original": self.left.pk}).status_code, 400)
        right = self.upload("\x00unreadable")
        pair = {"other_original": right.pk}
        data = self.client.get(self.path, pair).json()
        self.assertEqual(data["text"]["status"], "unavailable")
        self.assertEqual([row["kind"] for row in data["report_changes"]], ["payload"])
        Acquisition.objects.filter(pk=right.pk).update(read_allowed=False)
        self.assertEqual(self.client.get(self.path, pair).status_code, 404)
        self.assertEqual(self.client.post(self.path, {**pair, "change_keys": [data["report_changes"][0]["key"]]},
                                          content_type="application/json").status_code, 404)
        Acquisition.objects.filter(pk=right.pk).update(read_allowed=True)
        original_path(self.inv.matter_id, self.left.sha256).unlink()
        self.assertEqual(self.client.get(self.path, pair).status_code, 409)
