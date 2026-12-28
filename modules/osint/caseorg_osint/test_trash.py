from datetime import date
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, connection, transaction
from django.test import TestCase

from caseorg_core.workspaces.models import Matter

from . import backup_archive, investigation_transfer as transfer
from .documents.scope import original_path
from .erasure import remove_files
from .models import (
    Acquisition, AttributeCitation, Entity, EntityAttribute, EntityMatch, EvidenceFlag, Finding, FindingCitation,
    Hypothesis, HypothesisFinding, HypothesisSource, Investigation, PendingErasure, PlaceCitation, PlaceObservation,
    Relationship, RelationshipCitation, ResearchCitation, ResearchEntry, SavedSearch, SearchHit, SourceAnchor,
    SourceAssessment, SourcePage, TextRecognition, TimelineEvent, TimelineEventCitation, VisualReading, WorkItem,
    WorkItemCitation,
)


class TrashTests(TestCase):
    def setUp(self):
        self.vault = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(self.settings(OSINT_VAULT_DIR=self.vault))
        self.owner = get_user_model().objects.create_user(username="tidy-analyst")
        self.client.force_login(self.owner)
        self.inv = self.investigation("Harbour")
        self.base = f"/api/investigations/{self.inv.pk}"

    def investigation(self, title):
        return Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title=title)

    def save(self, text, inv=None, **fields):
        response = self.client.post(f"/api/investigations/{(inv or self.inv).pk}/originals", {
            "request_id": str(uuid4()), "file": SimpleUploadedFile("notice.txt", text.encode()), **fields})
        self.assertEqual(response.status_code, 201, response.content)
        return Acquisition.objects.get(pk=response.json()["id"])

    def post(self, path, data=None):
        return self.client.post(path, data or {}, content_type="application/json")

    def cite(self, source):
        return SourceAnchor.objects.create(acquisition=source, kind="file")

    def trash(self, source):
        self.assertEqual(self.post(f"{self.base}/originals/{source.pk}/trash").status_code, 204)

    def path(self, source):
        return original_path(source.investigation.matter_id, source.sha256)

    def made(self, model, citation=None, parent="", anchors=(), **fields):
        if model not in (Finding, ResearchEntry):
            fields.update(request_id=uuid4(), creation_fingerprint="0" * 64)
        row = model.objects.create(investigation=self.inv, **fields)
        for anchor in anchors:
            extra = {"role": "supports"} if citation is FindingCitation else {}
            citation.objects.create(**{parent: row}, anchor=anchor, **extra)
        return row

    def freeze(self, source):
        Acquisition.objects.filter(pk=source.pk).update(report_allowed=True)
        finding = self.post(self.base + "/findings", {"title": "Berth", "body": "It moved.", "citations": [
            {"anchor_id": self.cite(source).pk, "role": "supports"}]}).json()
        draft = {"title": "Berth report", "finding_ids": [finding["id"]]}
        token = self.post(self.base + "/reports/preview", draft).json()["preview_token"]
        report = self.post(self.base + "/reports", {**draft, "preview_token": token})
        self.assertEqual(report.status_code, 201, report.content)
        return finding["id"]

    def test_trash_hides_an_original_and_its_records_until_restored(self):
        source = self.save("The berth moved.")
        finding = self.made(Finding, FindingCitation, "finding", [self.cite(source)], title="Berth", body="Moved")
        search = SavedSearch.objects.create(investigation=self.inv, analyst=self.owner, target="originals",
                                            name="Berths", query="berth", checked_through=source.pk)
        self.trash(source)
        record = f"{self.base}/originals/{source.pk}"
        for path in (record, record + "/file", record + "/pages/1", record + "/anchors"):
            self.assertEqual(self.client.get(path).status_code, 404, path)
        self.assertEqual(self.client.patch(record, {"report_allowed": True}, content_type="application/json").status_code, 404)
        self.assertEqual(self.post(record + "/trash").status_code, 404)
        self.assertEqual(self.client.get(self.base + "/originals").json()["originals"], [])
        self.assertEqual(self.client.get(self.base + "/findings").json()["findings"], [])
        self.assertEqual(self.client.get(self.base + "/search?q=berth").json()["total"], 0)
        item, = self.client.get("/api/trash").json()["items"]
        self.assertEqual((item["kind"], item["id"], item["investigation"], item["reports"]),
                         ("original", source.pk, "Harbour", 0))

        restored = self.post(f"/api/trash/original/{source.pk}/restore")
        self.assertEqual(restored.json(), {"investigation": self.inv.pk, "original": source.pk})
        self.assertEqual(self.client.get(record + "/pages/1").json()["text"], "The berth moved.")
        self.assertEqual(self.client.get(self.base + "/findings").json()["findings"][0]["id"], finding.pk)
        search.refresh_from_db()
        self.assertEqual(search.checked_through, source.pk - 1)
        self.assertEqual(self.client.get("/api/trash").json()["items"], [])

    def test_only_the_owner_can_reach_the_trash(self):
        source = self.save("Private")
        self.trash(source)
        self.client.force_login(get_user_model().objects.create_user(username="someone-else"))
        self.assertEqual(self.client.get("/api/trash").json()["items"], [])
        item = f"/api/trash/original/{source.pk}"
        self.assertEqual(self.client.get(item).status_code, 404)
        self.assertEqual(self.client.delete(item).status_code, 404)
        self.assertEqual(self.post(item + "/restore").status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get("/api/trash").status_code, 403)
        self.assertTrue(self.path(source).exists())

    def everything(self, gone, kept):
        """Every kind of record that can depend on an original: one on `gone` alone, one shared with `kept`."""
        a, b = self.cite(gone), self.cite(kept)
        rows = {}
        for name, anchors in (("alone", [a]), ("shared", [a, b])):
            rows[name] = {
                "finding": self.made(Finding, FindingCitation, "finding", anchors, title="Finding", body=name),
                "research": self.made(ResearchEntry, ResearchCitation, "entry", anchors, title=name),
                "work": self.made(WorkItem, WorkItemCitation, "item", anchors, kind="task", title=name),
            }
        entity = {name: Entity.objects.create(investigation=self.inv, kind="place", label=name, anchor=anchor)
                  for name, anchor in (("gone", a), ("left", b), ("right", b))}
        EntityMatch.objects.create(investigation=self.inv, left=entity["gone"], right=entity["left"],
                                   decision="reject", reviewer=self.owner)
        links = {name: self.made(Relationship, RelationshipCitation, "relationship", anchors, kind="near",
                                 source=entity[source], target=entity["right"])
                 for name, source, anchors in (("doomed", "gone", [b]), ("alone", "left", [a]), ("shared", "left", [a, b]))}
        for owner, anchors in (("gone", [b]), ("left", [a]), ("right", [a, b])):
            self.made(EntityAttribute, AttributeCitation, "attribute", anchors, entity=entity[owner], name="Use", value="Pier")
        day = {"precision": "day", "date_start": date(2026, 12, 1), "date_end": date(2026, 12, 1)}
        event = self.made(TimelineEvent, TimelineEventCitation, "event", [a], title="alone", **day)
        rows["event"] = self.made(TimelineEvent, TimelineEventCitation, "event", [b], title="kept",
                                  relationship=links["doomed"], **day)
        self.made(PlaceObservation, PlaceCitation, "place", [a], title="alone", precision="unknown")
        rows["place"] = self.made(PlaceObservation, PlaceCitation, "place", [b], title="kept", precision="unknown",
                                  entity=entity["gone"], event=event)
        hypothesis = self.made(Hypothesis, title="It moved")
        for name in ("alone", "shared"):
            link = HypothesisFinding.objects.create(hypothesis=hypothesis, finding=rows[name]["finding"],
                                                    role="supports", finding_token="0" * 64)
            HypothesisSource.objects.create(link=link, anchor=a)
        search = SavedSearch.objects.create(investigation=self.inv, analyst=self.owner, target="originals", name="S", query="x")
        SearchHit.objects.create(search=search, acquisition=gone, page=1, state="new")
        EvidenceFlag.objects.create(analyst=self.owner, acquisition=gone, anchor=a)
        SourceAssessment.objects.create(acquisition=gone, rating="high", assessed_by=self.owner)
        VisualReading.objects.create(acquisition=gone, number=1, preview_sha256="0" * 64, text="x", lines=[])
        TextRecognition.objects.create(acquisition=gone, requested_by=self.owner, run=uuid4())
        return rows

    def test_single_investigation_transfer_preserves_graph_and_frozen_report(self):
        from .models import ReportRevision, Transcription, TranscriptLine

        first = self.save("First notice")
        self.everything(first, self.save("Second notice"))
        transcription = Transcription.objects.create(acquisition=first, model_name="tiny", revision="test")
        line = TranscriptLine.objects.create(transcription=transcription, number=1, start=10, end=50, text="Notice")
        SearchHit.objects.filter(acquisition=first).update(page=None, transcript_line=line.pk)
        self.freeze(first)
        report = ReportRevision.objects.get(investigation=self.inv)
        self.save("OTHER PRIVATE WORK", inv=self.investigation("Other"))
        archive = BytesIO()
        transfer.export_investigation(self.owner, self.inv.pk, archive)
        self.assertNotIn(b"OTHER PRIVATE WORK", archive.getvalue())
        recipient = get_user_model().objects.create_user(username="new-owner")
        archive.seek(0)
        copy = transfer.import_investigation(recipient, archive)
        self.assertNotEqual(copy.matter_id, self.inv.matter_id)
        self.assertEqual(copy.owner, recipient)
        hit = SearchHit.objects.get(search__investigation=copy)
        self.assertNotEqual(hit.transcript_line, line.pk)
        self.assertTrue(TranscriptLine.objects.filter(pk=hit.transcript_line, transcription__acquisition=hit.acquisition).exists())
        self.assertEqual(PlaceCitation.objects.filter(place__investigation=copy).count(), 2)
        revision = ReportRevision.objects.get(investigation=copy)
        self.assertEqual(bytes(revision.pdf), bytes(report.pdf))
        entry = revision.manifest["sources"][0]
        anchor = SourceAnchor.objects.get(pk=entry["anchor_id"])
        self.assertEqual(anchor.acquisition.investigation, copy)
        self.assertEqual(self.path(anchor.acquisition).read_bytes(), b"First notice")
        self.assertEqual(anchor.acquisition_id, entry["original_id"])
        self.assertEqual(TextRecognition.objects.get(acquisition__investigation=copy).state, "stopped")

    def test_transfer_rejects_damage_and_unreadable_sources(self):
        source = self.save("UNIQUE NOTICE")
        output = BytesIO()
        transfer.export_investigation(self.owner, self.inv.pk, output)
        before = set(self.vault.iterdir())
        corrupt = output.getvalue().replace(b"UNIQUE NOTICE", b"unique notice")
        with self.assertRaises(backup_archive.BackupError):
            transfer.import_investigation(self.owner, BytesIO(corrupt))
        self.assertEqual(Investigation.objects.count(), 1)
        self.assertEqual(set(self.vault.iterdir()), before)
        Acquisition.objects.filter(pk=source.pk).update(read_allowed=False)
        with self.assertRaises(transfer.TransferError):
            transfer.export_investigation(self.owner, self.inv.pk, BytesIO())

    def test_permanent_deletion_removes_every_dependent_and_keeps_the_analysts_writing(self):
        gone, kept = self.save("First notice"), self.save("Second notice")
        later = self.save("Third notice", previous=gone.pk)
        attached = Acquisition.objects.get(pk=self.save("Attached").pk)
        connected = Acquisition(**{f.attname: getattr(attached, f.attname) for f in Acquisition._meta.concrete_fields
                                   if f.name not in ("id", "request_id", "series", "attached_to")},
                                request_id=uuid4(), series=uuid4(), attached_to=gone)
        connected.save()
        rows = self.everything(gone, kept)
        self.trash(gone)
        plan = self.client.get(f"/api/trash/original/{gone.pk}").json()
        self.assertEqual(plan["removed"], {"entities": 1, "relationships": 2, "attributes": 2, "timeline": 1, "places": 1})
        self.assertEqual(plan["uncited"], {"relationships": 1, "attributes": 1, "findings": 2, "research": 2, "work": 2,
                                           "hypotheses": 1})
        self.assertFalse(plan["file_shared"])
        path = self.path(gone)
        self.assertTrue(path.exists())

        deleted = self.client.delete(f"/api/trash/original/{gone.pk}")
        self.assertEqual((deleted.status_code, deleted.json()), (200, {"files_left": 0}), deleted.content)
        self.assertFalse(path.exists())
        self.assertTrue(self.path(kept).exists())
        self.assertFalse(PendingErasure.objects.exists())
        self.assertFalse(Acquisition.objects.filter(pk=gone.pk).exists())
        self.assertFalse(SourcePage.objects.filter(acquisition_id=gone.pk).exists())
        for model, remaining in ((Entity, 2), (EntityMatch, 0), (Relationship, 1), (EntityAttribute, 1),
                                 (TimelineEvent, 1), (PlaceObservation, 1), (Finding, 2), (ResearchEntry, 2),
                                 (WorkItem, 2), (Hypothesis, 1), (HypothesisFinding, 1), (SearchHit, 0), (EvidenceFlag, 0)):
            self.assertEqual(model.objects.count(), remaining, model)
        later.refresh_from_db(), connected.refresh_from_db()
        self.assertEqual((later.previous_id, later.version, connected.attached_to_id), (None, 2, None))
        rows["event"].refresh_from_db(), rows["place"].refresh_from_db()
        self.assertEqual((rows["event"].relationship_id, rows["place"].entity_id, rows["place"].event_id), (None,) * 3)
        findings = {row["body"]: row for row in self.client.get(self.base + "/findings").json()["findings"]}
        self.assertEqual([len(findings[name]["citations"]) for name in ("alone", "shared")], [0, 1])
        for page in ("hypotheses", "entities", "relationships", "timeline", "places", "research", "work", "dashboard"):
            self.assertEqual(self.client.get(f"{self.base}/{page}").status_code, 200, page)
        self.assertEqual(len(self.client.get(self.base + "/hypotheses").json()["hypotheses"]), 1)
        self.assertEqual(self.client.delete(f"/api/trash/original/{gone.pk}").status_code, 404)

    def test_a_saved_report_blocks_permanent_deletion(self):
        source = self.save("The berth moved.")
        finding = self.freeze(source)
        # The report keeps its evidence even after the finding itself changes.
        Finding.objects.get(pk=finding).citations.all().delete()
        self.trash(source)
        self.assertEqual(self.client.get("/api/trash").json()["items"][0]["reports"], 1)
        refused = self.client.delete(f"/api/trash/original/{source.pk}")
        self.assertEqual(refused.status_code, 409)
        self.assertIn("saved report", refused.json()["detail"])
        with patch("caseorg_osint.trash_api._reports", return_value=0):
            with self.assertRaises(DatabaseError), transaction.atomic():
                self.client.delete(f"/api/trash/original/{source.pk}")
        self.assertTrue(SourcePage.objects.filter(acquisition=source).exists())
        self.post(f"/api/trash/original/{source.pk}/restore")
        self.assertEqual(self.post(self.base + "/trash").status_code, 204)
        refused = self.client.delete(f"/api/trash/investigation/{self.inv.pk}")
        self.assertEqual(refused.status_code, 409)
        self.assertTrue(self.path(source).exists())

    def test_the_database_only_lets_go_of_what_is_in_the_trash(self):
        source = self.save("Kept")
        rows = (SourcePage.objects.filter(acquisition=source), Acquisition.objects.filter(pk=source.pk))

        def refused(rows):
            with self.assertRaises(DatabaseError), transaction.atomic():
                rows._raw_delete("default")

        with connection.cursor() as cursor:
            cursor.execute("SELECT set_config('osint.erasing', 'on', true)")
        for row in rows:
            refused(row)
        with self.assertRaises(DatabaseError), transaction.atomic():
            Acquisition.objects.filter(pk=source.pk).update(filename="other.txt")
        with connection.cursor() as cursor:
            cursor.execute("SELECT set_config('osint.erasing', 'off', true)")
        self.trash(source)
        for row in rows:
            refused(row)

    def test_identical_bytes_stay_while_another_original_uses_them(self):
        first, second = self.save("Same words"), self.save("Same words")
        self.trash(first)
        self.assertTrue(self.client.get(f"/api/trash/original/{first.pk}").json()["file_shared"])
        self.assertEqual(self.client.delete(f"/api/trash/original/{first.pk}").status_code, 200)
        self.assertTrue(self.path(second).exists())
        self.assertEqual(self.client.get(f"{self.base}/originals/{second.pk}/pages/1").status_code, 200)

    def test_an_investigation_is_hidden_restored_and_erased_whole(self):
        other = self.investigation("Other")
        untouched = self.save("Elsewhere", other)
        gone, kept = self.save("First notice"), self.save("Second notice")
        self.save("Third notice", previous=gone.pk)
        self.everything(gone, kept)
        self.client.post(self.base + "/evidence", {"title": "Reference"}, content_type="application/json")
        content = b"ID,Name\r\n1,Pier\r\n"
        table = self.client.post(self.base + "/datasets", {
            "file": SimpleUploadedFile("list.csv", content), "title": "Register", "edition": "May",
            "preview_sha256": sha256(content).hexdigest(), "request_id": str(uuid4()), "label_column": 1})
        self.assertEqual(table.status_code, 201, table.content)
        self.trash(kept)
        self.assertEqual(self.post(self.base + "/trash").status_code, 204)
        for path in ("", "/originals", "/evidence", "/evidence/1", "/research", "/dashboard"):
            self.assertEqual(self.client.get(self.base + path).status_code, 404, path)
        self.assertEqual([row["id"] for row in self.client.get("/api/investigations").json()["investigations"]], [other.pk])
        item, = self.client.get("/api/trash").json()["items"]
        self.assertEqual(item["kind"], "investigation")
        self.assertEqual(self.client.get("/api/review/alerts").json()["alerts"], {})
        self.assertEqual(self.post(f"/api/trash/original/{kept.pk}/restore").status_code, 404)

        self.assertEqual(self.post(f"/api/trash/investigation/{self.inv.pk}/restore").status_code, 200)
        self.assertEqual(len(self.client.get(self.base + "/originals").json()["originals"]), 3)
        self.assertEqual(len(self.client.get("/api/trash").json()["items"]), 1)
        self.post(self.base + "/trash")
        folder = self.vault / str(self.inv.matter_id)
        self.assertTrue(folder.exists())
        deleted = self.client.delete(f"/api/trash/investigation/{self.inv.pk}")
        self.assertEqual((deleted.status_code, deleted.json()), (200, {"files_left": 0}), deleted.content)
        self.assertFalse(folder.exists())
        self.assertTrue(self.path(untouched).exists())
        # Only numeric action receipts survive. No evidence content or descriptive fields remain.
        history = self.client.get("/api/audit")
        self.assertEqual(history.json()["items"][0]["action"], "Permanent deletion · investigation")
        self.assertEqual(history.json()["items"][0]["investigation_id"], self.inv.pk)
        for text in (b"Harbour", b"First notice", b"notice.txt", b"Register", b"list.csv", b"Third notice"):
            self.assertNotIn(text, history.content)
        for item in history.json()["items"]:
            self.assertTrue(all(type(value) is int for value in item["references"].values()))
        self.assertEqual(self.client.get(self.base + "/audit").status_code, 404)
        left = {model._meta.label: model.objects.count() for model in apps.get_app_config("osint").get_models()
                if model.objects.exists()}
        self.assertEqual(left, {"osint.Investigation": 1, "osint.Acquisition": 1, "osint.SourcePage": 1,
                                "osint.ReadingFingerprint": 1, "osint.AuditEntry": len(history.json()["items"])})
        self.assertEqual(Matter.objects.count(), 1)

    def test_bytes_that_could_not_be_removed_are_retried(self):
        source, second = self.save("Stubborn"), self.save("Another")
        path = self.path(source)
        self.trash(source)
        with patch("pathlib.Path.unlink", side_effect=PermissionError):
            self.assertEqual(self.client.delete(f"/api/trash/original/{source.pk}").json(), {"files_left": 1})
        self.assertTrue(path.exists())
        self.trash(second)
        self.assertEqual(self.client.delete(f"/api/trash/original/{second.pk}").json(), {"files_left": 0})
        self.assertFalse(path.exists())
        # The same bytes can be preserved again before a retry. They then belong to the new receipt.
        again = self.save("Stubborn")
        PendingErasure.objects.create(matter=self.inv.matter_id, sha256=again.sha256)
        self.assertEqual(remove_files(), 0)
        self.assertTrue(path.exists())

    def test_backups(self):
        source, kept = self.save("In the Trash"), self.save("In use")
        self.trash(source)
        out = BytesIO()
        self.assertEqual(backup_archive.write(BytesIO(b"PGDMP synthetic"), out), [])
        with tarfile.open(fileobj=BytesIO(out.getvalue())) as archive:
            names = {Path(name).name for name in archive.getnames()}
        self.assertLessEqual({source.sha256, kept.sha256}, names)
        with patch("caseorg_osint.trash_api.may_erase", return_value=False):
            refused = self.client.delete(f"/api/trash/original/{source.pk}")
        self.assertEqual(refused.status_code, 409)
        self.assertIn("backup", refused.json()["detail"])
        self.assertTrue(self.path(source).exists())
