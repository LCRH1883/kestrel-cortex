import csv
import io
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from caseorg_core.workspaces.models import Matter

from .documents.scope import original_path
from .models import Investigation


class CsvExportTests(TestCase):
    def setUp(self):
        self.enterContext(self.settings(OSINT_VAULT_DIR=Path(self.enterContext(TemporaryDirectory()))))
        self.user = get_user_model().objects.create_user(username="synthetic-export")
        self.inv = Investigation.objects.create(owner=self.user, matter=Matter.objects.create(), title="Pier survey")
        self.client.force_login(self.user)
        self.base = f"/api/investigations/{self.inv.pk}"
        self.url = self.base + "/exports/csv"
        self.source, self.anchor = self.passage("Pier 7")

    def write(self, endpoint, method="post", **fields):
        if method == "post":
            fields["request_id"] = str(uuid4())
        result = getattr(self.client, method)(self.base + endpoint, fields, content_type="application/json")
        self.assertIn(result.status_code, (200, 201), result.content)
        return result.json()

    def passage(self, text):
        source = self.client.post(self.base + "/originals", {
            "file": SimpleUploadedFile("@index.txt", text.encode()), "request_id": str(uuid4()),
        }).json()
        self.write(f"/originals/{source['id']}", "patch", report_allowed=True)
        anchor = self.write(f"/originals/{source['id']}/anchors", kind="text", page=1, start=0, end=len(text))
        return source, anchor["id"]

    def preview(self, kind, *ids, status=200):
        result = self.client.post(self.url + "/preview", {"kind": kind, "ids": ids}, content_type="application/json")
        self.assertEqual(result.status_code, status, result.content)
        return result.json()

    def rows(self, preview):
        result = self.client.get(preview["download_url"])
        self.assertEqual(result.status_code, 200, result.content)
        self.assertIn("attachment", result["Content-Disposition"])
        self.assertIn("no-store", result["Cache-Control"])
        decoded = list(csv.reader(io.StringIO(result.content.decode("utf-8-sig"))))
        self.assertEqual(decoded, [preview["columns"], *preview["rows"]])
        return [dict(zip(decoded[0], row, strict=True)) for row in decoded[1:]]

    def relationship(self, target_anchor):
        a, b = [self.write("/entities", kind="organization", label=label, anchor_id=anchor)["id"]
                for label, anchor in (("=SUM(1,2)", self.anchor), ("North Dock", target_anchor))]
        link = self.write("/relationships", source_id=a, target_id=b, kind="supplies", confidence="medium",
                          anchor_ids=[self.anchor], note="Private research note")
        return a, b, link["id"]

    def test_spreadsheet_safe_exact_preview_with_direction_and_provenance(self):
        a, b, link = self.relationship(self.anchor)
        entities = self.rows(self.preview("entities", b, a))
        self.assertEqual([r["label"] for r in entities], ["North Dock", "'=SUM(1,2)"])
        self.preview("entities", a, a, status=400)
        preview = self.preview("relationships", link)
        self.assertNotIn("Private research note", str(preview))
        rows = self.rows(preview)
        self.assertEqual([r["citation_role"] for r in rows], ["record", "source", "target"])
        row = rows[0]
        self.assertEqual([row[f] for f in ("source_id", "target_id", "relationship", "confidence")],
                         [str(a), str(b), "supplies", "medium"])
        self.assertEqual(row["source_label"], "'=SUM(1,2)")
        self.assertEqual(row["filename"], "'@index.txt")
        self.assertEqual(row["original_id"], str(self.source["id"]))
        self.assertEqual(row["sha256"], self.source["sha256"])
        self.assertIn("Page 1", row["locator"])

    def test_place_export_rechecks_every_linked_source_including_endpoint(self):
        target, anchor = self.passage("North Dock")
        _, _, link = self.relationship(anchor)
        event = self.write("/timeline", title="Survey", precision="month", date_start="2024-02-08",
                           approximate=True, relationship_id=link, anchor_ids=[self.anchor])["id"]
        place = self.write("/places", title="Pier entrance", precision="area", radius_km=4.5,
                           latitude=49, longitude=-123, event_id=event, anchor_ids=[self.anchor])["id"]
        first = self.rows(self.preview("events", event))[0]
        self.assertEqual([first[k] for k in ("precision", "approximate", "date_end")], ["month", "true", "2024-02-29"])
        preview = self.preview("places", place)
        rows = self.rows(preview)
        self.assertEqual([rows[0][k] for k in ("precision", "radius_km", "longitude")], ["area", "4.5", "-123.0"])
        self.assertIn(str(target["id"]), {r["original_id"] for r in rows})
        self.write(f"/relationships/{link}", "patch", confidence="low")
        self.assertEqual(self.client.get(preview["download_url"]).status_code, 409)
        preview = self.preview("places", place)
        self.write(f"/originals/{target['id']}", "patch", report_allowed=False)
        self.assertEqual(self.client.get(preview["download_url"]).status_code, 404)
        self.preview("places", place, status=404)
        query = {"kind": "places", "q": "entrance"}
        page = self.client.get(self.url, query).json()
        self.assertEqual(page["items"][0]["blocked"][0]["id"], target["id"])
        self.write(f"/originals/{target['id']}", "patch", read_allowed=False)
        self.assertEqual(self.client.get(self.url, query).json()["total"], 0)

    def test_refuses_changed_damaged_and_foreign_selections(self):
        event = self.write("/timeline", title="Undated", precision="unknown", anchor_ids=[self.anchor])["id"]
        preview = self.preview("events", event)
        self.write(f"/timeline/{event}", "patch", title="Corrected")
        self.assertEqual(self.client.get(preview["download_url"]).status_code, 409)
        updated = self.preview("events", event)
        other = Investigation.objects.create(owner=self.user, matter=Matter.objects.create(), title="Other")
        response = self.client.post(f"/api/investigations/{other.pk}/exports/csv/preview",
                                    {"kind": "events", "ids": [event]}, content_type="application/json")
        self.assertEqual(response.status_code, 404)
        original_path(self.inv.matter_id, self.source["sha256"]).unlink()
        self.assertEqual(self.client.get(updated["download_url"]).status_code, 409)
        self.client.force_login(get_user_model().objects.create_user(username="synthetic-outsider"))
        self.assertEqual(self.client.get(updated["download_url"]).status_code, 404)
