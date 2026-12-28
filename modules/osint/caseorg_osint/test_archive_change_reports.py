from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import pypdfium2 as pdfium
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from caseorg_core.workspaces.models import Matter

from .documents.scope import original_path
from .models import Investigation, SourceAnchor
from .report_models import Finding
from .wacz_fixture import FIRST, SECOND, PAGE_URL, sample_wacz


class ArchiveChangeReportTests(TestCase):
    def setUp(self):
        self.enterContext(self.settings(OSINT_VAULT_DIR=Path(self.enterContext(TemporaryDirectory()))))
        self.owner = get_user_model().objects.create_user(username="archive-reporter")
        self.client.force_login(self.owner)
        self.inv = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Harbour")
        self.base = f"/api/investigations/{self.inv.pk}"
        self.first = self.upload(sample_wacz())
        self.path = f"{self.base}/originals/{self.first['id']}/wacz/pages/1/compare"
        self.fields = {"other_original": self.first["id"], "other_page": 2}

    def upload(self, data, **fields):
        response = self.client.post(self.base + "/wacz", {
            "file": SimpleUploadedFile("survey.wacz", data), "request_id": str(uuid4()),
            "preview_sha256": sha256(data).hexdigest(), **fields,
        })
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def choices(self):
        result = self.client.get(self.path, self.fields)
        self.assertEqual(result.status_code, 200, result.content)
        return result.json()["report_changes"]

    def post_selection(self, **selection):
        return self.client.post(self.path + "/findings", {**self.fields, **selection},
                                content_type="application/json")

    def add(self, choice):
        return self.post_selection(change_key=choice["key"])

    def test_batch_reuses_findings_and_cites_both_visits_in_selection_order(self):
        choices = self.choices()
        text = next(change for change in choices if change["kind"] == "text" and "opened" in change["body"])
        added = self.add(text)
        self.assertEqual(added.status_code, 201, added.content)
        resource = next(change for change in choices if change["kind"] == "resource")
        payload = next(change for change in choices if change["kind"] == "payload")
        selected = [payload, text, resource]
        keys = [change["key"] for change in selected]
        batch = self.post_selection(change_keys=keys)
        self.assertEqual(batch.status_code, 201, batch.content)
        ids = batch.json()["ids"]
        self.assertEqual(ids[1], added.json()["id"])
        retry = self.post_selection(change_keys=list(reversed(keys)))
        self.assertEqual((retry.status_code, retry.json()["ids"]), (200, list(reversed(ids))))
        self.assertEqual(Finding.objects.count(), len(selected))
        self.assertEqual(SourceAnchor.objects.filter(kind="wacz").count(), 2)
        self.client.patch(self.base + f"/originals/{self.first['id']}", {"report_allowed": True},
                          content_type="application/json")
        selection = {"title": "Harbour comparison", "finding_ids": ids}
        preview = self.client.post(self.base + "/reports/preview", selection, content_type="application/json")
        self.assertEqual(preview.status_code, 200, preview.content)
        report = preview.json()
        for finding in report["findings"]:
            self.assertEqual([(c["number"], c["capture_side"]) for c in finding["citations"]],
                             [(1, "baseline"), (2, "comparison")])
        self.assertEqual([(s["source_url"], s["captured_at"].replace("+00:00", "Z")) for s in report["sources"]],
                         [(PAGE_URL, FIRST), (PAGE_URL, SECOND)])
        self.assertEqual([finding["body"] for finding in report["findings"]], [change["body"] for change in selected])
        frozen = self.client.post(self.base + "/reports", {**selection, "preview_token": report["preview_token"]},
                                  content_type="application/json")
        self.assertEqual(frozen.status_code, 201, frozen.content)
        with pdfium.PdfDocument(self.client.get(frozen.json()["download_url"]).content) as document:
            pages = "\n".join(page.get_textpage().get_text_bounded() for page in document)
        for expected in ("opened", "closed", "Baseline capture", "Comparison capture", FIRST, SECOND):
            self.assertIn(expected, pages)

    def test_rejected_batches_leave_no_findings_or_capture_anchors(self):
        key = self.choices()[0]["key"]
        invalid = [
            ({"change_keys": [key, "0" * 64]}, 409),
            ({"change_keys": [key, key]}, 400),
            ({"change_keys": []}, 400),
            ({"change_keys": [f"{n:064x}" for n in range(41)]}, 400),
            ({"change_key": key, "change_keys": [key]}, 400),
        ]
        for selection, status in invalid:
            with self.subTest(selection=selection):
                response = self.post_selection(**selection)
                self.assertEqual(response.status_code, status, response.content)
        self.assertFalse(Finding.objects.exists())
        self.assertFalse(SourceAnchor.objects.filter(kind="wacz").exists())

    def test_different_archive_versions_recheck_both_grants_and_bytes(self):
        second = self.upload(sample_wacz(omit_second=True), previous=self.first["id"])
        self.fields.update(other_original=second["id"], other_page=1)
        self.assertEqual(self.choices(), [])
        self.path = self.path.replace("/pages/1/", "/pages/2/")
        payload = next(change for change in self.choices() if change["kind"] == "payload")
        self.assertEqual(self.add({"key": "0" * 64}).status_code, 409)
        added = self.add(payload)
        self.assertEqual(added.status_code, 201, added.content)
        selection = {"title": "Revision comparison", "finding_ids": [added.json()["id"]]}
        self.client.patch(self.base + f"/originals/{self.first['id']}", {"report_allowed": True},
                          content_type="application/json")
        preview = self.base + "/reports/preview"
        self.assertEqual(self.client.post(preview, selection, content_type="application/json").status_code, 404)
        permissions = self.base + f"/originals/{second['id']}"
        self.client.patch(permissions, {"report_allowed": True}, content_type="application/json")
        result = self.client.post(preview, selection, content_type="application/json")
        self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual([s["version"] for s in result.json()["sources"]], [1, 2])
        self.client.patch(permissions, {"read_allowed": False}, content_type="application/json")
        self.assertEqual(self.add(payload).status_code, 404)
        self.client.patch(permissions, {"read_allowed": True, "report_allowed": True}, content_type="application/json")
        preserved = original_path(self.inv.matter_id, second["sha256"])
        damaged = preserved.with_name("synthetic-corrupt-copy")
        damaged.write_bytes(b"?" * second["size"])
        damaged.replace(preserved)
        self.assertEqual(self.add(payload).status_code, 409)
        self.assertEqual(self.client.post(preview, selection, content_type="application/json").status_code, 409)
        self.assertEqual(Finding.objects.count(), 1)

    def test_edit_keeps_pinned_citations_and_requires_review_of_new_wording(self):
        choice = next(change for change in self.choices() if change["kind"] == "payload")
        added = self.add(choice)
        self.assertEqual(added.status_code, 201, added.content)
        finding = Finding.objects.get(pk=added.json()["id"])
        anchors = list(finding.citations.values_list("anchor_id", flat=True))
        url = self.base + f"/findings/{finding.pk}"
        cites = [{"anchor_id": anchor_id, "role": "supports"} for anchor_id in anchors]
        self.assertEqual(self.client.patch(url, {"citations": cites[:1]}, content_type="application/json").status_code, 400)
        body = "The two recorded page responses have distinct fingerprints."
        edited = self.client.patch(url, {"citations": cites, "body": body}, content_type="application/json")
        self.assertEqual(edited.status_code, 200, edited.content)
        self.assertEqual([c["capture_side"] for c in edited.json()["citations"]], ["baseline", "comparison"])
        self.assertEqual(self.add(choice).status_code, 409)
        refreshed = next(change for change in self.choices() if change["kind"] == "payload")
        self.assertEqual(refreshed["body"], body)
        self.assertEqual(self.add(refreshed).json()["id"], finding.pk)
