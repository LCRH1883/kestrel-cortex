from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from caseorg_core.workspaces.models import Matter

from .documents.scope import original_path
from .models import Investigation, SourceAnchor


class TimelineTests(TestCase):
    def setUp(self):
        self.enterContext(self.settings(OSINT_VAULT_DIR=Path(self.enterContext(TemporaryDirectory()))))
        owner = get_user_model().objects.create_user(username="synthetic-timeline")
        self.inv = Investigation.objects.create(owner=owner, matter=Matter.objects.create(), title="Public notices")
        self.client.force_login(owner)
        self.base = f"/api/investigations/{self.inv.pk}"
        self.url = self.base + "/timeline"
        self.original, self.anchor = self.passage("Approved on 3 July")

    def post(self, url, fields):
        return self.client.post(url, fields, content_type="application/json")

    def passage(self, text):
        original = self.client.post(self.base + "/originals", {
            "request_id": str(uuid4()), "file": SimpleUploadedFile("notice.txt", text.encode()),
        }).json()
        anchor = self.post(f"{self.base}/originals/{original['id']}/anchors",
                           {"kind": "text", "page": 1, "start": 0, "end": len(text)}).json()
        return original, anchor["id"]

    def fields(self, **changes):
        return {"request_id": str(uuid4()), "title": "Approval", "anchor_ids": [self.anchor], "precision": "day",
                "date_start": "2024-07-03", **changes}

    def test_partial_dates_and_undated_events_have_stable_chronological_pages(self):
        unknown = self.post(self.url, self.fields(precision="unknown", date_start=None)).json()
        month = self.post(self.url, self.fields(precision="month", date_start="2024-02-18", approximate=True)).json()
        year = self.post(self.url, self.fields(precision="year", date_start="2023-09-15")).json()
        span = self.post(self.url, self.fields(precision="range", date_end="2024-07-08")).json()
        self.assertEqual((month["date_start"], month["date_end"], month["approximate"]),
                         ("2024-02-01", "2024-02-29", True))
        self.assertEqual((year["date_start"], year["date_end"]), ("2023-01-01", "2023-12-31"))
        self.assertEqual((unknown["date_start"], unknown["date_end"]), (None, None))
        rows = self.client.get(self.url).json()["events"]
        self.assertEqual([e["id"] for e in rows], [e["id"] for e in [year, month, span, unknown]])
        self.assertNotIn("citations", rows[0])
        located = self.client.get(self.url, {"event_id": unknown["id"], "page_size": 1}).json()
        self.assertEqual((located["page"], located["events"]), (4, [rows[-1]]))
        self.assertEqual(self.post(self.url, self.fields(precision="range", date_end="2023-01-01")).status_code, 400)

    def test_retry_correct_and_retract_while_preserving_citations(self):
        fields = self.fields()
        created = self.post(self.url, fields)
        self.assertEqual(created.status_code, 201, created.content)
        event = created.json()
        detail = f"{self.url}/{event['id']}"
        self.assertEqual(self.post(self.url, fields).json(), event)
        self.assertEqual(self.post(self.url, {**fields, "title": "Another assertion"}).status_code, 409)
        cite, = event["citations"]
        self.assertEqual((cite["anchor_id"], cite["original_id"], cite["version"], cite["sha256"], cite["quote"]),
                         (self.anchor, self.original["id"], 1, self.original["sha256"], "Approved on 3 July"))
        updated = self.client.patch(detail, {"precision": "month", "note": "Day unconfirmed."},
                                    content_type="application/json").json()
        self.assertEqual((updated["date_start"], updated["date_end"], updated["citations"]),
                         ("2024-07-01", "2024-07-31", [cite]))
        self.assertEqual(self.client.get(self.url, {"anchor_id": self.anchor}).json()["total"], 1)
        self.assertEqual(self.client.patch(detail, {"anchor_ids": []}, content_type="application/json").status_code, 400)
        self.assertEqual(self.client.delete(detail).status_code, 204)
        self.assertEqual(self.client.get(self.url).json()["total"], 0)
        self.assertEqual(self.post(self.url, fields).status_code, 404)
        self.assertTrue(SourceAnchor.objects.filter(pk=self.anchor).exists())

    def test_relationship_scope_and_all_originals_control_detail_counts_and_backlinks(self):
        proof, proof_anchor = self.passage("Two organizations signed")
        source, target = [self.post(self.base + "/entities", {
            "request_id": str(uuid4()), "label": name, "kind": "organization", "anchor_id": proof_anchor,
        }).json()["id"] for name in ["Alder", "Birch"]]
        relation = self.post(self.base + "/relationships", {
            "request_id": str(uuid4()), "source_id": source, "target_id": target,
            "kind": "signed with", "anchor_ids": [proof_anchor],
        }).json()["id"]
        event = self.post(self.url, self.fields(relationship_id=relation)).json()
        detail = f"{self.url}/{event['id']}"
        query = {"anchor_id": self.anchor, "event_id": event["id"]}
        self.assertEqual(self.client.get(self.url, {"relationship_id": relation}).json()["total"], 1)
        for original in [proof, self.original]:
            grant = f"{self.base}/originals/{original['id']}"
            self.client.patch(grant, {"read_allowed": False}, content_type="application/json")
            self.assertEqual(self.client.get(self.url).json()["total"], 0)
            self.assertEqual(self.client.get(detail).status_code, 404)
            self.assertEqual(self.client.get(self.url, query).status_code, 404)
            self.client.patch(grant, {"read_allowed": True}, content_type="application/json")

        other = Investigation.objects.create(owner=self.inv.owner, matter=Matter.objects.create(), title="Another file")
        other_url = f"/api/investigations/{other.pk}/timeline"
        self.assertEqual(self.client.get(other_url, {"event_id": event["id"]}).status_code, 404)
        self.assertEqual(self.post(other_url, self.fields(relationship_id=relation)).status_code, 404)
        original_path(self.inv.matter_id, proof["sha256"]).unlink()
        self.assertEqual(self.client.get(detail).status_code, 409)
        self.assertEqual(self.client.get(self.url).status_code, 409)
        self.assertEqual(self.client.delete(f"{self.base}/relationships/{relation}").status_code, 204)
        self.assertEqual(self.client.get(self.url).json()["total"], 0)
