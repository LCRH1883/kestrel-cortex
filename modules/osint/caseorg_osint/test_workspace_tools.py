"""Small synthetic checks for the workspace tools."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

import pypdfium2 as pdfium
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import Http404
from django.test import TestCase
from fpdf import FPDF

from caseorg_core.workspaces.models import Matter

from .models import Acquisition, Investigation, ProcessingJob, PendingChunk
from .processing import process


class ToolsTests(TestCase):
    def setUp(self):
        self.enterContext(self.settings(OSINT_VAULT_DIR=Path(self.enterContext(TemporaryDirectory()))))
        self.user = get_user_model().objects.create_user(username="synthetic")
        self.client.force_login(self.user)
        self.inv = Investigation.objects.create(owner=self.user, matter=Matter.objects.create(), title="Test")
        self.base = f"/api/investigations/{self.inv.pk}"

    def post(self, path, **body):
        response = self.client.post(self.base + path, body, content_type="application/json")
        self.assertIn(response.status_code, [200, 201, 202], response.content)
        return response.json()

    def upload(self, data=b"North Works Ltd", name="letter.txt", background=False):
        suffix = "?bulk=1&background=1" if background else ""
        result = self.client.post(self.base + "/originals" + suffix, {
            "file": SimpleUploadedFile(name, data), "request_id": str(uuid4())})
        self.assertIn(result.status_code, [201, 202], result.content)
        return result.json()["id"]

    def anchor(self, data=b"North Works Ltd"):
        pk = self.upload(data)
        return self.post(f"/originals/{pk}/anchors", kind="text", page=1, start=0, end=len(data))["id"]

    def test_shared_name_is_scoped(self):
        first = self.base
        self.post("/entities", request_id=str(uuid4()), kind="organization", label="North Works", anchor_id=self.anchor())
        other = Investigation.objects.create(owner=self.user, matter=Matter.objects.create(), title="Other")
        self.base = f"/api/investigations/{other.pk}"
        self.post("/entities", request_id=str(uuid4()), kind="organization", label="NORTH WORKS", anchor_id=self.anchor())
        url = first + "/review-claims?other=" + str(other.pk)
        group, = self.client.get(url).json()["groups"]
        self.assertEqual(len(group["rows"]), 2)
        Acquisition.objects.filter(investigation=other).update(read_allowed=False)
        self.assertEqual(self.client.get(url).json()["groups"], [])
        other.owner = get_user_model().objects.create_user(username="someone")
        other.save()
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_address_conflicts_require_both_readable_sources(self):
        entity = self.post("/entities", request_id=str(uuid4()), kind="organization",
                           label="North Works", anchor_id=self.anchor())
        for address in ("10 Beacon Street", "11 Beacon Street"):
            self.post(f"/entities/{entity['id']}/attributes", name="Address", value=address,
                      request_id=str(uuid4()), anchor_ids=[self.anchor(address.encode())])
        url = self.base + "/review-claims"
        group, = self.client.get(url).json()["groups"]
        self.assertEqual(group["reason"], "Different address")
        pk = group["rows"][0]["sources"][0]["file"]
        Acquisition.objects.filter(pk=pk).update(read_allowed=False)
        self.assertEqual(self.client.get(url).json()["groups"], [])

    def test_conflicting_dates_link_both_sources(self):
        for i in (1, 2):
            self.post("/timeline", request_id=str(uuid4()), title="Dispatch", precision="day",
                      date_start=f"2026-01-0{i}", anchor_ids=[self.anchor(f"Day {i}".encode())])
        group, = self.client.get(self.base + "/review-claims").json()["groups"]
        self.assertEqual(group["reason"], "Different dates")
        self.assertEqual(len({r["sources"][0]["anchor"] for r in group["rows"]}), 2)

    def test_draft_revisions_and_access(self):
        finding = self.post("/findings", title="Notice", body="Statement",
                            citations=[{"anchor_id": self.anchor(), "role": "supports"}])
        draft = dict(draft=str(uuid4()), title="First", revision=0, template="standard", summary="", findings=[finding["id"]])
        self.post("/drafts", **draft)
        url = self.base + "/drafts"
        self.assertEqual(self.client.post(url, draft, content_type="application/json").status_code, 409)
        self.post("/drafts", **{**draft, "title": "Second", "revision": 1})
        self.assertEqual([r["title"] for r in self.client.get(url, {"draft": draft["draft"]}).json()["items"]],
                         ["Second", "First"])
        Acquisition.objects.update(read_allowed=False)
        self.assertEqual(self.client.get(url).json()["items"], [])

    def test_redacted_pdf_contains_only_masked_pixels(self):
        doc = FPDF(unit="pt", format=(200, 240))
        for i in range(2):
            doc.add_page()
            doc.set_font("Helvetica", size=12)
            doc.text(20, 24, "Sensitive")
        source = self.upload(bytes(doc.output()), "notice.pdf")
        Acquisition.objects.filter(pk=source).update(report_allowed=True)
        path = f"/originals/{source}"
        self.assertEqual(self.post(path + "/redactions", term="sensitive")["pages"], [1, 2])
        pages = [{"number": n, "digest": self.client.get(self.base + path + f"/visual/{n}")["X-Preview-SHA256"],
                  "boxes": [[0, 0, 200, 100]]} for n in (1, 2)]
        ticket = self.post(path + "/redactions", pages=pages)
        url = self.base + path + "/redacted.pdf"
        result = self.client.get(url, ticket)
        self.assertEqual(result.status_code, 200)
        with pdfium.PdfDocument(result.content) as copy:
            self.assertEqual(len(copy), 2)
            for page in copy:
                self.assertEqual(page.get_textpage().count_chars(), 0)
                image = page.render().to_pil().convert("RGB")
                self.assertEqual(image.getpixel((20, 20)), (0, 0, 0))
                self.assertEqual(image.getpixel((120, 120)), (255, 255, 255))
        pages[1]["digest"] = "0" * 64
        stale = self.post(path + "/redactions", pages=pages)
        self.assertEqual(self.client.get(url, stale).status_code, 409)
        Acquisition.objects.update(report_allowed=False)
        self.assertEqual(self.client.get(url, ticket).status_code, 404)

    def test_staged_import_duplicate_and_review(self):
        for state in ("saved", "duplicate"):
            pk = self.upload(background=True)
            self.assertTrue(PendingChunk.objects.exists())
            key = str(ProcessingJob.objects.get(pk=pk).request_id)
            retry = self.client.post(self.base + "/originals?bulk=1&background=1", {
                "file": SimpleUploadedFile("letter.txt", b"Different data"), "request_id": key})
            self.assertEqual(retry.status_code, 409)
            process(pk, 0)
            process(pk, 0)
            self.assertFalse(PendingChunk.objects.exists())
            self.assertEqual(ProcessingJob.objects.get(pk=pk).state, state)
        source = Acquisition.objects.get()
        self.post("/jobs", action="entities", sources=[source.pk])
        job = ProcessingJob.objects.get(action="entities")
        for step in range(3):
            process(job.pk, step)
        url = self.base + "/jobs/" + str(job.pk)
        self.assertEqual(self.client.get(url).json()["items"][0]["value"], "North Works Ltd")
        Acquisition.objects.update(read_allowed=False)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get(self.base + "/jobs").json()["items"], [])

    def test_trash_pauses_staged_upload_until_resume(self):
        pk = self.upload(background=True)
        self.client.post(self.base + "/trash")
        self.assertEqual(ProcessingJob.objects.get().state, "stopped")
        restored = self.client.post(f"/api/trash/investigation/{self.inv.pk}/restore")
        self.assertEqual(restored.status_code, 200)
        process(pk, 0)
        self.assertFalse(Acquisition.objects.exists())
        self.post(f"/jobs/{pk}")
        process(pk, 0)
        self.assertFalse(Acquisition.objects.exists())
        process(pk, 1)
        self.assertEqual(Acquisition.objects.count(), 1)
        self.upload(b"another", background=True)
        self.post("/drafts", draft=str(uuid4()), revision=0, title="Draft", summary="", template="standard", findings=[])
        self.client.post(self.base + "/trash")
        self.assertEqual(self.client.delete(f"/api/trash/investigation/{self.inv.pk}").status_code, 200)
        self.assertFalse(ProcessingJob.objects.exists())
        self.assertFalse(PendingChunk.objects.exists())

    def test_batch_dispatch_rechecks_access(self):
        photo = self.upload(b"synthetic", "photo.png")
        audio = self.upload(b"synthetic", "clip.wav")
        self.assertEqual(self.post("/jobs", action="ocr", sources=[photo, audio])["queued"], 1)
        process(ProcessingJob.objects.get().pk, 0)
        self.assertEqual(self.client.get(self.base + "/jobs").json()["items"][0]["state"], "running")
        with patch("caseorg_osint.speech_models.installed", return_value=True):
            self.post("/jobs", action="speech", model="base", sources=[photo, audio])
            job = ProcessingJob.objects.get(action="speech")
            Acquisition.objects.filter(pk=audio).update(read_allowed=False)
            with self.assertRaises(Http404):
                process(job.pk, 0)
            self.assertEqual(ProcessingJob.objects.get(pk=job.pk).state, "failed")
