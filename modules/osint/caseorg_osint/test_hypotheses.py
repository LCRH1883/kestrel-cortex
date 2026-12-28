from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from caseorg_core.workspaces.models import Matter

from .acquisitions import capture
from .documents.scope import original_path
from .hypothesis_models import Hypothesis
from .hypothesis_service import readable_hypotheses
from .models import Investigation, SourceAnchor


class HypothesisTests(TestCase):
    def setUp(self):
        self.enterContext(self.settings(OSINT_VAULT_DIR=Path(self.enterContext(TemporaryDirectory()))))
        self.owner = get_user_model().objects.create_user(username="synthetic-analyst")
        self.client.force_login(self.owner)
        self.inv = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Notice review")
        self.base = f"/api/investigations/{self.inv.pk}"
        self.url = self.base + "/hypotheses"
        self.anchor = self.source(b"Deadline extended for all applicants.")
        finding = self.post(self.base + "/findings", {
            "title": "Extended deadline", "body": "The change applied to all applicants.",
            "citations": [{"anchor_id": self.anchor.pk, "role": "supports"}],
        }).json()
        self.finding_url = f"{self.base}/findings/{finding['id']}"
        option, = self.client.get(self.url + "/choices").json()["findings"]
        self.link = {"finding_id": finding["id"], "role": "supports", "token": option["token"]}
        self.fields = {"request_id": str(uuid4()), "title": "General extension", "links": [self.link]}

    def source(self, data):
        original, _ = capture(self.inv, self.owner, SimpleUploadedFile("notice.txt", data), {"request_id": uuid4()})
        return SourceAnchor.objects.create(acquisition=original, kind="file")

    def post(self, path, fields):
        return self.client.post(path, fields, content_type="application/json")

    def patch(self, path, **fields):
        return self.client.patch(path, fields, content_type="application/json")

    def test_two_explanations_assess_one_finding_independently(self):
        result = self.post(self.url, self.fields)
        self.assertEqual(result.status_code, 201, result.content)
        first = result.json()
        self.assertEqual(self.post(self.url, self.fields).json(), first)
        self.assertEqual(self.post(self.url, {**self.fields, "title": "Another"}).status_code, 409)
        second = self.post(self.url, {
            "request_id": str(uuid4()), "title": "Individual exception", "confidence": "low",
            "gaps": "Check earlier notices.", "links": [{**self.link, "role": "contradicts", "note": "All applicants."}],
        }).json()
        self.assertEqual(second["counts"], {"supports": 0, "contradicts": 1, "qualifies": 0})
        self.assertEqual(first["counts"]["supports"], 1)
        self.assertEqual(second["links"][0]["finding"]["citations"][0]["anchor_id"], self.anchor.pk)
        detail = f"{self.url}/{first['id']}"
        changed = self.patch(detail, revision=1, status="favoured", confidence="medium").json()
        self.assertEqual((changed["revision"], changed["status"], changed["links"]), (2, "favoured", first["links"]))
        self.assertEqual(self.patch(detail, revision=1, title="Stale").status_code, 409)
        self.assertEqual(self.client.delete(detail + "?revision=1").status_code, 409)
        self.assertEqual(self.client.delete(detail + "?revision=2").status_code, 204)
        self.assertEqual(self.post(self.url, self.fields).status_code, 404)
        self.assertEqual(self.client.get(self.url).json()["hypotheses"][0]["id"], second["id"])

    def test_changed_finding_needs_reassessment_and_old_sources_still_control_visibility(self):
        row = self.post(self.url, self.fields).json()
        detail = f"{self.url}/{row['id']}"
        other = self.source(b"Clarification on the extension.")
        self.patch(self.finding_url, citations=[{"anchor_id": other.pk, "role": "supports"}])
        self.assertTrue(self.client.get(self.url).json()["hypotheses"][0]["changed"])
        link = self.client.get(detail).json()["links"][0]
        self.assertTrue(link["changed"])
        self.assertEqual(link["previous_sources"][0]["anchor_id"], self.anchor.pk)
        self.assertEqual(self.patch(detail, revision=1, links=[self.link]).status_code, 409)
        self.assertEqual(self.client.get(detail).json()["revision"], 1)
        self.anchor.acquisition.read_allowed = False
        self.anchor.acquisition.save(update_fields=["read_allowed"])
        self.assertEqual(self.client.get(self.url).json()["hypotheses"], [])
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.assertEqual(self.patch(detail, revision=1, links=[]).status_code, 404)

    def test_scope_withdrawal_and_validation(self):
        self.assertEqual(self.post(self.url, {**self.fields, "links": [self.link, self.link]}).status_code, 400)
        other = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Different inquiry")
        self.assertEqual(self.post(f"/api/investigations/{other.pk}/hypotheses", self.fields).status_code, 404)
        row = self.post(self.url, self.fields).json()
        detail = f"{self.url}/{row['id']}"
        stranger = get_user_model().objects.create_user(username="synthetic-outsider")
        self.assertFalse(readable_hypotheses(self.inv, stranger).exists())
        self.anchor.acquisition.read_allowed = False
        self.anchor.acquisition.save(update_fields=["read_allowed"])
        self.assertEqual(self.client.get(self.url + "/choices").json()["findings"], [])
        self.assertEqual(self.client.get(self.url).json()["hypotheses"], [])
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.assertEqual(self.post(self.url, self.fields).status_code, 404)

    def test_missing_bytes_block_detail_and_rollback_new_assessments(self):
        row = self.post(self.url, self.fields).json()
        original_path(self.inv.matter_id, self.anchor.acquisition.sha256).unlink()
        detail = f"{self.url}/{row['id']}"
        self.assertEqual(self.client.get(detail).status_code, 409)
        self.assertEqual(self.patch(detail, revision=1, links=[]).status_code, 409)
        self.assertEqual(self.client.delete(detail + "?revision=1").status_code, 409)
        saved = Hypothesis.objects.get(pk=row["id"])
        self.assertEqual((saved.revision, saved.links.get().sources.get().anchor_id), (1, self.anchor.pk))
        self.assertEqual(self.post(self.url, {**self.fields, "request_id": str(uuid4())}).status_code, 409)
        self.assertEqual(Hypothesis.objects.count(), 1)
