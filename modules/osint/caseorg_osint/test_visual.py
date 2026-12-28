from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from fpdf import FPDF
from PIL import Image

from caseorg_core.workspaces.models import Matter

from .models import Acquisition, Investigation


class RegionTests(TestCase):
    def setUp(self):
        self.enterContext(self.settings(OSINT_VAULT_DIR=Path(self.enterContext(TemporaryDirectory()))))
        self.user = get_user_model().objects.create_user(username="synthetic-visual")
        self.client.force_login(self.user)
        self.inv = Investigation.objects.create(owner=self.user, matter=Matter.objects.create(), title="Diagram")
        self.root = f"/api/investigations/{self.inv.pk}"

    def upload(self, filename, data):
        result = self.client.post(self.root + "/originals", {
            "file": SimpleUploadedFile(filename, data), "request_id": str(uuid4()),
        })
        self.assertEqual(result.status_code, 201, result.content)
        return result.json()["id"]

    def post(self, path, data):
        return self.client.post(self.root + path, data, content_type="application/json")

    def test_image_selection_is_pinned_and_pdf_embeds_only_approved_crop(self):
        pixels = Image.new("RGB", (200, 120), "red")
        pixels.paste("blue", (20, 12, 100, 42))
        data = BytesIO()
        pixels.save(data, format="PNG")
        pk = self.upload("diagram.png", data.getvalue())
        page = f"/originals/{pk}/visual/1"
        shown = self.client.get(self.root + page)
        self.assertEqual(shown.status_code, 200, shown.content[:100])
        box = dict(x=20, y=12, width=80, height=30, preview_sha256=shown["X-Preview-SHA256"])
        response = self.post(page, box)
        self.assertEqual(response.status_code, 201, response.content)
        anchor = response.json()
        self.assertEqual(self.post(page, box).json()["id"], anchor["id"])
        path = f"{self.root}/originals/{pk}/anchors/{anchor['id']}/region"
        image = self.client.get(path)
        self.assertEqual(sha256(image.content).hexdigest(), anchor["region"]["sha256"])
        with Image.open(BytesIO(image.content)) as crop:
            self.assertEqual(crop.size, (80, 30))
            self.assertEqual(crop.getcolors(), [(2400, (0, 0, 255))])
        self.assertEqual(self.client.get(path + "?report=1").status_code, 404)
        finding = self.post("/findings", dict(title="Selected block", body="Blue block",
                            citations=[{"anchor_id": anchor["id"], "role": "supports"}])).json()
        draft = dict(title="Diagram review", finding_ids=[finding["id"]])
        self.assertEqual(self.post("/reports/preview", draft).status_code, 404)
        Acquisition.objects.filter(pk=pk).update(report_allowed=True)
        preview = self.post("/reports/preview", draft).json()
        self.assertEqual(preview["sources"][0]["region"], anchor["region"])
        report = self.post("/reports", dict(**draft, preview_token=preview["preview_token"])).json()
        pdf = self.client.get(report["download_url"]).content
        self.assertIn(b"/Subtype /Image", pdf)
        self.assertRegex(pdf, rb"/Width 80\b")
        self.assertNotRegex(pdf, rb"/Width 200\b")
        Acquisition.objects.filter(pk=pk).update(read_allowed=False)
        for url in (path, self.root + page, report["download_url"]):
            self.assertEqual(self.client.get(url).status_code, 404)

    def test_scanned_pdf_page_checks_bounds_and_preview_identity(self):
        pdf = FPDF()
        for color in (0, 160):
            pdf.add_page()
            pdf.set_fill_color(color)
            pdf.rect(10, 10, 30, 20, style="F")
        pk = self.upload("scan.pdf", bytes(pdf.output()))
        visual = f"/originals/{pk}/visual/"
        first = self.client.get(self.root + visual + "1")
        second = self.client.get(self.root + visual + "2")
        self.assertEqual(second.status_code, 200, second.content[:100])
        self.assertEqual(second["X-Page-Count"], "2")
        box = dict(x=40, y=40, width=90, height=60, preview_sha256=first["X-Preview-SHA256"])
        self.assertEqual(self.post(visual + "2", box).status_code, 409)
        box["preview_sha256"] = second["X-Preview-SHA256"]
        self.assertEqual(self.post(visual + "2", dict(box, width=2048)).status_code, 400)
        pinned = self.post(visual + "2", box).json()
        self.assertEqual((pinned["page"], pinned["kind"]), (2, "region"))
        self.assertIn("Page 2", pinned["locator"])

    def test_local_ocr_is_searchable_and_stays_separate_from_pinned_text(self):
        from PIL import ImageDraw, ImageFont
        from caseorg_core.platform.fonts import font_path
        from .models import SavedSearch, SearchHit

        pixels = Image.new("RGB", (840, 200), "white")
        ImageDraw.Draw(pixels).text((40, 45), "Harbour Signal", fill="black",
                                    font=ImageFont.truetype(str(font_path("DejaVuSans")), 72))
        data = BytesIO()
        pixels.save(data, format="PNG")
        pk = self.upload("diagram.png", data.getvalue())
        SavedSearch.objects.create(investigation=self.inv, analyst=self.user, target="originals",
                                   name="Check signals", query="signal", checked_through=pk)
        page = f"/originals/{pk}/visual/1"
        digest = self.client.get(self.root + page)["X-Preview-SHA256"]
        self.assertEqual(self.post(page + "/text", {"preview_sha256": "0" * 64}).status_code, 409)
        payload = {"preview_sha256": digest}
        result = self.post(page + "/text", payload)
        self.assertEqual(result.status_code, 201, result.content)
        if result.json().get("inspect"):
            check = self.post(page + "/text", {**payload, "inspect": 0})
            self.assertEqual(check.status_code, 200, check.content)
            self.assertTrue(check.json()["words"])
            self.assertEqual(self.post(page + "/text", {**payload, "inspect": "fields"}).status_code, 200)
            self.assertEqual(self.post(page + "/text", {**payload, "inspect": 1000}).status_code, 400)
            self.assertEqual(self.client.get(self.root + page + "/text").json()["lines"], result.json()["lines"])
        line = result.json()["lines"][0]
        self.assertIn("Signal", line.pop("text"))
        self.assertEqual(self.post(page, {**line, **payload}).json()["quote"], "")
        self.assertEqual(self.post(page + "/text", payload).status_code, 200)
        self.assertEqual(SearchHit.objects.get().visual_page, 1)
        self.assertEqual(Acquisition.objects.get(pk=pk).page_count, 0)
        result = self.client.get(self.root + "/originals?q=signal").json()["originals"]
        self.assertEqual(result[0]["match_visual"], 1)
        groups = self.client.get(self.root + "/search?q=signal").json()["groups"]
        self.assertEqual(next(g for g in groups if g["kind"] == "originals")["items"][0]["visual_page"], 1)
        Acquisition.objects.filter(pk=pk).update(read_allowed=False)
        self.assertFalse(self.client.get(self.root + "/originals?q=signal").json()["originals"])
        self.assertEqual(self.client.get(self.root + page + "/text").status_code, 404)

    def test_redaction_exports_only_replaced_pixels_and_rechecks_sharing(self):
        data = BytesIO()
        Image.new("RGB", (20, 20), "red").save(data, format="PNG")
        pk = self.upload("plan.png", data.getvalue())
        path = self.root + f"/originals/{pk}/visual/1"
        export = path + "/redacted.png"
        args = {"preview": self.client.get(path)["X-Preview-SHA256"], "box": ["1,1,4,5", "10,10,1,1"]}
        self.assertEqual(self.client.get(export, args).status_code, 404)
        Acquisition.objects.filter(pk=pk).update(report_allowed=True)
        self.assertEqual(self.client.get(export, {**args, "preview": "bad"}).status_code, 409)
        self.assertEqual(self.client.get(export, {**args, "box": "18,18,4,4"}).status_code, 400)
        result = Image.open(BytesIO(self.client.get(export, args).content))
        self.assertEqual(result.getpixel((4, 5)), (0, 0, 0))
        self.assertEqual(result.getpixel((10, 10)), (0, 0, 0))
        self.assertEqual(result.getpixel((5, 5)), (255, 0, 0))
        self.assertFalse(result.info)
        self.assertEqual(self.client.get(path)["X-Preview-SHA256"], args["preview"])
        Acquisition.objects.filter(pk=pk).update(report_allowed=False)
        self.assertEqual(self.client.get(export, args).status_code, 404)
