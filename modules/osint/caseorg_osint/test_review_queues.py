from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from caseorg_core.workspaces.models import Matter

from .acquisitions import capture
from .documents.scope import original_path
from .models import FindingReview, Investigation, SourceAnchor


class ReviewQueueTests(TestCase):
    def setUp(self):
        self.enterContext(self.settings(OSINT_VAULT_DIR=Path(self.enterContext(TemporaryDirectory()))))
        self.owner = get_user_model().objects.create_user(username="synthetic-queue")
        self.client.force_login(self.owner)
        self.inv = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Repair log")
        self.base = f"/api/investigations/{self.inv.pk}"
        self.source, _ = capture(self.inv, self.owner, SimpleUploadedFile("notes.txt", b"Pier closed"), {
            "request_id": uuid4(),
        })
        self.anchor = SourceAnchor.objects.create(acquisition=self.source, kind="file")
        self.finding = self.post("/findings", title="Pier reopened", body="Check contradicting statement.",
                                 citations=[{"anchor_id": self.anchor.pk, "role": "contradicts"}]).json()
        self.path = f"/review/findings/{self.finding['id']}"

    def post(self, url, **fields):
        return self.client.post(self.base + url, fields, content_type="application/json")

    def queue(self, name="pending", today="2027-01-04"):
        response = self.client.get(self.base + "/review/queues", {"queue": name, "today": today})
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def test_private_decision_due_date_changed_evidence_and_stale_window(self):
        work = self.queue()
        item, = work["items"]
        self.assertEqual(work["counts"]["sources"], 1)
        self.assertIn("Contradicting evidence", item["flags"])
        decision = self.post(self.path, token=item["token"], note="Private reminder", next_on="2027-01-08")
        self.assertEqual(decision.status_code, 200, decision.content)
        self.assertEqual(self.post(self.path, token=item["token"]).status_code, 409)
        self.assertEqual(self.queue()["counts"]["pending"], 0)
        later, = self.queue("scheduled")["items"]
        self.assertEqual(later["note"], "Private reminder")
        self.assertEqual(self.queue(today="2027-01-08")["counts"]["pending"], 1)
        self.assertEqual(self.client.get(self.base + "/findings").json()["findings"], [self.finding])
        self.assertEqual(self.post(self.path, token=later["token"]).status_code, 200)
        saved, = self.queue("reviewed")["items"]
        self.client.patch(f"{self.base}/originals/{self.source.pk}/assessment", {"rating": "low"},
                          content_type="application/json")
        updated = self.queue()
        self.assertEqual(updated["counts"]["sources"], 0)
        self.assertEqual(updated["counts"]["pending"], 1)
        self.assertIn("Low reliability", updated["items"][0]["flags"])
        self.assertTrue(updated["items"][0]["changed"])
        self.assertEqual(self.post(self.path, token=saved["token"]).status_code, 409)

    def test_unresolved_and_withdrawn_sources_are_scoped_on_every_queue(self):
        fields = {"title": "Pier", "anchor_ids": [self.anchor.pk], "precision": "unknown"}
        self.assertEqual(self.post("/places", request_id=str(uuid4()), **fields).status_code, 201)
        self.assertEqual(self.post("/timeline", request_id=str(uuid4()), **fields).status_code, 201)
        work = self.queue()
        for name in ("events", "places", "sources"):
            self.assertEqual(len(self.queue(name)["items"]), 1)
        token = work["items"][0]["token"]
        original_path(self.inv.matter_id, self.source.sha256).unlink()
        self.assertEqual(self.post(self.path, token=token).status_code, 409)
        self.assertFalse(FindingReview.objects.exists())
        self.source.read_allowed = False
        self.source.save(update_fields=["read_allowed"])
        self.assertEqual(sum(self.queue()["counts"].values()), 0)
        self.assertEqual(self.post(self.path, token=token).status_code, 404)

    def test_due_counts_and_flags_respect_citation_and_analyst_boundaries(self):
        day = "2027-01-03"
        url = f"/api/review/alerts?today={day}"
        fields = {"original_id": self.source.pk, "anchor_id": self.anchor.pk, "note": "Check pier",
                  "due_on": day}
        flag = self.post("/review/flags", **fields)
        self.assertEqual(flag.status_code, 201, flag.content)
        self.assertEqual(self.post("/review/flags", **fields).status_code, 409)
        self.assertEqual(self.queue("flags")["items"][0]["note"], "Check pier")
        search = self.post("/review/searches", name="Pier", query="pier", target="originals", alert_existing=True)
        self.assertEqual(search.status_code, 201, search.content)
        item, = self.queue()["items"]
        self.assertEqual(self.post(self.path, token=item["token"], next_on=day).status_code, 200)
        self.assertEqual(self.client.get(url).json()["alerts"], {str(self.inv.pk): 3})
        self.assertEqual(self.client.get("/api/review/alerts?today=2027-01-02").json()["alerts"], {str(self.inv.pk): 1})
        other = get_user_model().objects.create_user(username="synthetic-queue-other")
        self.client.force_login(other)
        self.assertEqual(self.client.get(url).json()["alerts"], {})
        self.assertEqual(self.post("/review/flags", **fields).status_code, 404)
        self.client.force_login(self.owner)
        self.assertEqual(self.post("/review/flags", **fields, revision=1, completed=True).status_code, 200)
        self.assertEqual(self.queue("completed")["counts"]["flags"], 0)
        self.assertEqual(self.client.get(url).json()["alerts"], {str(self.inv.pk): 2})
        self.source.read_allowed = False
        self.source.save(update_fields=["read_allowed"])
        self.assertEqual(self.queue("completed")["items"], [])
        self.assertEqual(self.client.get(url).json()["alerts"], {})
