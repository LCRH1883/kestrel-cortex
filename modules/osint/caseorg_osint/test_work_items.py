from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from caseorg_core.workspaces.models import Matter

from .acquisitions import capture
from .documents.scope import original_path
from .models import Investigation, SourceAnchor
from .work_service import readable_work_items


class WorkItemTests(TestCase):
    def setUp(self):
        self.enterContext(self.settings(OSINT_VAULT_DIR=Path(self.enterContext(TemporaryDirectory()))))
        self.owner = get_user_model().objects.create_user(username="synthetic-work")
        self.client.force_login(self.owner)
        self.inv = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Harbor log")
        self.base = f"/api/investigations/{self.inv.pk}"
        self.url = self.base + "/work"

    def anchor(self, text):
        source, _ = capture(self.inv, self.owner, SimpleUploadedFile("log.txt", text.encode()), {"request_id": uuid4()})
        return SourceAnchor.objects.create(acquisition=source, kind="file")

    def post(self, **fields):
        return self.client.post(self.url, {"request_id": str(uuid4()), "title": "Check pier", **fields},
                                content_type="application/json")

    def patch(self, url, revision=1, **fields):
        return self.client.patch(url, {"revision": revision, **fields}, content_type="application/json")

    def test_convert_without_losing_evidence_and_reject_duplicate_or_stale_updates(self):
        anchor = self.anchor("Pier closed")
        fields = {"request_id": str(uuid4()), "kind": "lead", "notes": "Check the notice",
                  "next_step": "Compare dates", "anchor_ids": [anchor.pk], "follow_up_on": "2027-01-06"}
        created = self.post(**fields)
        self.assertEqual(created.status_code, 201, created.content)
        lead = created.json()
        self.assertEqual(self.post(**fields).json(), lead)
        self.assertEqual(self.post(**fields, title="Another item").status_code, 409)
        url = f"{self.url}/{lead['id']}"
        task = self.patch(url, kind="task", status="in_progress").json()
        self.assertEqual((task["kind"], task["status"], task["revision"]), ("task", "in_progress", 2))
        self.assertTrue(task["converted_at"])
        self.assertEqual(task["citations"][0]["sha256"], anchor.acquisition.sha256)
        for key in ("id", "notes", "next_step", "citations", "follow_up_on"):
            self.assertEqual(task[key], lead[key])
        self.assertEqual(self.patch(url, status="done").status_code, 409)
        self.assertEqual(self.patch(url, revision=2, kind="lead").status_code, 400)
        self.assertEqual(self.client.get(url).json(), task)
        self.assertEqual(self.client.get(self.url, {"anchor_id": anchor.pk}).json()["total"], 1)

    def test_journal_followup_checks_revision_and_keeps_independent_evidence(self):
        source, second = self.anchor("Old map"), self.anchor("Field note")
        journal = self.base + "/research"
        entry = self.client.post(journal, {"title": "Access", "next_step": "Check pier",
                                 "anchor_ids": [source.pk, second.pk]}, content_type="application/json").json()
        fields = {"kind": "lead", "research_id": entry["id"], "anchor_ids": [source.pk]}
        self.assertEqual(self.post(**fields).status_code, 400)
        self.assertEqual(self.post(**fields, research_revision=2).status_code, 409)
        item = self.post(**fields, research_revision=1).json()
        url = f"{self.url}/{item['id']}"
        self.assertEqual(self.client.get(self.url, {"research_id": entry["id"]}).json()["total"], 1)
        second.acquisition.read_allowed = False
        second.acquisition.save(update_fields=["read_allowed"])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.post(**fields, research_revision=1).status_code, 404)
        second.acquisition.read_allowed = True
        second.acquisition.save(update_fields=["read_allowed"])
        self.assertEqual(self.client.delete(f"{journal}/{entry['id']}?revision=1").status_code, 204)
        saved = self.client.get(url).json()
        self.assertIsNone(saved["research_id"])
        self.assertEqual([ref["anchor_id"] for ref in saved["citations"]], [source.pk])

    def test_local_calendar_filters_ignore_closed_items_and_reopen_restores_reminders(self):
        active = self.post(priority="high", due_on="2027-01-06", follow_up_on="2027-01-05",
                           notes="Compare inspection dates", status="waiting").json()
        self.post(kind="lead", due_on="2027-01-08")
        self.post()

        def ids(**query):
            rows = self.client.get(self.url, {"today": "2027-01-06", **query}).json()["items"]
            return [row["id"] for row in rows]

        self.assertEqual(ids(q="INSPECTION", priority="high", status="active", due="today"), [active["id"]])
        self.assertEqual(ids(due="follow_up"), [active["id"]])
        self.assertEqual(ids(due="overdue"), [])
        self.assertEqual(len(ids(due="upcoming", kind="lead")), 1)
        self.assertEqual(len(ids(due="unscheduled")), 1)
        url = f"{self.url}/{active['id']}"
        self.assertTrue(self.patch(url, status="done").json()["closed_at"])
        self.assertEqual(ids(status="closed"), [active["id"]])
        self.assertEqual(ids(due="follow_up"), [])
        self.assertIsNone(self.patch(url, revision=2, status="open").json()["closed_at"])
        self.assertEqual(ids(due="overdue", today="2027-01-07"), [active["id"]])

    def test_scope_protects_uncited_items_and_each_original_on_list_retry_and_edit(self):
        first, second = self.anchor("Pier closed"), self.anchor("Pier reopened")
        fields = {"request_id": str(uuid4()), "anchor_ids": [first.pk, second.pk]}
        item = self.post(**fields).json()
        url = f"{self.url}/{item['id']}"
        self.post(title="Uncited reminder")
        other = get_user_model().objects.create_user(username="synthetic-other-work")
        self.assertFalse(readable_work_items(self.inv, other).exists())
        different = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Other")
        self.assertEqual(self.client.post(f"/api/investigations/{different.pk}/work",
                                          {**fields, "title": "Other"}, content_type="application/json").status_code, 404)
        original_path(self.inv.matter_id, second.acquisition.sha256).unlink()
        self.assertEqual(self.client.get(url).status_code, 409)
        self.assertEqual(self.patch(url, anchor_ids=[]).status_code, 409)
        second.acquisition.read_allowed = False
        second.acquisition.save(update_fields=["read_allowed"])
        self.assertEqual(self.client.get(self.url).json()["total"], 1)
        self.assertEqual(self.client.get(self.url, {"original_id": first.acquisition_id}).json()["total"], 0)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.patch(url, anchor_ids=[first.pk]).status_code, 404)
        self.assertEqual(self.post(**fields).status_code, 404)
