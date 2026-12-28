from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, transaction
from django.http import Http404
from django.test import TestCase
from fpdf import FPDF

from caseorg_core.workspaces.models import Matter

from .documents import scope
from .models import Acquisition, Investigation, SourcePage


class PreservedOriginalTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.vault = Path(folder.name)
        self.enterContext(self.settings(OSINT_VAULT_DIR=self.vault))
        self.owner = get_user_model().objects.create_user(username="field-researcher")
        self.inv = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Rail notice")
        self.client.force_login(self.owner)
        self.base = f"/api/investigations/{self.inv.pk}/originals"

    def upload(self, data, filename="notice.txt", **fields):
        return self.client.post(self.base, {
            "request_id": str(uuid4()), "file": SimpleUploadedFile(filename, data), **fields,
        })

    def test_retry_recapture_and_pinned_citation(self):
        data = "É🌳 The station opens in May.".encode()
        uid = str(uuid4())
        first = self.upload(data, request_id=uid)
        self.assertEqual(first.status_code, 201, first.content)
        receipt = first.json()
        self.assertEqual(receipt["sha256"], sha256(data).hexdigest())
        item = f"{self.base}/{receipt['id']}"
        self.assertEqual(self.upload(data, request_id=uid).json()["id"], receipt["id"])
        self.assertEqual(self.upload(b"unrelated", request_id=uid).status_code, 409)
        again = self.upload(data, previous=receipt["id"]).json()
        self.assertEqual(again["version"], 2)
        self.assertNotEqual(again["id"], receipt["id"])
        self.assertEqual(len(list(self.vault.glob("*/blobs/*/*"))), 1)
        changed = self.upload(data.replace(b"May", b"June"), previous=again["id"]).json()
        self.assertEqual(changed["version"], 3)
        self.assertEqual(b"".join(self.client.get(item + "/file").streaming_content), data)
        page = self.client.get(item + "/pages/1").json()["text"]
        start = page.index("opens")
        anchor = self.client.post(item + "/anchors", {"kind": "text", "page": 1, "start": start,
                                                      "end": start + 12, "quote": "Client substitution"},
                                  content_type="application/json").json()
        self.assertEqual(anchor["quote"], "opens in May")
        self.assertEqual(scope.verify_anchor(anchor["id"], self.inv, self.owner).quote, "opens in May")
        with self.assertRaises(DatabaseError), transaction.atomic():
            Acquisition.objects.filter(pk=receipt["id"]).update(sha256="0" * 64)
        with self.assertRaises(DatabaseError), transaction.atomic():
            SourcePage.objects.filter(acquisition_id=receipt["id"]).update(text="Changed")

    def test_scope_grant_revocation_and_integrity(self):
        row = self.upload(b"One recorded source").json()
        item = f"{self.base}/{row['id']}"
        anchor = self.client.post(item + "/anchors", {"kind": "file"}, content_type="application/json").json()
        with self.assertRaises(Http404):
            scope.verify_anchor(anchor["id"], self.inv, self.owner, for_report=True)
        self.client.patch(item, {"report_allowed": True}, content_type="application/json")
        self.assertEqual(scope.verify_anchor(anchor["id"], self.inv, self.owner, for_report=True).locator, "Entire file")
        self.assertEqual(self.client.patch(item, {"read_allowed": False}, content_type="application/json").status_code, 200)
        self.assertEqual(self.client.get(self.base).json()["originals"], [])
        for suffix in ("/file", "/pages/1", "/anchors"):
            self.assertEqual(self.client.get(item + suffix).status_code, 404)
        self.client.patch(item, {"read_allowed": True}, content_type="application/json")
        self.assertFalse(self.client.get(item).json()["report_allowed"])
        src = scope.original_path(self.inv.matter_id, row["sha256"])
        src.chmod(0o600)
        src.write_bytes(b"An altered source!!")
        for suffix in ("/file", "/pages/1", "/anchors"):
            self.assertEqual(self.client.get(item + suffix).status_code, 409)
        other = get_user_model().objects.create_user(username="other")
        self.client.force_login(other)
        self.assertEqual(self.client.get(item + "/file").status_code, 404)
        self.assertEqual(self.client.patch(item, {"read_allowed": True}, content_type="application/json").status_code, 404)

    def test_pdf_pages_opaque_files_and_stream_limit(self):
        pdf = FPDF()
        for line in ("Notice of works", "Correction dated April 12"):
            pdf.add_page()
            pdf.set_font("Helvetica", size=12)
            pdf.cell(text=line)
        with patch.dict("os.environ", {"PYTHONPATH": ""}):
            receipt = self.upload(bytes(pdf.output()), filename="correction.pdf").json()
        self.assertEqual(receipt["page_count"], 2)
        self.assertIn("April 12", self.client.get(f"{self.base}/{receipt['id']}/pages/2").json()["text"])
        image = self.upload(b"synthetic opaque bytes", filename="capture.bin").json()
        self.assertEqual(image["text_status"], "unavailable")
        self.assertEqual(self.client.post(f"{self.base}/{image['id']}/anchors", {"kind": "file"},
                                          content_type="application/json").status_code, 201)
        with patch("caseorg_osint.upload_limits.MAX_UPLOAD", 8):
            self.assertEqual(self.upload(b"exceeds eight bytes").status_code, 413)
