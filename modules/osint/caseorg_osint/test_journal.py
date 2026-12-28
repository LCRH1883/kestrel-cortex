from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from caseorg_core.workspaces.models import Matter

from .acquisitions import capture
from .documents.scope import original_path
from .journal_service import readable_entries
from .models import Investigation, ResearchEntry, SourceAnchor


class JournalTests(TestCase):
    def setUp(self):
        self.enterContext(self.settings(OSINT_VAULT_DIR=Path(self.enterContext(TemporaryDirectory()))))
        self.owner = get_user_model().objects.create_user(username="synthetic-journal")
        self.inv = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Survey log")
        self.client.force_login(self.owner)
        self.base = f"/api/investigations/{self.inv.pk}"
        self.url = self.base + "/research"

    def anchor(self, data):
        source, _ = capture(self.inv, self.owner, SimpleUploadedFile("survey.txt", data), {"request_id": uuid4()})
        return SourceAnchor.objects.create(acquisition=source, kind="file")

    def post(self, **fields):
        return self.client.post(self.url, {"title": "Survey check", **fields}, content_type="application/json")

    def patch(self, url, **fields):
        return self.client.patch(url, fields, content_type="application/json")

    def test_legacy_notes_and_references_survive_structured_edits(self):
        row = self.post(notes="Look for a station code.").json()
        self.assertEqual((row["outcome"], row["citations"]), ("unrecorded", []))
        item = f"{self.url}/{row['id']}"
        self.assertEqual(self.patch(item, notes="No station code.").status_code, 200)
        saved = self.patch(item, query="Registry station code", outcome="negative",
                           next_step="Check prior years", revision=2).json()
        self.assertEqual((saved["notes"], saved["outcome"], saved["revision"]), ("No station code.", "negative", 3))
        self.assertEqual(self.patch(item, outcome="positive", revision=2).status_code, 409)
        self.assertEqual(self.client.delete(item + "?revision=2").status_code, 409)
        self.assertEqual(self.patch(item, outcome="inconclusive", revision=3).json()["next_step"], "Check prior years")
        self.assertEqual(self.post(outcome="unknown").status_code, 400)
        self.assertEqual(self.post(url="ftp://example.test/log").status_code, 400)
        reference = self.client.post(self.base + "/evidence", {"title": "Old source", "notes": "Unchanged."},
                                     content_type="application/json").json()
        self.assertEqual(set(reference), {"id", "title", "url", "notes", "created_at"})
        self.assertEqual(self.client.delete(item).status_code, 204)

    def test_one_withdrawn_source_hides_the_entire_entry(self):
        first, second = self.anchor(b"Station A"), self.anchor(b"Station B")
        ids = [first.pk, second.pk]
        row = self.post(outcome="positive", anchor_ids=ids).json()
        item = f"{self.url}/{row['id']}"
        self.assertEqual([c["anchor_id"] for c in row["citations"]], ids)
        self.assertEqual(self.client.get(item).json()["citations"][0]["sha256"], first.acquisition.sha256)
        self.assertEqual(self.client.get(self.url).json()["entries"][0]["citation_count"], 2)
        self.assertEqual(self.post(anchor_ids=ids * 2).status_code, 400)
        self.assertEqual(self.post(anchor_ids=list(range(1, 14))).status_code, 400)
        other = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Separate study")
        self.assertEqual(self.client.post(f"/api/investigations/{other.pk}/research",
                                         {"title": "Wrong survey", "anchor_ids": ids},
                                         content_type="application/json").status_code, 404)
        uncited = self.post(title="Other note").json()
        self.assertEqual(self.client.get(self.url).json()["entries"][0]["id"], uncited["id"])
        stranger = get_user_model().objects.create_user(username="synthetic-journal-reader")
        self.assertFalse(readable_entries(self.inv, stranger).exists())
        second.acquisition.read_allowed = False
        second.acquisition.save(update_fields=["read_allowed"])
        self.assertEqual([r["id"] for r in self.client.get(self.url).json()["entries"]], [uncited["id"]])
        self.assertEqual(self.client.get(item).status_code, 404)
        self.assertEqual(self.patch(item, anchor_ids=[first.pk]).status_code, 404)
        self.assertEqual(self.client.delete(item).status_code, 404)
        self.assertEqual(self.post(anchor_ids=ids).status_code, 404)

    def test_verify_existing_and_proposed_pins_before_any_change(self):
        first, second = self.anchor(b"Earlier survey"), self.anchor(b"Later survey")
        row = self.post(anchor_ids=[first.pk]).json()
        item = f"{self.url}/{row['id']}"
        updated = self.patch(item, revision=1, anchor_ids=[second.pk]).json()
        self.assertEqual(updated["citations"][0]["anchor_id"], second.pk)
        original_path(self.inv.matter_id, second.acquisition.sha256).unlink()
        self.assertEqual(self.client.get(item).status_code, 409)
        self.assertEqual(self.patch(item, revision=2, title="Discarded", anchor_ids=[]).status_code, 409)
        self.assertEqual(self.client.delete(item + "?revision=2").status_code, 409)
        self.assertEqual(self.post(anchor_ids=[second.pk]).status_code, 409)
        saved = ResearchEntry.objects.get()
        self.assertEqual((saved.title, saved.revision, saved.citations.get().anchor_id), ("Survey check", 2, second.pk))
