from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from caseorg_core.workspaces.models import Matter

from .documents import scope
from .local_search import check_imports, check_pending
from .models import Investigation, SavedSearch, SearchHit, SourceAnchor


class LocalSearchTests(TestCase):
    def setUp(self):
        self.enterContext(self.settings(OSINT_VAULT_DIR=Path(self.enterContext(TemporaryDirectory()))))
        self.owner = get_user_model().objects.create_user(username="synthetic-review")
        self.inv = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Inventory")
        self.client.force_login(self.owner)
        self.base = f"/api/investigations/{self.inv.pk}"
        self.url = self.base + "/review"

    def post(self, path, **fields):
        return self.client.post(self.url + path, fields, content_type="application/json")

    def change(self, pk, **fields):
        return self.client.patch(f"{self.url}/searches/{pk}", fields, content_type="application/json")

    def upload(self, text="The pier was closed.", **fields):
        response = self.client.post(self.base + "/originals", {
            "file": SimpleUploadedFile("inventory.txt", text.encode()), "request_id": str(uuid4()), **fields,
        })
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def dataset(self, text, **fields):
        raw = text.encode()
        response = self.client.post(self.base + "/datasets", {
            "file": SimpleUploadedFile("index.csv", raw), "title": "Inventory", "edition": "First",
            "preview_sha256": sha256(raw).hexdigest(), "request_id": str(uuid4()),
            "label_column": 0, "identifier_column": 1, **fields,
        })
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def save(self, **fields):
        response = self.post("/searches", **{"target": "originals", "query": "pier", "name": "Pier", **fields})
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["id"]

    def matches(self, **params):
        return self.client.get(self.url + "/matches", params).json()["matches"]

    def test_baseline_worker_retry_verified_excerpt_and_citation(self):
        original = self.upload()
        self.save()
        self.assertEqual(self.matches(), [])
        self.assertEqual(self.matches(state="existing")[0]["original_id"], original["id"])
        with patch("caseorg_osint.local_search._enqueue") as enqueue:
            with self.captureOnCommitCallbacks(execute=True):
                receipt = self.upload("🌊 A PIER reopened.", previous=original["id"])
            enqueue.assert_called_once_with(self.inv.pk, self.owner.pk)
        for _ in range(2):
            check_imports(self.inv.pk, self.owner.pk)
        self.assertEqual(self.client.get(self.url).json()["counts"]["new"], 1)
        hit, = self.matches()
        self.assertEqual((hit["version"], hit["page"]), (2, 1))
        detail = f"/matches/{hit['id']}"
        self.assertEqual(self.client.get(self.url + detail).json()["context"]["match"], "PIER")
        anchor = self.post(detail + "/cite").json()
        self.assertEqual(anchor["quote"], "🌊 A PIER reopened.")
        self.assertEqual(self.post(detail + "/cite").json()["id"], anchor["id"])
        blob = scope.original_path(self.inv.matter_id, receipt["sha256"])
        blob.chmod(0o600)
        blob.write_bytes(b"changed")
        self.assertEqual(self.client.get(self.url + detail).status_code, 409)
        self.assertEqual(self.post(detail + "/cite").status_code, 409)
        self.assertEqual(SourceAnchor.objects.count(), 1)

    def test_csv_series_follows_remapped_editions_and_cites_matching_cell(self):
        original = self.dataset("Title,Code,Other\nNorth,0011,0007\nSouth,0007,unknown")
        search = self.save(target="records", query="0007", dataset_id=original["id"])
        existing, = self.matches(state="existing")
        self.assertEqual(existing["record"], 3)
        self.dataset("Title,Code\nUnrelated,0007")
        edition = self.dataset("Code,Title\n0007,North\n9000,South", previous=original["id"],
                               edition="Revised", label_column=1, identifier_column=0)
        self.post("/check")
        hit, = self.matches(search=search)
        self.assertEqual((hit["record"], hit["edition"], hit["original_id"]), (2, "Revised", edition["id"]))
        self.assertEqual(hit["record_label"], "North · 0007")
        path = f"/matches/{hit['id']}"
        self.assertEqual(self.client.get(self.url + path).json()["context"]["match"], "0007")
        anchor = self.post(path + "/cite").json()
        self.assertEqual((anchor["csv_column"], anchor["csv_record"], anchor["quote"]), (0, 2, "0007"))
        scope.original_path(self.inv.matter_id, edition["sha256"]).unlink()
        self.assertIsNone(self.matches(search=search)[0]["record_label"])
        self.assertEqual(self.client.get(self.url + path).status_code, 409)

    def test_pause_resume_checkpoint_and_duplicate_protection(self):
        pk = self.save()
        self.assertEqual(self.change(pk, active=False).status_code, 200)
        self.upload()
        self.upload()
        self.assertFalse(check_pending(self.inv.pk, self.owner.pk))
        self.assertEqual(self.matches(), [])
        with patch("caseorg_osint.local_search.FILE_BATCH", 1):
            self.assertEqual(self.change(pk, name="Follow pier", active=True).status_code, 200)
            self.assertTrue(self.client.get(self.url).json()["pending"])
            self.assertFalse(self.post("/check").json()["pending"])
        self.assertEqual(len(self.matches()), 2)
        self.assertEqual(self.change(pk, query="different").status_code, 400)
        self.assertEqual(self.post("/searches", target="originals", query="PIER", name="Again").status_code, 400)
        self.assertEqual(self.client.delete(f"{self.url}/searches/{pk}").status_code, 204)
        self.assertFalse(SavedSearch.objects.exists())
        self.assertFalse(SearchHit.objects.exists())
        self.assertEqual(scope.originals(self.inv, self.owner).count(), 2)

    def test_scoped_decisions_bulk_staleness_and_withdrawal(self):
        original = self.upload()
        self.upload()
        self.save(alert_existing=True)
        first, second = self.matches()
        batch = [{"id": hit["id"], "revision": hit["revision"]} for hit in (first, second)]
        response = self.post("/decisions", hits=batch[:1], state="following", note="Recheck archive",
                             follow_up_on="2027-01-03")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.post("/decisions", hits=batch, state="dismissed").status_code, 409)
        actions = self.client.get(self.base + "/audit").json()["items"]
        self.assertEqual(actions[0]["action"], "Review · following")
        self.assertEqual(actions[0]["references"]["hit_id"], first["id"])
        self.assertEqual(len(self.matches()), 1)
        pending, = self.matches(state="following")
        self.assertEqual((pending["follow_up_on"], pending["note"]), ("2027-01-03", "Recheck archive"))
        batch[0]["revision"] = pending["revision"]
        grant = f"{self.base}/originals/{original['id']}"
        self.client.patch(grant, {"read_allowed": False}, content_type="application/json")
        self.assertEqual(self.client.get(self.url).json()["counts"]["new"], 0)
        self.assertEqual(self.matches(), [])
        path = f"/matches/{second['id']}"
        self.assertEqual(self.client.get(self.url + path).status_code, 404)
        self.assertEqual(self.post(path + "/cite").status_code, 404)
        self.assertEqual(self.post("/decisions", hits=batch, state="reviewed").status_code, 404)
        self.client.patch(grant, {"read_allowed": True}, content_type="application/json")
        self.post("/check")
        self.assertEqual(self.post("/decisions", hits=batch, state="reviewed").json(), {"updated": 2})
        reviewed = self.matches(state="reviewed")
        self.assertEqual((reviewed[0]["note"], reviewed[0]["follow_up_on"]), ("Recheck archive", None))

    def test_wrong_investigation_and_queued_actor_are_denied(self):
        search = self.save()
        self.upload()
        other = get_user_model().objects.create_user(username="synthetic-other")
        check_imports(self.inv.pk, other.pk)
        self.assertEqual(self.matches(), [])
        self.post("/check")
        hit, = self.matches()
        second = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Other")
        url = f"/api/investigations/{second.pk}/review"
        self.assertEqual(self.client.get(url + "/matches", {"search": search}).status_code, 404)
        self.assertEqual(self.client.get(f"{url}/matches/{hit['id']}").status_code, 404)
        self.client.force_login(other)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.get(self.url + "/matches").status_code, 404)
        self.assertEqual(self.post("/check").status_code, 404)
        self.assertEqual(self.change(search, active=False).status_code, 404)
        self.assertEqual(self.client.delete(f"{self.url}/searches/{search}").status_code, 404)
