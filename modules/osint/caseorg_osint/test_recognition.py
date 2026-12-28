from datetime import timedelta
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone
from PIL import Image, ImageDraw, ImageFont

from caseorg_core.platform.fonts import font_path
from caseorg_core.workspaces.models import Matter

from . import recognition
from .models import Investigation, SavedSearch, SearchHit, TextRecognition, VisualReading


def scan(*pages):
    images = []
    for words in pages:
        image = Image.new("RGB", (840, 200), "white")
        ImageDraw.Draw(image).text((40, 45), words, fill="black", font=ImageFont.truetype(str(font_path("DejaVuSans")), 72))
        images.append(image)
    out = BytesIO()
    images[0].save(out, format="PDF", save_all=True, append_images=images[1:])
    return out.getvalue()


class FileRecognitionTests(TestCase):
    def setUp(self):
        self.enterContext(self.settings(OSINT_VAULT_DIR=Path(self.enterContext(TemporaryDirectory()))))
        self.owner = get_user_model().objects.create_user(username="scan-reader")
        self.client.force_login(self.owner)
        self.inv = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Harbour")
        self.base = f"/api/investigations/{self.inv.pk}/originals"
        self.jobs = []
        self.enterContext(patch.object(recognition, "enqueue", lambda *job: self.jobs.append(job)))

    def upload(self, name, data):
        self.source = self.client.post(self.base, {
            "request_id": str(uuid4()), "file": SimpleUploadedFile(name, data)}).json()["id"]
        self.url = f"{self.base}/{self.source}/recognition"

    def act(self, action="start"):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(self.url, {"action": action}, content_type="application/json")

    def progress(self):
        return self.client.get(self.url).json()

    def test_every_page_of_a_scan_becomes_searchable(self):
        self.upload("scan.pdf", scan("Harbour", "", "Signal"))
        SavedSearch.objects.create(investigation=self.inv, analyst=self.owner, target="originals", name="Signals",
                                   query="signal", checked_through=self.source)
        self.assertEqual(self.progress(), {"state": "none"})
        self.assertEqual(self.act().status_code, 202)
        self.assertEqual(self.act().status_code, 200)
        job, = self.jobs
        with patch.object(recognition, "JOB_SECONDS", -1):
            recognition.recognize_pages(*job)
        self.assertEqual((self.progress()["state"], self.progress()["done"], len(self.jobs)), ("running", 1, 2))
        recognition.recognize_pages(*self.jobs[-1])
        self.assertEqual(self.progress(), {"state": "done", "page_count": 3, "done": 3, "with_text": 2, "blank": 1,
                                           "failed": 0, "limited": False})
        self.assertEqual(list(VisualReading.objects.order_by("number").values_list("number", flat=True)), [1, 3])
        found = self.client.get(self.base + "?q=signal").json()["originals"]
        self.assertEqual([row["match_visual"] for row in found], [3])
        self.assertEqual(SearchHit.objects.get().visual_page, 3)
        # A second delivery of a finished job, or of an older run, changes nothing.
        recognition.recognize_pages(*job)
        self.assertEqual(self.progress()["done"], 3)

    def test_stop_resume_and_a_stalled_run(self):
        self.upload("scan.pdf", scan("Harbour", "Signal"))
        self.act()
        with patch.object(recognition, "JOB_SECONDS", -1):
            recognition.recognize_pages(*self.jobs[0])
        self.assertEqual(self.act("stop").json()["state"], "stopped")
        recognition.recognize_pages(*self.jobs[-1])
        self.assertEqual(self.progress()["done"], 1)
        self.act()
        self.assertNotEqual(self.jobs[-1][1], self.jobs[0][1])
        TextRecognition.objects.update(updated_at=timezone.now() - timedelta(minutes=5))
        self.assertEqual(self.progress()["state"], "stalled")
        self.assertEqual(self.act().status_code, 202)
        recognition.recognize_pages(*self.jobs[-1])
        self.assertEqual((self.progress()["state"], self.progress()["with_text"]), ("done", 2))

    def test_access_is_rechecked_while_the_job_waits(self):
        self.upload("scan.pdf", scan("Harbour"))
        self.act()
        self.client.post(f"{self.base}/{self.source}/trash")
        recognition.recognize_pages(*self.jobs[0])
        self.assertFalse(VisualReading.objects.exists())
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_embedded_text_is_not_recognized_again_and_bad_files_fail(self):
        from fpdf import FPDF

        document = FPDF()
        document.add_page()
        document.set_font("Helvetica", size=20)
        document.cell(text="Typed notice")
        self.upload("typed.pdf", bytes(document.output()))
        self.act()
        recognition.recognize_pages(*self.jobs[-1])
        self.assertEqual((self.progress()["state"], self.progress()["with_text"]), ("done", 1))
        self.assertFalse(VisualReading.objects.exists())
        self.upload("broken.pdf", b"%PDF-1.7 nothing")
        self.act()
        recognition.recognize_pages(*self.jobs[-1])
        self.assertEqual(self.progress()["state"], "failed")
        self.upload("note.txt", b"Text")
        self.assertEqual(self.client.get(self.url).status_code, 404)
