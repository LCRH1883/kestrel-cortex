from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from caseorg_core.workspaces.models import Matter

from .documents.scope import original_path
from .entity_models import Entity
from .models import Investigation, Relationship, SourceAnchor


class RelationshipTests(TestCase):
    def setUp(self):
        vault = self.enterContext(TemporaryDirectory())
        self.enterContext(self.settings(OSINT_VAULT_DIR=Path(vault)))
        self.owner = get_user_model().objects.create_user(username="synthetic-analyst")
        self.inv = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Registry")
        self.client.force_login(self.owner)
        self.base = f"/api/investigations/{self.inv.pk}"
        self.url = self.base + "/relationships"
        self.source, self.target = [self.entity(label) for label in ("Harbour Works", "Harbour Workshop")]
        self.fields = {
            "source_id": self.source.pk, "target_id": self.target.pk, "kind": "supplies", "confidence": "medium",
            "note": "Listed on the public register.", "request_id": str(uuid4()),
        }

    def post(self, url, fields):
        return self.client.post(url, fields, content_type="application/json")

    def entity(self, label):
        original = self.client.post(self.base + "/originals", {
            "request_id": str(uuid4()), "file": SimpleUploadedFile("notice.txt", label.encode()),
        }).json()
        anchor = self.post(f"{self.base}/originals/{original['id']}/anchors",
                           {"kind": "text", "page": 1, "start": 0, "end": len(label)}).json()
        saved = self.post(self.base + "/entities", {
            "request_id": str(uuid4()), "kind": "organization", "label": label, "anchor_id": anchor["id"],
        })
        self.assertEqual(saved.status_code, 201, saved.content)
        return Entity.objects.get(pk=saved.json()["id"])

    def test_dense_groups_split_even_with_a_bridge(self):
        from .network_analysis import communities
        adj = {i: set() for i in range(6)}
        for a, b in [(0, 1), (1, 2), (0, 2), (2, 3), (3, 4), (4, 5), (3, 5)]:
            adj[a].add(b)
            adj[b].add(a)
        self.assertEqual(communities(adj), [[0, 1, 2], [3, 4, 5]])

    def test_analysis_crosses_edges_and_drops_unreadable_paths(self):
        other = self.entity("Pier")
        a, b = self.source.pk, self.target.pk
        for n in [a, other.pk]:
            self.post(self.url, {**self.fields, "source_id": n, "request_id": str(uuid4()),
                                 "anchor_ids": [self.target.anchor_id]})
        def analyse():
            return self.client.get(self.url + "/analysis", {"start": a, "end": other.pk}).json()

        edge = Relationship.objects.get(source=self.source)
        event = self.post(self.base + "/timeline", {
            "title": "Delivery", "precision": "day", "date_start": "2026-01-12", "date_end": "2026-01-12",
            "request_id": str(uuid4()), "relationship_id": edge.pk, "anchor_ids": [self.target.anchor_id]})
        self.assertEqual(event.status_code, 201, event.content)
        data = analyse()
        self.assertEqual(data["events"][0]["title"], "Delivery")
        self.assertEqual(len(data["changes"]), 2)
        self.client.patch(f"{self.url}/{edge.pk}", {"confidence": "high"}, content_type="application/json")
        self.assertIn("medium → high", analyse()["changes"][0]["action"])
        self.assertEqual((len(data["path"]), data["common"], data["leaders"][0]), (2, [b], b))
        self.assertEqual(len(data["groups"][0]), 3)
        self.client.patch(f"{self.base}/originals/{self.target.anchor.acquisition_id}",
                          {"read_allowed": False}, content_type="application/json")
        hidden = analyse()
        self.assertEqual(hidden["groups"], [])
        self.assertEqual(hidden["events"], [])
        self.assertEqual(hidden["changes"], [])

    def test_graph_locates_an_edge_and_preserves_it_through_match_and_undo(self):
        graph = self.url + "/graph"
        a, b = self.source.pk, self.target.pk
        fields = {**self.fields, "anchor_ids": [self.target.anchor_id]}
        first = self.post(self.url, fields).json()["id"]
        second = self.post(self.url, {**fields, "request_id": str(uuid4()), "source_id": b,
                                      "target_id": a, "kind": "buys from", "confidence": "low"}).json()["id"]
        selected = {"page_size": 1, "entity_id": b, "edge_id": second}
        page = self.client.get(graph, selected).json()
        self.assertEqual(page, {
            "page": 2, "page_size": 1, "total": 2,
            "nodes": [{"id": a, "label": self.source.label}, {"id": b, "label": self.target.label}],
            "edges": [{"id": second, "source": b, "target": a, "confidence": "low", "kind": "buys from",
                       "citation_count": 1}],
        })
        self.assertEqual(self.client.get(graph, {**selected, "confidence": "medium"}).status_code, 404)
        self.assertEqual(self.client.get(graph, {**selected, "confidence": "low"}).json()["page"], 1)
        detail = self.client.get(f"{self.url}/{second}").json()
        self.assertEqual(detail["citations"][0]["anchor_id"], self.target.anchor_id)
        matches = f"{self.base}/entities/{a}/matches"
        accepted = self.post(matches, {"other_id": b, "decision": "accept"}).json()
        folded = self.client.get(graph).json()
        self.assertEqual(folded["nodes"], [{"id": a, "label": self.source.label}])
        self.assertEqual([(e["id"], e["source"], e["target"]) for e in folded["edges"]],
                         [(first, a, a), (second, a, a)])
        self.post(f"{matches}/{accepted['id']}/undo", {})
        self.assertEqual(self.client.get(graph, selected).json(), page)

    def test_graph_omits_withdrawn_evidence_from_edges_nodes_counts_and_deep_links(self):
        extra = self.entity("Notice supporting the assertion")
        payload = {**self.fields, "anchor_ids": [self.source.anchor_id, extra.anchor_id]}
        edge = self.post(self.url, payload).json()["id"]
        graph = self.url + "/graph"
        self.assertEqual(self.client.get(graph).json()["edges"][0]["citation_count"], 2)
        for pk in (extra.anchor.acquisition_id, self.target.anchor.acquisition_id):
            grant = f"{self.base}/originals/{pk}"
            self.client.patch(grant, {"read_allowed": False}, content_type="application/json")
            self.assertEqual(self.client.get(graph).json(), {
                "nodes": [], "edges": [], "page": 1, "page_size": 20, "total": 0,
            })
            self.assertEqual(self.client.get(graph, {"edge_id": edge}).status_code, 404)
            self.client.patch(grant, {"read_allowed": True}, content_type="application/json")
        other = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Separate")
        other_graph = f"/api/investigations/{other.pk}/relationships/graph"
        self.assertEqual(self.client.get(other_graph, {"edge_id": edge}).status_code, 404)
        original_path(self.inv.matter_id, extra.anchor.acquisition.sha256).unlink()
        self.assertEqual(self.client.get(graph, {"edge_id": edge}).status_code, 409)
        self.client.delete(f"{self.url}/{edge}")
        self.assertEqual(self.client.get(graph).json()["total"], 0)
        self.assertEqual(self.client.get(graph, {"edge_id": edge}).status_code, 404)

    def test_pins_csv_cell_across_editions_and_keeps_original_after_retraction(self):
        content = b"Office,Supplier\nHarbour Works,Harbour Workshop\n"
        fields = {"edition": "January", "title": "Suppliers", "label_column": 0,
                  "preview_sha256": sha256(content).hexdigest()}

        def edition(**extra):
            return self.client.post(self.base + "/datasets", {
                **fields, **extra, "file": SimpleUploadedFile("suppliers.csv", content), "request_id": str(uuid4()),
            }).json()["id"]

        original = edition()
        anchor = self.post(f"{self.base}/datasets/{original}/rows/2/cite", {"column": 1}).json()
        self.assertEqual(self.post(self.url, {**self.fields, "anchor_ids": []}).status_code, 400)
        payload = {**self.fields, "anchor_ids": [anchor["id"]]}
        saved = self.post(self.url, payload)
        self.assertEqual(saved.status_code, 201, saved.content)
        record = saved.json()
        detail = f"{self.url}/{record['id']}"
        self.assertEqual(self.post(self.url, payload).json(), record)
        self.assertEqual(self.post(self.url, {**payload, "kind": "manages"}).status_code, 409)
        newer = edition(previous=original, edition="February")
        self.assertEqual(self.client.get(self.url, {"original_id": newer}).json()["total"], 0)
        found = self.client.get(self.url, {"anchor_id": anchor["id"]}).json()["relationships"]
        self.assertEqual(found, [record])
        self.assertEqual(record["citations"], [{
            "anchor_id": anchor["id"], "original_id": original, "version": 1,
            "filename": "suppliers.csv", "title": "Suppliers", "sha256": sha256(content).hexdigest(),
            "kind": "csv", "locator": "Edition January · CSV record 2 · column 2 (Supplier)", "quote": "Harbour Workshop",
        }])
        corrected = self.client.patch(detail, {
            "kind": "purchases from", "confidence": "high", "anchor_ids": [self.target.anchor_id],
        }, content_type="application/json").json()
        self.assertEqual((corrected["kind"], corrected["confidence"]), ("purchases from", "high"))
        self.assertEqual(self.client.get(self.url, {"anchor_id": anchor["id"]}).json()["total"], 0)
        self.assertEqual(self.client.get(self.url, {"anchor_id": self.target.anchor_id}).json()["total"], 1)
        self.assertEqual(self.client.delete(detail).status_code, 204)
        self.assertEqual(self.client.get(self.url).json()["total"], 0)
        self.assertEqual(self.post(self.url, payload).status_code, 404)
        self.assertTrue(SourceAnchor.objects.filter(pk=anchor["id"]).exists())

    def test_identity_review_and_undo_preserve_the_asserted_direction_and_citation(self):
        fields = {**self.fields, "anchor_ids": [self.target.anchor_id]}
        saved = self.post(self.url, fields).json()
        detail = f"{self.url}/{saved['id']}"
        matches = f"{self.base}/entities/{self.source.pk}/matches"
        match = self.post(matches, {"other_id": self.target.pk, "decision": "accept"}).json()
        merged = self.client.get(detail).json()
        self.assertEqual((merged["source"]["id"], merged["target"]["id"]), (self.source.pk, self.target.pk))
        self.assertEqual((merged["source"]["resolved_id"], merged["target"]["resolved_id"]),
                         (self.source.pk, self.source.pk))
        self.assertTrue(merged["within_same_entity"])
        self.assertEqual(merged["citations"], saved["citations"])
        self.assertEqual(self.post(self.url, {**fields, "request_id": str(uuid4())}).status_code, 400)
        self.assertEqual(self.post(f"{matches}/{match['id']}/undo", {}).status_code, 200)
        self.assertEqual(self.client.get(detail).json(), saved)

    def test_backlinks_and_counts_require_both_endpoints_and_every_original(self):
        extra = self.entity("Separate register")
        payload = {**self.fields, "anchor_ids": [self.source.anchor_id, extra.anchor_id]}
        saved = self.post(self.url, payload).json()
        detail = f"{self.url}/{saved['id']}"
        mismatched = {"anchor_id": self.source.anchor_id, "original_id": extra.anchor.acquisition_id}
        self.assertEqual(self.client.get(self.url, mismatched).json()["total"], 0)
        other = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Other")
        other_base = f"/api/investigations/{other.pk}/relationships"
        self.assertEqual(self.client.get(other_base, {"original_id": extra.anchor.acquisition_id}).status_code, 404)
        self.assertEqual(self.post(other_base, payload).status_code, 404)

        for original in [extra.anchor.acquisition_id, self.target.anchor.acquisition_id]:
            grant_url = f"{self.base}/originals/{original}"
            self.client.patch(grant_url, {"read_allowed": False}, content_type="application/json")
            listing = self.client.get(self.url, {"anchor_id": self.source.anchor_id}).json()
            self.assertEqual((listing["total"], listing["relationships"]), (0, []))
            self.assertEqual(self.client.get(detail).status_code, 404)
            self.assertEqual(self.post(self.url, {**payload, "request_id": str(uuid4())}).status_code, 404)
            self.client.patch(grant_url, {"read_allowed": True}, content_type="application/json")

        original_path(self.inv.matter_id, extra.anchor.acquisition.sha256).unlink()
        self.assertEqual(self.client.get(detail).status_code, 409)
        self.assertEqual(self.post(self.url, {**payload, "request_id": str(uuid4())}).status_code, 409)
        self.assertEqual(Relationship.objects.count(), 1)
