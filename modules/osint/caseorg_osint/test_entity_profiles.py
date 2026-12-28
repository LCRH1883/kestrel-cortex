from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from caseorg_core.workspaces.models import Matter

from .documents.scope import original_path
from .models import Investigation, SourceAnchor
from .profile_models import EntityAttribute
from .profile_service import readable_attributes


class EntityProfileTests(TestCase):
    def setUp(self):
        self.enterContext(self.settings(OSINT_VAULT_DIR=Path(self.enterContext(TemporaryDirectory()))))
        self.owner = get_user_model().objects.create_user(username="synthetic-profiler")
        self.client.force_login(self.owner)
        self.inv = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Registry")
        self.base = f"/api/investigations/{self.inv.pk}"
        self.name = self.anchor("Paper Works")
        self.entity = self.observation(self.name)
        self.url = f"{self.base}/entities/{self.entity}/attributes"
        self.address = self.anchor("Office 12")
        self.fields = {"name": "Office", "value": "12", "confidence": "medium",
                       "anchor_ids": [self.address.pk], "request_id": str(uuid4())}

    def post(self, url, fields):
        return self.client.post(url, fields, content_type="application/json")

    def patch(self, url, **fields):
        return self.client.patch(url, fields, content_type="application/json")

    def anchor(self, text, *, base=None):
        base = base or self.base
        record = self.client.post(base + "/originals", {
            "request_id": str(uuid4()), "file": SimpleUploadedFile("source.txt", text.encode()),
        }).json()
        anchor = self.post(f"{base}/originals/{record['id']}/anchors", {
            "kind": "text", "page": 1, "start": 0, "end": len(text),
        }).json()
        return SourceAnchor.objects.get(pk=anchor["id"])

    def observation(self, anchor):
        return self.post(self.base + "/entities", {
            "kind": "organization", "label": anchor.quote, "anchor_id": anchor.pk, "request_id": str(uuid4()),
        }).json()["id"]

    def test_cited_attribute_retries_revision_guard_and_retraction_preserve_originals(self):
        self.assertEqual(self.post(self.url, {**self.fields, "anchor_ids": []}).status_code, 400)
        saved = self.post(self.url, self.fields)
        self.assertEqual(saved.status_code, 201, saved.content)
        row = saved.json()
        self.assertEqual(self.post(self.url, self.fields).json(), row)
        self.assertEqual(self.post(self.url, {**self.fields, "value": "13"}).status_code, 409)
        citation, = row["citations"]
        self.assertEqual((citation["anchor_id"], citation["quote"], citation["sha256"]),
                         (self.address.pk, "Office 12", self.address.acquisition.sha256))
        detail = f"{self.url}/{row['id']}"
        second = self.anchor("Confirmed as 12")
        edited = self.patch(detail, revision=1, confidence="high", anchor_ids=[second.pk], note="Reviewed").json()
        self.assertEqual((edited["revision"], edited["confidence"], edited["value"]), (2, "high", "12"))
        self.assertEqual([c["anchor_id"] for c in edited["citations"]], [second.pk])
        self.assertEqual(self.patch(detail, revision=1, value="stale").status_code, 409)
        self.assertEqual(self.client.delete(detail + "?revision=1").status_code, 409)
        self.assertEqual(self.client.delete(detail + "?revision=2").status_code, 204)
        self.assertEqual(self.client.get(self.url).json()["total"], 0)
        self.assertEqual(self.post(self.url, self.fields).status_code, 404)
        self.assertEqual(SourceAnchor.objects.filter(pk__in=[self.address.pk, second.pk]).count(), 2)

    def test_different_values_across_matched_records_remain_with_their_origins_after_undo(self):
        other = self.observation(self.anchor("Paper Works Ltd"))
        other_url = f"{self.base}/entities/{other}/attributes"
        first = self.post(self.url, self.fields).json()
        second = self.post(other_url, {"name": "office", "value": "21", "anchor_ids": [self.anchor("Office 21").pk],
                                       "request_id": str(uuid4())}).json()
        matches = f"{self.base}/entities/{self.entity}/matches"
        match = self.post(matches, {"decision": "accept", "other_id": other}).json()
        selection = {"attribute_id": second["id"], "page_size": 1}
        page = self.client.get(self.url, selection).json()
        self.assertEqual((page["total"], page["page"], page["attributes"]), (2, 2, [{**second, "multiple_values": True}]))
        self.assertEqual(self.patch(f"{self.url}/{second['id']}", revision=1, note="Wrong origin").status_code, 404)
        self.post(f"{matches}/{match['id']}/undo", {})
        self.assertEqual(self.client.get(self.url, selection).status_code, 404)
        self.assertEqual(self.client.get(self.url).json()["attributes"], [first])
        self.assertEqual(self.client.get(other_url).json()["attributes"], [second])

    def test_scope_hides_disagreements_and_rejects_foreign_or_unverifiable_sources(self):
        first = self.post(self.url, self.fields).json()
        extra = self.anchor("Office 21")
        payload = {**self.fields, "request_id": str(uuid4()), "anchor_ids": [self.address.pk, extra.pk], "value": "21"}
        second = self.post(self.url, payload).json()
        detail = f"{self.url}/{second['id']}"
        grant = f"{self.base}/originals/{extra.acquisition_id}"
        self.patch(grant, read_allowed=False)
        self.assertEqual(self.client.get(self.url).json()["attributes"], [first])
        self.assertEqual(self.patch(detail, revision=1, anchor_ids=[self.address.pk]).status_code, 404)
        self.assertEqual(self.client.get(self.url, {"attribute_id": second["id"]}).status_code, 404)
        self.patch(grant, read_allowed=True)
        other = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Separate")
        foreign = self.anchor("Other office", base=f"/api/investigations/{other.pk}")
        self.assertEqual(self.patch(detail, revision=1, anchor_ids=[foreign.pk]).status_code, 404)
        self.assertEqual(self.client.get(detail).json(), second)
        original_path(self.inv.matter_id, extra.acquisition.sha256).unlink()
        self.assertEqual(self.client.get(detail).status_code, 409)
        self.assertEqual(self.post(self.url, {**payload, "request_id": str(uuid4())}).status_code, 409)
        self.assertEqual(EntityAttribute.objects.count(), 2)
        self.patch(f"{self.base}/originals/{self.name.acquisition_id}", read_allowed=False)
        self.assertFalse(readable_attributes(self.inv, self.owner).exists())
        self.assertEqual(self.client.get(self.url).status_code, 404)
