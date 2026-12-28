"""Small, synthetic recordings. The real isolated decoder is exercised without any network or model."""

from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import DatabaseError, transaction
from django.test import TestCase
from django.utils import timezone

from caseorg_core.chats.services import speech_engine
from caseorg_core.workspaces.models import Matter

from . import speech_models, transcription
from .documents import scope
from .models import Acquisition, Investigation, SavedSearch, SearchHit, TranscriptLine, Transcription, TranscriptionJob
from .test_recordings import sound


class TranscriptTests(TestCase):
    def setUp(self):
        self.enterContext(self.settings(OSINT_VAULT_DIR=Path(self.enterContext(TemporaryDirectory()))))
        self.owner = get_user_model().objects.create_user(username="listener")
        self.client.force_login(self.owner)
        self.inv = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Harbour")
        self.url = f"/api/investigations/{self.inv.pk}"
        self.jobs = []
        self.enterContext(patch.object(transcription, "enqueue", lambda *job: self.jobs.append(job)))
        self.installed = self.enterContext(patch.object(speech_models, "installed", return_value=True))
        self.engine = self.enterContext(patch.object(speech_engine.engine, "transcribe"))
        self.engine.return_value = speech_engine.Result("en", [(0, 0.32, "The ferry"), (0.41, 0.93, "arrives on Friday.")])

    def upload(self, data=None, filename="audio.wav"):
        response = self.client.post(self.url + "/originals", {
            "request_id": str(uuid4()), "file": SimpleUploadedFile(filename, sound() if data is None else data)})
        self.assertEqual(response.status_code, 201, response.content)
        self.source = Acquisition.objects.get(pk=response.json()["id"])
        self.item = f"{self.url}/originals/{self.source.pk}"
        self.path = self.item + "/transcript"

    def act(self, **data):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(self.path, {"action": "start", "model": "base", **data}, content_type="application/json")

    def work(self):
        transcription.transcribe(*self.jobs[-1])

    def view(self, **query):
        result = self.client.get(self.path, query)
        self.assertEqual(result.status_code, 200, result.content)
        self.assertIn("no-store", result["Cache-Control"])
        return result.json()

    def test_background_batch_uses_existing_transcription_worker(self):
        from .processing import process
        self.upload()
        path = self.url + "/jobs"
        response = self.client.post(path, {"action": "speech", "model": "base", "sources": [self.source.pk]},
                                    content_type="application/json")
        self.assertEqual(response.status_code, 202, response.content)
        job, = self.client.get(path).json()["items"]
        with self.captureOnCommitCallbacks(execute=True):
            process(job["id"], 0)
        self.assertEqual(len(self.jobs), 1)
        self.work()
        self.assertEqual(self.client.get(path).json()["items"][0]["state"], "done")
        self.assertEqual(self.view()["lines"][1]["text"], "arrives on Friday.")

    def test_search_alerts_and_moment_citations(self):
        self.upload()
        SavedSearch.objects.create(investigation=self.inv, analyst=self.owner, target="originals", name="Friday",
                                   query="friday", checked_through=self.source.pk)
        self.assertFalse(self.view()["readings"])
        self.assertEqual(self.act().status_code, 202)
        self.assertEqual(self.act().status_code, 200)
        self.assertEqual(len(self.jobs), 1)
        self.work()
        self.work()  # same delivery again
        self.assertEqual(self.engine.call_count, 1)
        self.assertIsNone(self.engine.call_args.kwargs["language"])
        data = self.view()
        line = data["lines"][1]
        self.assertEqual((line["start"], line["end"], line["text"]), (410, 930, "arrives on Friday."))
        self.assertEqual((data["readings"][0]["detected"], data["readings"][0]["state"]), ("en", "done"))
        self.assertEqual(self.view(q="FRIDAY")["lines"], [line])
        matches = self.client.get(self.url + "/originals?q=friday").json()["originals"]
        self.assertEqual(matches[0]["match_transcript"], line["id"])
        groups = self.client.get(self.url + "/search?q=friday").json()["groups"]
        found = next(g for g in groups if g["kind"] == "originals")["items"][0]
        self.assertEqual(found["transcript_line"], line["id"])
        self.assertIn("Machine transcript", found["label"])
        hit = SearchHit.objects.get()
        self.assertEqual((hit.state, hit.transcript_line), ("new", line["id"]))
        path = f"{self.url}/review/matches/{hit.pk}"
        context = self.client.get(path).json()["context"]
        self.assertEqual((context["kind"], context["match"], context["can_cite"]), ("media", "Friday", False))
        self.assertEqual(self.client.post(path + "/cite").status_code, 400)
        anchor = self.client.post(self.item + "/anchors", {"kind": "media", "start": line["start"], "end": line["end"]},
                                  content_type="application/json").json()
        self.assertEqual((anchor["start"], anchor["end"], anchor["quote"]), (410, 930, ""))
        self.assertFalse(self.source.sourcepage_set.exists())
        # A second language keeps the first reading, its exact link and prior alert decision.
        SearchHit.objects.update(state="reviewed")
        self.assertEqual(self.act(language="en").status_code, 202)
        self.work()
        self.assertEqual(self.engine.call_args.kwargs["language"], "en")
        self.assertEqual(len(self.view()["readings"]), 2)
        self.assertEqual(self.view(line=line["id"])["selected"], data["selected"])
        self.assertEqual(SearchHit.objects.get().state, "reviewed")
        self.assertEqual(self.act().status_code, 200)
        self.assertEqual(len(self.jobs), 2)

    def test_review_preserves_original_and_exports_scoped_subtitles(self):
        self.upload()
        self.act()
        self.work()
        page = self.view()
        line = page["lines"][0]
        update = self.path + "/lines/" + str(line["id"])
        export = self.path + "/" + str(page["selected"]) + "/export?type="
        fields = {"speaker": "Witness", "correction": "A boat\n\n<b>sailed", "revision": 0}
        self.assertEqual(self.client.post(update, fields, content_type="application/json").status_code, 200)
        self.assertEqual(self.client.post(update, fields, content_type="application/json").status_code, 409)
        self.assertEqual(self.view(q="witness")["lines"][0]["text"], "The ferry")
        self.assertContains(self.client.get(export + "vtt"), "Witness: A boat &lt;b&gt;sailed")
        self.assertContains(self.client.get(export + "srt"), "00:00:00,320")
        self.assertContains(self.client.get(export + "txt&original=1"), "The ferry")
        self.client.patch(self.item, {"read_allowed": False}, content_type="application/json")
        self.assertEqual(self.client.get(export + "txt").status_code, 404)

    def test_stop_resume_late_delivery_and_audio_overlap(self):
        self.upload(sound(63))
        self.engine.return_value = speech_engine.Result("ko", [(0, 2, "첫 부분"), (58, 60, "혼자")])
        with patch.object(transcription, "JOB_SECONDS", -1):
            self.act()
            self.assertEqual(self.act(model="small").status_code, 400)
            self.work()
        initial, old = self.jobs
        transcription.transcribe(*initial)
        row = self.view()["readings"][0]
        self.assertEqual((row["done_ms"], row["line_count"], row["state"]), (57000, 1, "running"))
        stop = {"action": "stop", "reading": row["id"], "run": row["run"]}
        self.assertEqual(self.act(**stop).json()["readings"][0]["state"], "stopped")
        transcription.transcribe(*old)
        self.assertEqual(self.engine.call_count, 1)
        self.act()
        self.act(**stop)  # stale tab must not stop the new run
        transcription.transcribe(*old)
        self.engine.return_value = speech_engine.Result("ko", [(1, 5, "다음 부분")])
        self.work()
        self.assertEqual(self.engine.call_args.kwargs["language"], "ko")
        self.assertEqual([(r["start"], r["text"]) for r in self.view()["lines"]], [(0, "첫 부분"), (58000, "다음 부분")])
        self.assertEqual(self.view()["readings"][0]["state"], "done")

    def test_stalled_job_and_missing_model(self):
        self.upload()
        self.installed.return_value = False
        self.assertEqual(self.act().status_code, 400)
        self.installed.return_value = True
        self.assertEqual(self.act(language="zz").status_code, 400)
        self.assertEqual(self.act(model="../../other").status_code, 400)
        self.act()
        TranscriptionJob.objects.update(updated_at=timezone.now() - timedelta(minutes=5))
        self.assertEqual(self.view()["readings"][0]["state"], "stalled")
        self.assertEqual(self.act().status_code, 202)
        self.installed.return_value = False
        self.work()
        self.assertEqual(self.view()["readings"][0]["state"], "failed")
        self.engine.assert_not_called()
        self.installed.return_value = True
        self.act()
        self.work()
        self.assertEqual(self.view()["readings"][0]["state"], "done")

    def test_worker_death_retries_shorter_parts_then_stops(self):
        self.upload()
        self.act()
        sizes = []

        def interrupted(job, seconds):
            sizes.append(seconds)
            raise SystemExit

        with patch.object(transcription, "_work", side_effect=interrupted):
            for _ in range(3):
                with self.assertRaises(SystemExit):
                    self.work()
            self.work()
        self.assertEqual(sizes, [60, 30, 15])
        self.assertEqual(self.view()["readings"][0]["state"], "failed")
        self.act()
        self.work()
        self.assertEqual(self.view()["readings"][0]["state"], "done")

    def test_restore_keeps_a_partial_reading_ready_to_continue(self):
        self.upload(sound(61))
        self.act()
        with patch.object(transcription, "JOB_SECONDS", -1):
            self.work()
        call_command("workspace_backup", "verify")
        self.assertEqual(self.view()["readings"][0]["state"], "running")
        call_command("workspace_backup", "after-restore")
        self.work()
        row = self.view()["readings"][0]
        self.assertEqual((row["state"], row["done_ms"], row["line_count"]), ("stopped", 58000, 2))
        self.act()
        self.work()
        self.assertEqual(self.view()["readings"][0]["state"], "done")

    def test_redelivery_after_a_settled_part_and_paused_alert(self):
        self.upload(sound(62))
        search = SavedSearch.objects.create(investigation=self.inv, analyst=self.owner, target="originals",
                                            name="Later", active=False, query="Friday", checked_through=self.source.pk)
        self.engine.side_effect = [self.engine.return_value, SystemExit, speech_engine.Result("en", [(0, 1, "Next")])]
        self.act()
        with self.assertRaises(SystemExit):
            self.work()
        self.work()
        self.assertEqual([line["start"] for line in self.view()["lines"]], [0, 410, 58000])
        self.assertFalse(SearchHit.objects.exists())
        response = self.client.patch(f"{self.url}/review/searches/{search.pk}", {"active": True},
                                     content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(SearchHit.objects.get().transcript_line, self.view()["lines"][1]["id"])

    def test_revoke_during_inference_disallows_save_even_after_restore(self):
        self.upload()
        self.act()

        def withdraw(*args, **kwargs):
            for value in (False, True):
                self.client.patch(self.item, {"read_allowed": value}, content_type="application/json")
            return self.engine.return_value

        self.engine.side_effect = withdraw
        self.work()
        self.assertFalse(TranscriptLine.objects.exists())
        self.assertEqual(self.view()["readings"][0]["state"], "stopped")
        self.engine.side_effect = None
        self.act()
        self.work()
        self.client.patch(self.item, {"read_allowed": False}, content_type="application/json")
        self.assertEqual(self.client.get(self.path).status_code, 404)
        self.assertEqual(self.act().status_code, 404)
        self.assertEqual(self.client.get(self.url + "/search?q=friday").json()["total"], 0)

    def test_tampering_before_and_after_transcription(self):
        self.upload()
        self.act()
        path = scope.original_path(self.inv.matter_id, self.source.sha256)
        original = path.read_bytes()
        path.chmod(0o600)  # only the disposable test vault
        path.write_bytes(bytes(len(original)))
        self.work()
        self.engine.assert_not_called()
        self.assertEqual(self.client.get(self.path).status_code, 409)
        self.assertEqual(TranscriptionJob.objects.get().state, "failed")
        path.write_bytes(original)
        self.act()
        self.work()
        self.assertEqual(len(self.view()["lines"]), 2)
        path.write_bytes(b"damaged")
        self.assertEqual(self.client.get(self.path).status_code, 409)
        groups = self.client.get(self.url + "/search?q=friday").json()["groups"]
        originals = next(g for g in groups if g["kind"] == "originals")
        self.assertEqual((originals["items"], originals["unavailable"]), ([], 1))

    def test_pagination_scope_and_immutable_lines(self):
        self.upload(sound(3))
        self.engine.return_value = speech_engine.Result("en", [(i / 50, (i + 1) / 50, f"Line {i}") for i in range(85)])
        self.act()
        self.work()
        last = TranscriptLine.objects.latest("number")
        self.assertEqual(self.view(line=last.pk)["page"], 2)
        self.assertEqual(self.view()["next_ms"], 1200)
        self.assertEqual(self.view(at=1199)["page"], 1)
        self.assertEqual(self.view(at=1200)["page"], 2)
        self.assertEqual(self.view(page=3)["lines"][-1]["id"], last.pk)
        for write in (lambda: TranscriptLine.objects.update(text="changed"), lambda: TranscriptLine.objects.all().delete(),
                      lambda: Transcription.objects.update(language="ko")):
            with self.assertRaises(DatabaseError), transaction.atomic():
                write()
        self.upload()
        self.assertEqual(self.client.get(self.path, {"line": last.pk}).status_code, 404)
        self.assertEqual(self.client.get(self.path, {"reading": last.transcription_id}).status_code, 404)
        self.client.force_login(get_user_model().objects.create_user(username="other"))
        self.assertEqual(self.client.get(self.path).status_code, 404)
        self.assertEqual(self.act().status_code, 404)

    def test_overlong_recording_is_rejected_before_inference(self):
        self.upload(sound(2))
        self.act()
        with patch.object(transcription, "MAX_MOMENT", 1000):
            self.work()
        row = self.view()["readings"][0]
        self.assertEqual((row["state"], row["line_count"]), ("failed", 0))
        self.assertIn("48 hours", row["error"])
        self.engine.assert_not_called()

    def test_silence_invalid_media_and_other_files(self):
        self.upload()
        self.engine.return_value = speech_engine.Result("en")
        self.act()
        self.work()
        self.assertEqual((self.view()["readings"][0]["state"], self.view()["total"]), ("done", 0))
        self.upload(b"#EXTM3U\n#EXT-X-TARGETDURATION:2\n#EXTINF:1,\nmissing.wav\n#EXT-X-ENDLIST", "list.mp4")
        self.act()
        self.work()
        self.assertEqual(self.view()["readings"][0]["state"], "failed")
        self.assertEqual(self.engine.call_count, 1)
        self.upload(b"not audio", "paper.txt")
        self.assertEqual(self.act().status_code, 404)

    def test_trash_restore_and_erase_only_the_matching_reading(self):
        self.upload()
        self.act()
        self.work()
        from .models import LineReview
        LineReview.objects.create(line=TranscriptLine.objects.first(), speaker="Dispatcher")
        first, path = self.item, self.path
        trash = f"/api/trash/original/{self.source.pk}"
        self.client.post(first + "/trash")
        self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.client.get(trash).json()["removed"]["transcripts"], 1)
        self.client.post(trash + "/restore")
        self.assertEqual(len(self.view()["lines"]), 2)
        self.upload()
        self.act()
        self.work()
        self.client.post(first + "/trash")
        self.assertEqual(self.client.delete(trash).status_code, 200)
        self.assertEqual(len(self.view()["lines"]), 2)
        self.assertEqual(TranscriptLine.objects.count(), 2)
        self.assertFalse(LineReview.objects.exists())
        self.act(language="en")
        self.client.post(self.url + "/trash")
        self.work()
        self.assertEqual(self.client.get(self.path).status_code, 404)
        self.assertEqual(self.client.delete(f"/api/trash/investigation/{self.inv.pk}").status_code, 200)
        self.assertFalse(TranscriptLine.objects.exists() or TranscriptionJob.objects.exists())
