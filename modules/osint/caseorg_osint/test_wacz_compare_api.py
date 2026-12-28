from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from caseorg_core.workspaces.models import Matter

from . import wacz_api
from .documents.scope import original_path
from .models import Investigation
from .wacz_fixture import sample_wacz


class ArchiveCompareApiTests(TestCase):
    def setUp(self):
        self.enterContext(self.settings(OSINT_VAULT_DIR=Path(self.enterContext(TemporaryDirectory()))))
        self.owner = get_user_model().objects.create_user(username="archive-reviewer")
        self.client.force_login(self.owner)
        self.inv = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Survey")
        self.base = f"/api/investigations/{self.inv.pk}"
        self.first = self.upload(sample_wacz())

    def upload(self, data, *, base=None, legacy=False, **fields):
        form = {"file": SimpleUploadedFile("survey.WACZ", data), "request_id": str(uuid4()), **fields}
        if not legacy:
            form["preview_sha256"] = sha256(data).hexdigest()
        response = self.client.post((base or self.base) + ("/originals" if legacy else "/wacz"), form)
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def compare(self, left, number, right, other_number):
        return self.client.get(f"{self.base}/originals/{left['id']}/wacz/pages/{number}/compare",
                               {"other_original": right["id"], "other_page": other_number})

    def test_visits_and_archive_versions_keep_their_evidence_and_direction(self):
        with patch.object(wacz_api, "parse_archive", wraps=wacz_api.parse_archive) as reader:
            visits = self.compare(self.first, 1, self.first, 2)
        reader.assert_called_once()
        self.assertEqual(visits.status_code, 200, visits.content)
        self.assertIn("no-store", visits["Cache-Control"])
        data = visits.json()
        self.assertEqual(data["text"]["status"], "changed")
        self.assertEqual((data["left"]["page"]["number"], data["right"]["page"]["number"]), (1, 2))
        self.assertEqual(data["left"]["page"]["address_key"], data["right"]["page"]["address_key"])
        self.assertNotEqual(data["left"]["page"]["captured_at"], data["right"]["page"]["captured_at"])

        second = self.upload(sample_wacz(omit_second=True), previous=self.first["id"])
        forward = self.compare(self.first, 2, second, 1).json()
        reverse = self.compare(second, 1, self.first, 2).json()
        self.assertEqual(forward["right"], reverse["left"])
        self.assertEqual(forward["left"], reverse["right"])
        self.assertEqual((forward["right"]["original_id"], forward["right"]["version"], forward["right"]["sha256"]),
                         (second["id"], 2, second["sha256"]))
        self.assertTrue(forward["payload"]["changed"])
        self.assertEqual(self.compare(self.first, 1, self.first, 1).status_code, 400)
        self.assertEqual(self.compare(self.first, 1, second, 99).status_code, 404)

    def test_legacy_files_require_scope_and_intact_originals_on_both_sides(self):
        legacy = self.upload(sample_wacz(omit_second=True), legacy=True)
        self.assertEqual(self.compare(self.first, 1, legacy, 1).json()["text"]["status"], "unchanged")
        other = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Other survey")
        foreign = self.upload(sample_wacz(), base=f"/api/investigations/{other.pk}")
        self.assertEqual(self.compare(self.first, 1, foreign, 1).status_code, 404)

        grant = f"{self.base}/originals/{legacy['id']}"
        self.client.patch(grant, {"read_allowed": False}, content_type="application/json")
        for left, right in [(self.first, legacy), (legacy, self.first)]:
            self.assertEqual(self.compare(left, 1, right, 1).status_code, 404)
        self.client.patch(grant, {"read_allowed": True}, content_type="application/json")
        original = original_path(self.inv.matter_id, legacy["sha256"])
        damaged = original.with_name("synthetic-damaged-blob")
        damaged.write_bytes(b"?" * legacy["size"])
        damaged.replace(original)
        for left, right in [(self.first, legacy), (legacy, self.first)]:
            self.assertEqual(self.compare(left, 1, right, 1).status_code, 409)
