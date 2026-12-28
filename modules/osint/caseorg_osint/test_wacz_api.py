from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from caseorg_core.workspaces.models import Matter

from .documents.scope import SourceUnavailable, original_path, verify_anchor
from .models import Acquisition, Investigation
from .original_models import SourceAnchor
from .wacz_anchors import pin_capture
from .wacz_fixture import FIRST, PAGE_URL, sample_wacz
from .wacz_format import read_wacz


class WaczApiTests(TestCase):
    def setUp(self):
        self.enterContext(self.settings(OSINT_VAULT_DIR=Path(self.enterContext(TemporaryDirectory()))))
        owner = get_user_model().objects.create_user(username="archive-reviewer")
        self.client.force_login(owner)
        self.inv = Investigation.objects.create(owner=owner, matter=Matter.objects.create(), title="Synthetic harbour")
        self.base = f"/api/investigations/{self.inv.pk}"
        self.raw = sample_wacz()

    def upload(self, path, **fields):
        return self.client.post(self.base + path, {"file": SimpleUploadedFile("survey.WACZ", self.raw), **fields})

    def test_import_retry_replay_and_cite_a_specific_capture(self):
        digest = sha256(self.raw).hexdigest()
        preview = self.upload("/wacz/preview")
        self.assertEqual(preview.status_code, 200, preview.content)
        self.assertEqual(preview.json()["sha256"], digest)
        self.assertFalse(Acquisition.objects.exists())
        fields = {"preview_sha256": digest, "request_id": str(uuid4())}
        self.assertEqual(self.upload("/wacz", **{**fields, "preview_sha256": "0" * 64}).status_code, 409)
        receipt = self.upload("/wacz", **fields)
        self.assertEqual(receipt.status_code, 201, receipt.content)
        self.assertEqual(receipt.json()["kind"], "wacz")
        self.assertEqual(self.upload("/wacz", **fields).status_code, 200)
        source_id = receipt.json()["id"]
        original = f"{self.base}/originals/{source_id}"
        self.assertEqual(b"".join(self.client.get(original + "/file").streaming_content), self.raw)
        manifest = self.client.get(original + "/wacz").json()
        self.assertEqual(manifest, preview.json())
        first, second = manifest["pages"]
        self.assertEqual(first["url"], second["url"])
        self.assertNotEqual(first["captured_at"], second["captured_at"])
        replay = self.client.get(original + "/wacz/pages/1").json()
        self.assertEqual(replay["page"], first)
        self.assertIn("Beacon station opened.", replay["html"])
        self.assertIn("data:image/png;base64,", replay["html"])
        self.assertIn("https://survey.example.test/missing.png", replay["missing"])
        text = self.client.get(original + "/pages/2").json()["text"]
        quote = "Beacon station closed."
        start = text.index(quote)
        citation = self.client.post(original + "/anchors", {
            "kind": "text", "page": 2, "start": start, "end": start + len(quote),
        }, content_type="application/json").json()
        self.assertEqual((citation["acquisition"], citation["quote"]), (source_id, quote))
        again = self.upload("/wacz", request_id=str(uuid4()), preview_sha256=digest, previous=source_id)
        self.assertEqual((again.json()["version"], again.json()["previous"]), (2, source_id))
        self.assertEqual(self.client.get(original + "/anchors").json()["anchors"], [citation])

    def test_existing_original_archive_requires_current_scope_and_verified_bytes(self):
        saved = self.upload("/originals", request_id=str(uuid4())).json()
        self.assertEqual(saved["kind"], "file")
        original = f"{self.base}/originals/{saved['id']}"
        routes = [original + "/wacz", original + "/wacz/pages/1"]
        for route in routes:
            self.assertEqual(self.client.get(route).status_code, 200)
        other = Investigation.objects.create(owner=self.inv.owner, matter=Matter.objects.create(), title="Other survey")
        self.assertEqual(self.client.get(f"/api/investigations/{other.pk}/originals/{saved['id']}/wacz").status_code, 404)
        self.assertEqual(self.client.get(original + "/wacz/pages/0").status_code, 404)
        self.client.patch(original, {"read_allowed": False}, content_type="application/json")
        for route in routes:
            self.assertEqual(self.client.get(route).status_code, 404)
        self.client.patch(original, {"read_allowed": True}, content_type="application/json")
        original_path(self.inv.matter_id, saved["sha256"]).unlink()
        for route in routes:
            self.assertEqual(self.client.get(route).status_code, 409)

    def test_visit_locator_verifies_page_and_response_times_for_legacy_archive(self):
        navigation = "2024-05-01T09:59:58Z"
        self.raw = sample_wacz(omit_second=True, first_page_date=navigation)
        saved = self.upload("/originals", request_id=str(uuid4())).json()
        source = Acquisition.objects.get(pk=saved["id"])
        archive = read_wacz(self.raw)
        first, missing = archive.pages
        anchor = pin_capture(source, archive, first)
        verified = verify_anchor(anchor, self.inv, self.inv.owner)
        for value in (PAGE_URL, navigation, FIRST):
            self.assertIn(value, verified.locator)

        # This catalog visit exists, but it has no matching WARC response.
        wrong = SourceAnchor.objects.create(acquisition=source, kind="wacz", page=missing.number,
                                            archive_url=missing.url, archive_captured_at=missing.captured_at,
                                            archive_response_at=verified.archive_response_at)
        with self.assertRaises(SourceUnavailable):
            verify_anchor(wrong, self.inv, self.inv.owner)
        with self.assertRaises(SourceUnavailable):
            pin_capture(source, archive, missing)
