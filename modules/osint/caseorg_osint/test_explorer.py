"""Synthetic checks at the boundaries between search, navigation and source permissions."""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from caseorg_core.workspaces.models import Matter

from .documents.scope import original_path
from .models import Acquisition, Investigation, ResearchEntry


class ExplorerTests(TestCase):
    def setUp(self):
        self.enterContext(self.settings(OSINT_VAULT_DIR=Path(self.enterContext(TemporaryDirectory()))))
        self.owner = get_user_model().objects.create_user(username="synthetic-explorer")
        self.client.force_login(self.owner)
        self.inv = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Harbour")
        self.base = f"/api/investigations/{self.inv.pk}"

    def write(self, path, method="post", **fields):
        response = getattr(self.client, method)(self.base + path, fields, content_type="application/json")
        self.assertIn(response.status_code, (200, 201), response.content)
        return response.json()

    def source(self, text):
        source = self.client.post(self.base + "/originals", {
            "request_id": str(uuid4()), "file": SimpleUploadedFile("log.txt", text.encode()),
        }).json()
        return self.write(f"/originals/{source['id']}/anchors", kind="text", page=1, start=0, end=len(text))

    def groups(self, path, **params):
        response = self.client.get(self.base + path, params)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn("no-store", response["Cache-Control"])
        return {g["kind"]: g for g in response.json()["groups"] if g["total"]}

    def test_literal_search_returns_exact_locations_and_isolates_other_investigations(self):
        anchor = self.source("Pier 5%_A")
        self.write("/research", title="Inspection", notes="Pier 5%_a")
        other = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Other")
        ResearchEntry.objects.create(investigation=other, title="Pier 5%_A")
        ResearchEntry.objects.create(investigation=self.inv, title="Pier 501A")
        raw = b"Name,Number,Other\nVessel,1,Pier 5%_A\n"
        upload = self.client.post(self.base + "/datasets", {
            "file": SimpleUploadedFile("log.csv", raw), "title": "Inventory", "edition": "First",
            "preview_sha256": sha256(raw).hexdigest(), "request_id": str(uuid4()),
            "label_column": 0, "identifier_column": 1,
        })
        self.assertEqual(upload.status_code, 201, upload.content)
        hits = self.groups("/search", q="5%_a")
        self.assertEqual(hits["research"]["total"], 1)
        self.assertEqual(hits["records"]["items"][0]["row"], 2)
        self.assertEqual(hits["originals"]["items"][0]["page"], 1)
        self.assertEqual(hits["citations"]["items"][0]["anchor_id"], anchor["id"])
        self.assertEqual(self.client.get(self.base + "/search", {"q": " "}).status_code, 400)
        self.assertEqual(self.client.get(self.base + "/search", {"q": "A", "kind": "private"}).status_code, 400)

    def test_missing_file_hides_its_excerpts_but_preserves_other_results(self):
        saved = self.source("Pier requires inspection")
        self.write("/research", title="Pier log", notes="Check the dates")
        source = Acquisition.objects.get(pk=saved["acquisition"])
        original_path(self.inv.matter_id, source.sha256).unlink()
        groups = self.groups("/search", q="pier")
        for key in ("originals", "citations"):
            self.assertEqual(groups[key]["items"], [])
            self.assertEqual(groups[key]["unavailable"], 1)
        self.assertEqual(groups["research"]["items"][0]["title"], "Pier log")
        self.assertEqual(self.client.get(f"{self.base}/originals/{source.pk}/backlinks").status_code, 409)

    def test_dashboard_and_search_hide_the_entire_record_on_withdrawal(self):
        anchor = self.source("Sparrow")
        other = self.source("Harbour")
        first = self.write("/work", title="Sparrow", request_id=str(uuid4()), kind="lead", due_on="2026-01-01",
                           follow_up_on="2026-01-02", anchor_ids=[anchor["id"], other["id"]])
        self.write("/work", title="Completed", request_id=str(uuid4()), status="done")
        path = self.base + "/dashboard?today=2026-01-02"
        summary = self.client.get(path).json()
        self.assertEqual(summary["counts"]["work"], 2)
        self.assertEqual([summary["work"][k] for k in ("total", "overdue", "follow_up")], [1, 1, 1])
        self.assertEqual(summary["work"]["items"][0]["id"], first["id"])
        self.assertEqual(self.groups("/search", q="sparrow")["work"]["total"], 1)
        Acquisition.objects.filter(pk=other["acquisition"]).update(read_allowed=False)
        summary = self.client.get(path).json()
        self.assertEqual(summary["counts"]["work"], 1)
        self.assertEqual(summary["work"]["total"], 0)
        self.assertNotIn("Sparrow", [i["title"] for i in summary["recent"]])
        self.assertNotIn("work", self.groups("/search", q="sparrow"))
        self.assertFalse(self.groups(f"/originals/{anchor['acquisition']}/backlinks"))
        self.client.force_login(get_user_model().objects.create_user(username="synthetic-other"))
        self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.client.get(self.base + "/search?q=Sparrow").status_code, 404)

    def test_frozen_report_and_previous_assessment_remain_linked_after_finding_edit(self):
        old, new = self.source("First"), self.source("Replacement")
        Acquisition.objects.filter(pk=old["acquisition"]).update(report_allowed=True)
        finding = self.write("/findings", title="Initial view", body="Planned closure",
                             citations=[{"anchor_id": old["id"], "role": "supports"}])
        option, = self.client.get(self.base + "/hypotheses/choices").json()["findings"]
        self.write("/hypotheses", title="Closure", request_id=str(uuid4()),
                   links=[{"finding_id": finding["id"], "role": "supports", "token": option["token"]}])
        selection = {"title": "Saved account", "finding_ids": [finding["id"]]}
        preview = self.write("/reports/preview", **selection)
        report = self.write("/reports", **selection, preview_token=preview["preview_token"])
        path = f"/originals/{old['acquisition']}/backlinks"
        self.assertEqual(set(self.groups(path)), {"findings", "hypotheses", "reports"})
        self.write(f"/findings/{finding['id']}", method="patch", body="New account",
                   citations=[{"anchor_id": new["id"], "role": "qualifies"}])
        links = self.groups(path, anchor_id=old["id"])
        self.assertEqual(set(links), {"hypotheses", "reports"})
        self.assertIn("[1]", links["reports"]["items"][0]["label"])
        self.assertIn("when assessed", links["hypotheses"]["items"][0]["label"])
        self.assertEqual(self.client.get(self.base + path, {"anchor_id": new["id"]}).status_code, 404)
        frozen = self.base + "/reports/" + str(report["id"])
        self.assertEqual(self.client.get(frozen).json()["preview"], preview)
        self.assertEqual(set(self.groups("/search", q="planned closure")), {"reports"})
        Acquisition.objects.filter(pk=old["acquisition"]).update(report_allowed=False)
        self.assertNotIn("reports", self.groups(path))
        self.assertFalse(self.groups("/search", q="planned closure"))
        self.assertEqual(self.client.get(frozen).status_code, 404)

    def test_workspace_search_and_attention_respect_permissions(self):
        anchor = self.source("Freight")
        self.write("/findings", title="Freight", body="Conflict",
                   citations=[{"anchor_id": anchor["id"], "role": "contradicts"}])
        self.write("/work", title="Freight", kind="lead", request_id=str(uuid4()), anchor_ids=[anchor["id"]])
        other = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Depot")
        ResearchEntry.objects.create(investigation=other, title="Freight")
        stranger = get_user_model().objects.create_user(username="other")
        private = Investigation.objects.create(owner=stranger, matter=Matter.objects.create(), title="Private")
        ResearchEntry.objects.create(investigation=private, title="Freight")

        def matches():
            return [i["title"] for i in self.client.get("/api/workspace-search?q=Freight").json()["matches"]]

        def attention():
            return self.client.get(self.base + "/dashboard").json()["attention"]

        self.assertEqual(matches(), ["Depot", "Harbour"])
        self.assertEqual(attention()["Contradictory citations"]["total"], 1)
        self.assertEqual(attention()["Unresolved leads"]["total"], 1)
        Acquisition.objects.filter(pk=anchor["acquisition"]).update(read_allowed=False)
        self.assertEqual(matches(), ["Depot"])
        self.assertFalse(any(g["total"] for g in attention().values()))
