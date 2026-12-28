from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from caseorg_core.workspaces.models import Matter

from .models import Acquisition, Investigation, SourceAssessment


class SourceAssessmentTests(TestCase):
    def setUp(self):
        vault = self.enterContext(TemporaryDirectory())
        self.enterContext(self.settings(OSINT_VAULT_DIR=Path(vault)))
        self.owner = get_user_model().objects.create_user(username="synthetic-reviewer")
        inv = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Harbour notice")
        self.client.force_login(self.owner)
        self.base = f"/api/investigations/{inv.pk}/originals"

    def capture(self, base):
        response = self.client.post(base, {
            "request_id": str(uuid4()), "file": SimpleUploadedFile("notice.txt", b"Notice of corrected date"),
        })
        self.assertEqual(response.status_code, 201)
        return response.json()["id"]

    def test_review_of_preserved_original_respects_source_access(self):
        source_id = self.capture(self.base)
        item = f"{self.base}/{source_id}"
        url = item + "/assessment"
        self.assertEqual(self.client.get(url).json()["rating"], "unassessed")
        self.assertFalse(SourceAssessment.objects.exists())
        before = Acquisition.objects.values().get(pk=source_id)

        def patch(fields):
            return self.client.patch(url, fields, content_type="application/json")

        self.assertEqual(patch({"rating": "invented"}).status_code, 400)
        self.assertEqual(patch({"rating": "high", "rationale": "Issued by the harbour office."}).status_code, 200)
        revised = patch({"origin": "Harbour office circular 16"}).json()
        self.assertEqual(revised, self.client.get(url).json())
        self.assertEqual((revised["rating"], revised["rationale"], revised["assessed_by"]),
                         ("high", "Issued by the harbour office.", self.owner.username))
        self.assertEqual(revised["origin"], "Harbour office circular 16")
        self.assertTrue(revised["updated_at"])
        self.assertEqual(before, Acquisition.objects.values().get(pk=source_id))

        self.client.force_login(get_user_model().objects.create_user(username="synthetic-other-owner"))
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(patch({"rating": "low"}).status_code, 404)
        self.client.force_login(self.owner)
        self.client.patch(item, {"read_allowed": False}, content_type="application/json")
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(patch({"origin": ""}).status_code, 404)

    def test_search_hits_are_scoped_to_readable_originals(self):
        source_id = self.capture(self.base)
        other = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Other notice")
        self.capture(f"/api/investigations/{other.pk}/originals")
        query = {"q": "CORRECTED date"}
        hits = self.client.get(self.base, query).json()["originals"]
        self.assertEqual([(hit["id"], hit["match_page"]) for hit in hits], [(source_id, 1)])
        self.assertEqual(self.client.get(self.base, {"q": "notice.txt"}).json()["originals"][0]["id"], source_id)
        self.client.patch(f"{self.base}/{source_id}", {"read_allowed": False}, content_type="application/json")
        self.assertEqual(self.client.get(self.base, query).json()["originals"], [])
        self.assertEqual(self.client.get(self.base, {"q": "x" * 161}).status_code, 400)
