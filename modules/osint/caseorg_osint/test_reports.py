import ctypes
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_raw
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, transaction
from django.test import TestCase

from caseorg_core.workspaces.models import Matter

from .acquisitions import capture
from .documents.scope import original_path
from .models import Investigation, SourceAnchor
from .report_models import ReportRevision


class ReportWorkflowTests(TestCase):
    def setUp(self):
        self.vault = self.enterContext(TemporaryDirectory())
        self.enterContext(self.settings(OSINT_VAULT_DIR=Path(self.vault)))
        self.user = get_user_model().objects.create_user(username="synthetic-editor")
        self.client.force_login(self.user)
        self.inv = Investigation.objects.create(title="Private project name", owner=self.user, matter=Matter.objects.create())
        self.base = f"/api/investigations/{self.inv.id}"
        quote = "The revised deadline is December 28."
        upload = SimpleUploadedFile("notice.txt", (quote + "\nUnselected private passage").encode())
        self.original, _ = capture(self.inv, self.user, upload, {
            "request_id": uuid4(), "url": "https://example.test/notice", "publisher": "Synthetic registry",
            "published_at": datetime(2026, 12, 1, tzinfo=timezone.utc),
        })
        self.anchor = SourceAnchor.objects.create(
            acquisition=self.original, kind="text", page=1, start=0, end=len(quote), quote=quote,
        )
        self.finding = self.post("/findings", {
            "title": "The published deadline changed", "body": "The correction extends the deadline.",
            "confidence": "high", "rationale": "The correction directly specifies the closing date.",
            "citations": [{"anchor_id": self.anchor.pk, "role": "supports"}],
        })
        self.assertEqual(self.finding.status_code, 201)
        self.selection = {"title": "Public notice review", "finding_ids": [self.finding.json()["id"]]}

    def post(self, path, fields):
        return self.client.post(self.base + path, fields, content_type="application/json")

    def allow_export(self):
        self.original.report_allowed = True
        self.original.save(update_fields=["report_allowed"])

    def freeze(self):
        preview = self.post("/reports/preview", self.selection)
        self.assertEqual(preview.status_code, 200)
        request = {**self.selection, "preview_token": preview.json()["preview_token"]}
        frozen = self.post("/reports", request)
        self.assertEqual(frozen.status_code, 201)
        return frozen.json(), request

    def test_frozen_pdf_contains_only_selected_passage_and_rechecks_current_grant(self):
        self.assertEqual(self.post("/reports/preview", self.selection).status_code, 404)
        self.allow_export()
        revision, request = self.freeze()
        retry = self.post("/reports", request)
        self.assertEqual(retry.status_code, 200)
        self.assertEqual(retry.json()["id"], revision["id"])
        pdf = self.client.get(revision["download_url"]).content
        with pdfium.PdfDocument(pdf) as document:
            self.assertEqual(len(document), 2)
            position, link = ctypes.c_int(), pdfium_raw.FPDF_LINK()
            first_page = document[0]
            self.assertTrue(pdfium_raw.FPDFLink_Enumerate(first_page, ctypes.byref(position), ctypes.byref(link)))
            dest = pdfium_raw.FPDFLink_GetDest(document, link)
            self.assertTrue(dest)
            self.assertEqual(pdfium_raw.FPDFDest_GetDestPageIndex(document, dest), 1)
            first_page.close()
            texts = []
            for page in document:
                text = page.get_textpage()
                texts.append(text.get_text_bounded())
                text.close()
                page.close()
        self.assertIn("The correction extends the deadline.", texts[0])
        for value in ("Source appendix", self.original.filename, self.original.sha256, self.anchor.quote,
                      self.anchor.locator, "Synthetic registry", "Published 2026-12-01"):
            self.assertIn(value, texts[1])
        self.assertNotIn("Unselected private passage", "".join(texts))
        self.assertNotIn(self.inv.title, "".join(texts))

        with self.assertRaises(DatabaseError), transaction.atomic():
            ReportRevision.objects.filter(pk=revision["id"]).update(pdf=b"replaced")
        self.original.report_allowed = False
        self.original.save(update_fields=["report_allowed"])
        self.assertEqual(self.client.get(revision["download_url"]).status_code, 404)
        self.assertEqual(self.client.get(self.base + "/reports").json()["reports"], [])
        self.assertEqual(self.post("/reports", request).status_code, 404)
        stranger = get_user_model().objects.create_user(username="synthetic-other-editor")
        other = Investigation.objects.create(title="Other", owner=stranger, matter=Matter.objects.create())
        self.client.force_login(stranger)
        cross = self.client.post(f"/api/investigations/{other.pk}/findings", {
            "title": "Wrong source", "body": "Unrelated", "citations": [{"anchor_id": self.anchor.pk, "role": "supports"}],
        }, content_type="application/json")
        self.assertEqual(cross.status_code, 404)
        self.assertEqual(self.client.get(revision["download_url"]).status_code, 404)

    def test_illustrated_report_uses_only_selected_anchors_and_freezes_diagrams(self):
        self.allow_export()
        self.selection.update(summary="Summary for review", template="illustrated")
        first, second = [self.post("/entities", {
            "request_id": str(uuid4()), "kind": "organization", "label": label, "anchor_id": self.anchor.pk,
        }).json()["id"] for label in ("North Works", "Harbour Office")]
        relation = self.post("/relationships", {"request_id": str(uuid4()), "kind": "supplies",
                             "source_id": first, "target_id": second, "anchor_ids": [self.anchor.pk]}).json()["id"]
        event = self.post("/timeline", {"request_id": str(uuid4()), "title": "Dispatch", "precision": "day",
                          "date_start": "2026-01-12", "relationship_id": relation,
                          "anchor_ids": [self.anchor.pk]}).json()["id"]
        other = SourceAnchor.objects.create(acquisition=self.original, kind="file")
        for title, anchors in [("Dock", [self.anchor.pk]), ("Private location", [self.anchor.pk, other.pk])]:
            saved = self.post("/places", {"request_id": str(uuid4()), "title": title, "precision": "point",
                              "latitude": 12.345, "longitude": 179.75, "event_id": event, "anchor_ids": anchors})
            self.assertEqual(saved.status_code, 201, saved.content)
        revision, request = self.freeze()
        frozen = ReportRevision.objects.get(pk=revision["id"])
        self.assertEqual([f["heading"] for f in frozen.manifest["figures"]],
                         ["Timeline", "Location map", "Relationship graph"])
        with pdfium.PdfDocument(bytes(frozen.pdf)) as doc:
            text = " ".join(page.get_textpage().get_text_bounded() for page in doc)
        for value in ("Summary for review", "Dispatch", "Dock", "North Works"):
            self.assertIn(value, text)
        self.assertNotIn("Private location", text)
        self.assertEqual(self.post("/reports", {**request, "summary": "Changed"}).status_code, 409)
        self.client.delete(self.base + f"/timeline/{event}")
        self.assertEqual(self.post("/reports", request).status_code, 409)
        self.assertEqual(self.client.get(revision["download_url"]).content, bytes(frozen.pdf))

    def test_selection_is_pinned_and_changed_or_unverified_evidence_blocks_export(self):
        self.allow_export()
        revision, previous = self.freeze()
        status = self.client.patch(
            self.base + f"/findings/{self.finding.json()['id']}", {"body": "The correction needs further review."},
            content_type="application/json",
        ).status_code
        self.assertEqual(status, 200)
        self.assertEqual(self.post("/reports", previous).status_code, 409)
        self.assertEqual(self.client.get(revision["download_url"]).status_code, 200)
        original_path(self.inv.matter_id, self.original.sha256).unlink()
        self.assertEqual(self.client.get(revision["download_url"]).status_code, 409)
        self.assertEqual(self.post("/reports/preview", self.selection).status_code, 409)
        self.original.read_allowed = False
        self.original.save(update_fields=["read_allowed"])
        self.assertEqual(self.client.get(self.base + "/findings").json()["findings"], [])

    def test_repeat_warning_only_uses_selected_sources_and_freezes_the_review(self):
        self.allow_export()
        copy, _ = capture(self.inv, self.user, SimpleUploadedFile("mirror.txt", b"Rephrased by a second outlet."), {
            "request_id": uuid4(),
        })
        anchor = SourceAnchor.objects.create(acquisition=copy, kind="file")
        copy.report_allowed = True
        copy.save(update_fields=["report_allowed"])
        for source in (self.original, copy):
            result = self.client.patch(self.base + f"/originals/{source.pk}/assessment", {
                "origin": "Private upstream interview", "rationale": "Private assessment note", "rating": "high",
            }, content_type="application/json")
            self.assertEqual(result.status_code, 200)
        second = self.post("/findings", {"title": "Second account", "body": "The source repeats the notice.",
            "review_date": "2026-12-28", "citations": [{"anchor_id": anchor.pk, "role": "qualifies"}]})
        self.assertEqual(second.status_code, 201)
        self.assertEqual(second.json()["repeats"], [])
        both = self.post("/findings/check-sources", {"anchor_ids": [self.anchor.pk, anchor.pk]}).json()
        self.assertEqual(both["repeats"][0]["original_ids"], [self.original.pk, copy.pk])
        self.assertEqual(self.post("/reports/preview", self.selection).json()["repeats"], [])
        self.selection["finding_ids"].append(second.json()["id"])
        revision, previous = self.freeze()
        row = ReportRevision.objects.get(pk=revision["id"])
        self.assertEqual(row.manifest["repeats"][0]["reason"], "declared_origin")
        self.assertEqual(row.manifest["repeats"][0]["source_numbers"], [1, 2])
        self.assertEqual(row.manifest["findings"][1]["review_date"], "2026-12-28")
        self.assertEqual([s["reliability"] for s in row.manifest["sources"]], ["high", "high"])
        self.assertNotIn("Private upstream interview", str(row.manifest))
        self.assertNotIn("Private assessment note", str(row.manifest))
        self.client.patch(self.base + f"/originals/{copy.pk}/assessment", {"rating": "low"}, content_type="application/json")
        self.assertEqual(self.post("/reports", previous).status_code, 409)
        self.assertEqual(self.client.get(revision["download_url"]).content, bytes(row.pdf))
