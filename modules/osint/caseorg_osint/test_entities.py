from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, transaction
from django.test import TestCase

from caseorg_core.workspaces.models import Matter

from .entity_scope import resolved_ids
from .models import Entity, Investigation, SourceAnchor


class EntityTests(TestCase):
    def setUp(self):
        self.enterContext(self.settings(OSINT_VAULT_DIR=Path(self.enterContext(TemporaryDirectory()))))
        self.user = get_user_model().objects.create_user(username="synthetic-registrar")
        self.inv = Investigation.objects.create(owner=self.user, matter=Matter.objects.create(), title="Synthetic register")
        self.client.force_login(self.user)
        self.base = f"/api/investigations/{self.inv.pk}"
        self.entities = self.base + "/entities"

    def post(self, path, data):
        return self.client.post(path, data, content_type="application/json")

    def citation(self, text):
        source = self.client.post(self.base + "/originals", {
            "request_id": str(uuid4()), "file": SimpleUploadedFile("observation.txt", text.encode()),
        }).json()["id"]
        citation = self.post(f"{self.base}/originals/{source}/anchors", {"kind": "file"}).json()["id"]
        return source, citation

    def entity(self, anchor, label, **fields):
        response = self.post(self.entities, dict(request_id=str(uuid4()), kind="organization", anchor_id=anchor,
                                                  label=label, **fields))
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["id"]

    def test_review_queue_respects_decisions_aliases_and_current_access(self):
        queue = self.base + "/review/queues?queue=entities"
        _, a = self.citation("Harbour Trading")
        source, b = self.citation("Harbour Works")
        first = self.entity(a, "Harbour Trading", aliases=["Harbour Works"])
        second = self.entity(b, "HARBOUR WORKS")
        third = self.entity(b, "Harbour Works")
        self.assertEqual(self.client.get(queue).json()["counts"]["entities"], 2)
        root = f"{self.entities}/{first}/matches"
        decision = self.post(root, {"other_id": second, "decision": "accept"}).json()
        item, = self.client.get(queue).json()["items"]
        self.assertEqual((item["id"], item["other_id"]), (first, third))
        self.post(root, {"other_id": third, "decision": "reject"})
        self.assertEqual(self.client.get(queue).json()["items"], [])
        self.post(f"{root}/{decision['id']}/undo", {})
        self.assertEqual(self.client.get(queue).json()["counts"]["entities"], 2)
        self.client.patch(f"{self.base}/originals/{source}", {"read_allowed": False}, content_type="application/json")
        self.assertEqual(self.client.get(queue).json()["counts"]["entities"], 0)

    def test_csv_identity_cites_cells_and_preserves_leading_zeroes_and_review_history(self):
        data = b"Name,ID,Other\nPaper Works,0007,unselected cell\nPaper Works,7,unrelated\n"
        source = self.client.post(self.base + "/datasets", {
            "file": SimpleUploadedFile("sample.csv", data), "title": "Roll", "edition": "July", "publisher": "Register",
            "request_id": str(uuid4()), "preview_sha256": sha256(data).hexdigest(), "label_column": 0, "identifier_column": 1,
        }).json()["id"]
        fields = {"dataset_id": source, "record": 2, "kind": "organization"}
        url = self.entities + "/from-record"
        added = self.post(url, fields)
        self.assertEqual(added.status_code, 201, added.content)
        first = added.json()
        self.assertEqual([c["quote"] for c in first["citations"]], ["Paper Works", "0007"])
        self.assertEqual(first["namespace"], "Register / ID")
        self.assertNotContains(added, "unselected", status_code=201)
        self.assertEqual(self.post(url, fields).status_code, 200)
        self.assertEqual(self.post(url, {**fields, "kind": "person"}).status_code, 409)
        self.assertEqual(SourceAnchor.objects.count(), 2)
        second = self.post(url, {**fields, "record": 3}).json()
        detail = f"{self.entities}/{first['id']}"
        candidate, = self.client.get(detail).json()["candidates"]
        self.assertTrue(candidate["identifier_conflict"])
        self.assertEqual(candidate["entity"]["identifier"], "7")
        self.assertEqual(candidate["entity"]["resolved_id"], second["id"])
        review = self.post(detail + "/matches", {"other_id": second["id"], "decision": "accept", "reason": "Reviewed scans"})
        self.assertEqual(review.status_code, 201, review.content)
        filtered = self.client.get(self.entities, {"anchor_id": first["citations"][1]["id"]}).json()
        self.assertEqual([e["id"] for e in filtered["entities"]], [first["id"]])
        self.assertEqual(self.client.get(f"{self.entities}/{second['id']}").json()["entity"]["resolved_id"], first["id"])
        self.post(f"{detail}/matches/{review.json()['id']}/undo", {})
        self.assertIsNotNone(self.client.get(detail).json()["decisions"][0]["undone_at"])
        self.assertEqual(self.client.get(f"{self.entities}/{second['id']}").json()["entity"], second)

    def test_hidden_bridge_and_keep_separate_survive_source_reinstatement(self):
        _, a = self.citation("Alias recorded")
        bridge_source, b = self.citation("Bridge identifier")
        _, c = self.citation("Third observation")
        first = self.entity(a, "Eastern Bindery", aliases=["Paper-works"])
        bridge = self.entity(a, "Paper works", identifier="0007", namespace="Registry", identifier_anchor_id=b)
        third = self.entity(c, "AB 1921", identifier="0007", namespace="registry")
        self.assertEqual(self.client.get(self.entities, {"original_id": bridge_source, "anchor_id": a}).status_code, 404)
        detail = f"{self.entities}/{bridge}"
        matches = self.client.get(detail).json()["candidates"]
        self.assertEqual([m["entity"]["id"] for m in matches], [third, first])
        self.assertIn("alias", matches[1]["reasons"][0])
        for other in [first, third]:
            self.assertEqual(self.post(detail + "/matches", {"other_id": other, "decision": "accept",
                                                              "reason": "Checked bridge evidence"}).status_code, 201)
        review = f"{self.entities}/{first}/matches"
        self.assertEqual(self.post(review, {"other_id": third, "decision": "reject"}).status_code, 409)
        url = f"{self.base}/originals/{bridge_source}"
        self.client.patch(url, {"read_allowed": False}, content_type="application/json")
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.assertEqual(self.client.get(self.entities).json()["total"], 2)
        self.assertNotContains(self.client.get(f"{self.entities}/{first}"), "Checked bridge evidence")
        self.assertEqual(resolved_ids(self.inv, self.user), {first: first, third: third})
        rejected = self.post(review, {"other_id": third, "decision": "reject"})
        self.assertEqual(rejected.status_code, 201)
        self.client.patch(url, {"read_allowed": True}, content_type="application/json")
        self.assertEqual(resolved_ids(self.inv, self.user), {first: first, bridge: first, third: third})
        self.assertFalse(self.client.get(detail).json()["decisions"][0]["effective"])
        self.assertEqual(self.post(f"{review}/{rejected.json()['id']}/undo", {}).status_code, 200)
        self.assertEqual(resolved_ids(self.inv, self.user)[third], first)

    def test_creation_retries_and_source_scope(self):
        _, anchor = self.citation("Reference")
        fields = dict(request_id=str(uuid4()), kind="person", label="A. Rowan", anchor_id=anchor)
        first = self.post(self.entities, fields)
        self.assertEqual(first.status_code, 201, first.content)
        self.assertEqual(self.post(self.entities, fields).json(), first.json())
        self.assertEqual(self.post(self.entities, {**fields, "label": "Changed label"}).status_code, 409)
        with self.assertRaises(DatabaseError), transaction.atomic():
            Entity.objects.filter(pk=first.json()["id"]).update(label="Changed label")
        other = Investigation.objects.create(owner=self.user, matter=Matter.objects.create(), title="Other workspace")
        other_url = f"/api/investigations/{other.pk}/entities"
        self.assertEqual(self.post(other_url, fields).status_code, 404)
        self.assertEqual(self.client.get(f"{other_url}/{first.json()['id']}").status_code, 404)
