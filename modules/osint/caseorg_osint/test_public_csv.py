from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, transaction
from django.test import TestCase

from caseorg_core.workspaces.models import Matter

from .documents.scope import original_path
from .models import Acquisition, Investigation, PublicDataset, PublicRecordRow, SourceAnchor


class PublicCsvTests(TestCase):
    content = ('\ufeffRegistry ID,Entity,Issued,Notes\r\n'
               '0007,"Northern, Workshop",2024-01-02,"private\r\ncorrespondence"\r\n'
               '0011,South Works,2024-01-03,Working note\r\n').encode()

    def setUp(self):
        vault = self.enterContext(TemporaryDirectory())
        self.enterContext(self.settings(OSINT_VAULT_DIR=Path(vault)))
        self.owner = get_user_model().objects.create_user(username="registry-analyst")
        self.inv = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Registry review")
        self.client.force_login(self.owner)
        self.base = f"/api/investigations/{self.inv.pk}"
        self.url = self.base + "/datasets"
        self.request_id = str(uuid4())

    def send(self, url=None, data=None, **fields):
        content = self.content if data is None else data
        return self.client.post(url or self.url, {
            "file": SimpleUploadedFile("registry.csv", content), "title": "Producer register", "edition": "January",
            "preview_sha256": sha256(content).hexdigest(), "request_id": self.request_id,
            "label_column": 1, "identifier_column": 0, "date_column": 2, **fields,
        })

    def test_preview_import_versions_and_traceable_records(self):
        preview = self.send(self.url + "/preview").json()
        self.assertEqual(preview["columns"], ["Registry ID", "Entity", "Issued", "Notes"])
        self.assertEqual(preview["rows"][0], {"number": 2, "values": [
            "0007", "Northern, Workshop", "2024-01-02", "private\r\ncorrespondence",
        ]})
        self.assertEqual(preview["row_count"], 2)
        self.assertFalse(Acquisition.objects.exists())

        saved = self.send()
        self.assertEqual(saved.status_code, 201, saved.content)
        source_id = saved.json()["id"]
        detail = f"{self.url}/{source_id}"
        self.assertEqual(self.client.get(f"{self.base}/originals/{source_id}").json()["kind"], "dataset")
        self.assertEqual(self.send().status_code, 200)
        self.assertEqual(self.send(identifier_column=1).status_code, 409)
        self.assertEqual(Acquisition.objects.count(), 1)
        rows = self.client.get(detail, {"q": "0007", "page_size": 1}).json()
        self.assertEqual((rows["total"], rows["rows"][0]["label"]), (1, "Northern, Workshop"))
        self.assertEqual(self.client.get(detail, {"page": 2, "page_size": 1}).json()["rows"][0]["number"], 3)
        self.assertEqual(self.client.get(detail, {"row": 3}).json()["rows"][0]["identifier"], "0011")
        raw = self.client.get(f"{self.base}/originals/{source_id}/file")
        self.assertEqual(b"".join(raw.streaming_content), self.content)
        update = self.send(previous=source_id, edition="February", request_id=str(uuid4()))
        self.assertEqual((update.status_code, update.json()["version"], update.json()["previous"]), (201, 2, source_id))
        with self.assertRaises(DatabaseError), transaction.atomic():
            PublicRecordRow.objects.filter(dataset_id=source_id, number=2).update(values=["changed"])
        self.assertEqual(self.client.get(detail).json()["dataset"]["edition"], "January")

    def test_only_cited_cell_reaches_the_report_and_grants_cover_the_dataset(self):
        source = self.send().json()["id"]
        detail = f"{self.url}/{source}"
        citation = self.client.post(detail + "/rows/2/cite", {"column": 0}, content_type="application/json")
        self.assertEqual(citation.status_code, 201, citation.content)
        anchor = citation.json()
        self.assertEqual(anchor["quote"], "0007")
        self.assertEqual(anchor["locator"], "Edition January · CSV record 2 · column 1 (Registry ID)")
        finding = self.client.post(self.base + "/findings", {
            "title": "Registration observed", "body": "The record was located.",
            "citations": [{"anchor_id": anchor["id"], "role": "supports"}],
        }, content_type="application/json")
        selection = {"title": "Registry brief", "finding_ids": [finding.json()["id"]]}

        def preview():
            return self.client.post(self.base + "/reports/preview", selection, content_type="application/json")

        self.assertEqual(preview().status_code, 404)
        acquisition = f"{self.base}/originals/{source}"
        self.client.patch(acquisition, {"report_allowed": True}, content_type="application/json")
        approved = preview()
        entry = approved.json()["sources"][0]
        self.assertEqual((entry["locator"], entry["excerpt"], entry["sha256"]),
                         (anchor["locator"], "0007", sha256(self.content).hexdigest()))
        self.assertNotContains(approved, "private")
        self.assertNotContains(approved, "Northern")
        different = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Other")
        self.assertEqual(self.client.get(f"/api/investigations/{different.pk}/datasets/{source}").status_code, 404)
        original_path(self.inv.matter_id, entry["sha256"]).unlink()
        self.assertEqual(self.client.get(detail).status_code, 409)
        self.assertEqual(preview().status_code, 409)
        self.client.patch(acquisition, {"read_allowed": False}, content_type="application/json")
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.assertEqual(self.client.get(self.url).json()["datasets"], [])
        self.assertEqual(self.client.post(detail + "/rows/2/cite", {"column": 0}, content_type="application/json").status_code, 404)

    def test_bad_csv_changed_preview_or_invalid_column_creates_no_records(self):
        for content in (b'x,y\n1\n', b'x\n"open', b'x\n\xff', b'x\n\x00'):
            self.assertEqual(self.send(data=content).status_code, 400)
        self.assertEqual(self.send(preview_sha256="f" * 64).status_code, 409)
        self.assertEqual(self.send(label_column=10).status_code, 400)
        self.assertFalse(Acquisition.objects.exists())
        self.assertFalse(PublicDataset.objects.exists())
        self.assertFalse(PublicRecordRow.objects.exists())

    def test_timeline_event_pins_mapped_cells_and_preserves_editions(self):
        source = self.send().json()["id"]
        anchor = self.client.post(f"{self.url}/{source}/rows/2/cite", {"column": 2}, content_type="application/json").json()["id"]
        path = self.base + "/timeline"
        fields = {"title": "Registry entry issued", "precision": "day", "date_start": "2024-01-02",
                  "request_id": str(uuid4()), "dataset_id": source, "row": 2}
        invalid = self.client.post(path, {**fields, "anchor_ids": [999999]}, content_type="application/json")
        self.assertEqual(invalid.status_code, 404)
        self.assertEqual(SourceAnchor.objects.count(), 1)
        saved = self.client.post(path, fields, content_type="application/json")
        self.assertEqual(saved.status_code, 201, saved.content)
        event = saved.json()
        refs = {c["quote"]: c for c in event["citations"]}
        self.assertEqual(set(refs), {"2024-01-02", "Northern, Workshop"})
        self.assertEqual(refs["2024-01-02"]["anchor_id"], anchor)
        self.assertEqual(refs["2024-01-02"]["locator"], "Edition January · CSV record 2 · column 3 (Issued)")
        self.assertTrue(all(c["sha256"] == sha256(self.content).hexdigest() for c in refs.values()))
        self.assertEqual(self.client.post(path, fields, content_type="application/json").json(), event)
        newer = self.send(previous=source, edition="February", request_id=str(uuid4())).json()["id"]
        self.assertEqual(self.client.get(path, {"original_id": newer}).json()["total"], 0)
        self.assertEqual(self.client.get(path, {"anchor_id": anchor}).json()["events"][0]["id"], event["id"])
        self.assertEqual(self.client.get(f"{path}/{event['id']}").json()["citations"], event["citations"])

    def test_selected_records_create_separate_cited_entities_atomically(self):
        source = self.send(data=b"ID,Name,Date\n0007,Fir Example,Monday\n0011,Fir Example,Tuesday\n").json()["id"]

        def add(records):
            return self.client.post(f"{self.url}/{source}/entities", {
                "kind": "organization", "namespace": "Example register", "records": records,
            }, content_type="application/json")

        self.assertEqual(add([2, 99]).status_code, 404)
        self.assertFalse(SourceAnchor.objects.exists())
        self.assertEqual(self.client.get(self.base + "/entities").json()["total"], 0)
        result = add([3, 2])
        self.assertEqual(result.status_code, 201, result.content)
        entities = result.json()["entities"]
        self.assertEqual([e["record"] for e in entities], [3, 2])
        self.assertNotEqual(entities[0]["id"], entities[1]["id"])
        for e, identifier in zip(entities, ["0011", "0007"], strict=True):
            record = self.client.get(self.base + "/entities/" + str(e["id"])).json()["entity"]
            self.assertEqual((record["resolved_id"], record["identifier"]), (e["id"], identifier))
            self.assertEqual({(c["original_id"], c["quote"]) for c in record["citations"]},
                             {(source, "Fir Example"), (source, identifier)})
        retry = add([3, 2])
        self.assertEqual(retry.status_code, 200, retry.content)
        self.assertEqual(retry.json()["entities"], [dict(e, created=False) for e in entities])
        self.assertEqual(SourceAnchor.objects.count(), 4)
