from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from caseorg_core.workspaces.models import Matter

from .models import EvidenceReference, Investigation


class SourceDirectoryTests(TestCase):
    def setUp(self):
        self.enterContext(self.settings(OSINT_VAULT_DIR=Path(self.enterContext(TemporaryDirectory()))))
        self.owner = get_user_model().objects.create_user(username="synthetic-directory")
        self.client.force_login(self.owner)
        self.inv = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Harbour")
        self.base = f"/api/investigations/{self.inv.pk}"
        self.bookmark = EvidenceReference.objects.create(
            investigation=self.inv, title="Notices", url="https://Harbour.example.test/notices",
        )

    def capture(self, title, **fields):
        response = self.client.post(self.base + "/originals", {
            "file": SimpleUploadedFile("notice.txt", title.encode()), "request_id": str(uuid4()), "title": title,
            "source_reference": self.bookmark.pk, **fields,
        })
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["id"]

    def directory(self, **params):
        response = self.client.get(self.base + "/sources", params)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn("no-store", response["Cache-Control"])
        return response.json()

    def test_grouping_versions_and_per_capture_reliability(self):
        first = self.capture("Initial notice", publisher="Harbour board")
        second = self.capture("Correction", publisher="HARBOUR  BOARD", previous=first)
        self.client.patch(f"{self.base}/originals/{first}/assessment", {"rating": "high", "rationale": "Reviewed"},
                          content_type="application/json")
        group, = self.directory()["groups"]
        self.assertEqual(group["basis"], "publisher")
        self.assertEqual(group["counts"], {"captures": 2, "bookmarks": 1, "unassessed": 1, "uncaptured": 0})
        website, = self.directory(by="website")["groups"]
        self.assertEqual(website["label"], "harbour.example.test")
        match, = self.directory(q="CORRECTION", filter="unassessed")["groups"][0]["items"]
        self.assertEqual((match["id"], match["version_count"]), (second, 2))
        newest, oldest = self.directory(series=match["series"])["groups"][0]["items"]
        self.assertEqual((newest["version"], newest["rating"]), (2, "unassessed"))
        self.assertEqual((oldest["id"], oldest["assessment"]["rationale"]), (first, "Reviewed"))

    def test_access_withdrawal_and_investigation_isolation(self):
        hidden = self.capture("Private record", publisher="Hidden source")
        self.client.patch(f"{self.base}/originals/{hidden}", {"read_allowed": False}, content_type="application/json")
        other = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Separate")
        EvidenceReference.objects.create(investigation=other, title="Private bookmark")
        directory = self.directory(filter="uncaptured")
        self.assertEqual(directory["counts"], {"captures": 0, "bookmarks": 1, "unassessed": 0, "uncaptured": 1})
        self.assertEqual(directory["groups"][0]["basis"], "website")
        self.assertEqual(self.directory(q="private")["total"], 0)
        self.assertEqual(self.directory(bookmark=self.bookmark.pk, filter="captures")["total"], 0)
        self.client.force_login(get_user_model().objects.create_user(username="synthetic-outsider"))
        self.assertEqual(self.client.get(self.base + "/sources").status_code, 404)

    def test_same_address_does_not_establish_a_bookmark_link(self):
        other = EvidenceReference.objects.create(investigation=self.inv, title="Second pointer", url=self.bookmark.url)
        for title in ("Alpha", "Bravo", "Charlie"):
            self.capture(title)
        group, = self.directory()["groups"]
        self.assertEqual(len(group["items"]), 3)
        self.assertEqual(self.directory(group=group["key"])["total"], 5)
        self.assertEqual(self.directory(bookmark=self.bookmark.pk, filter="captures")["total"], 3)
        pending, = self.directory(filter="uncaptured")["groups"][0]["items"]
        self.assertEqual(pending["id"], other.pk)
        self.assertEqual(self.client.get(self.base + "/sources", {"filter": "unknown"}).status_code, 400)
