from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from caseorg_core.workspaces.models import Matter

from .documents import scope
from .models import Acquisition, Investigation

INNER = (b"From: Tern <tern@example.test>\r\nTo: Ada Reed <ada@example.test>\r\nSubject: Earlier\r\n"
         b"Date: Mon, 30 Nov 2026 08:00:00 +0000\r\nMIME-Version: 1.0\r\nContent-Type: text/plain\r\n\r\nUse berth 7.\r\n")
EMAIL = (b"From: Ada Reed <ada@example.test>\r\nTo: Records <records@example.test>\r\n"
         b"Date: Tue, 01 Dec 2026 09:30:00 +0900\r\nSubject: Notice\r\nMIME-Version: 1.0\r\n"
         b"Content-Type: multipart/mixed; boundary=b1\r\n\r\n"
         b"--b1\r\nContent-Type: text/plain\r\n\r\nSee attached.\r\n"
         b"--b1\r\nContent-Type: text/plain\r\nContent-Disposition: attachment; filename=\"../berths.txt\"\r\n"
         b"Content-Transfer-Encoding: base64\r\n\r\nQmVydGggNwo=\r\n"
         b"--b1\r\nContent-Type: application/octet-stream\r\nContent-Disposition: attachment\r\n\r\nraw\r\n"
         b"--b1\r\nContent-Type: message/rfc822\r\n\r\n" + INNER + b"--b1--\r\n")


class AttachmentTests(TestCase):
    def setUp(self):
        self.enterContext(self.settings(OSINT_VAULT_DIR=Path(self.enterContext(TemporaryDirectory()))))
        self.owner = get_user_model().objects.create_user(username="mail-reader")
        self.client.force_login(self.owner)
        self.inv = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Harbour")
        self.base = f"/api/investigations/{self.inv.pk}/originals"
        self.email = self.upload("notice.eml", EMAIL)
        self.url = f"{self.base}/{self.email}/attachments"

    def upload(self, name, data):
        return self.client.post(self.base, {"request_id": str(uuid4()), "file": SimpleUploadedFile(name, data)}).json()["id"]

    def keep(self, part, url=None):
        return self.client.post(url or self.url, {"part": part}, content_type="application/json")

    def test_attachments_become_linked_originals(self):
        # The line break before a boundary belongs to the boundary, not to the attached message.
        listed = self.client.get(self.url).json()["attachments"]
        self.assertEqual([(a["filename"], a["size"], a["saved"]) for a in listed], [
            ("../berths.txt", 8, None), ("attachment 2.bin", 3, None), ("attached message 3.eml", len(INNER) - 2, None)])
        saved = self.keep(listed[0]["part"])
        self.assertEqual(saved.status_code, 201, saved.content)
        saved = saved.json()
        self.assertEqual((saved["filename"], saved["attached_to"], saved["report_allowed"], saved["sha256"]),
                         ("berths.txt", self.email, False, sha256(b"Berth 7\n").hexdigest()))
        source = Acquisition.objects.get(pk=self.email)
        self.assertEqual(saved["origin_note"], f"Attachment 1 of the email “notice.eml” (SHA-256 {source.sha256}).")
        self.assertEqual(Acquisition.objects.get(pk=saved["id"]).captured_at, source.captured_at)
        self.assertEqual(self.client.get(f"{self.base}/{saved['id']}/pages/1").json()["text"], "Berth 7\n")
        with scope.verified_stream(Acquisition.objects.get(pk=saved["id"])) as stream:
            self.assertEqual(stream.read(), b"Berth 7\n")
        again = self.keep(listed[0]["part"])
        self.assertEqual((again.status_code, again.json()["id"]), (200, saved["id"]))
        self.assertEqual(self.client.get(self.url).json()["attachments"][0]["saved"], saved["id"])

        inner = self.keep(listed[2]["part"]).json()
        self.assertEqual((inner["filename"], inner["text_status"]), ("attached message 3.eml", "ready"))
        self.assertIn("Use berth 7.", self.client.get(f"{self.base}/{inner['id']}/pages/1").json()["text"])
        self.assertEqual(self.client.get(f"{self.base}/{inner['id']}/attachments").json()["attachments"], [])

    def test_refusals(self):
        part = self.client.get(self.url).json()["attachments"][0]["part"]
        self.assertEqual(self.keep("9.9").status_code, 404)
        self.assertEqual(self.keep("../1").status_code, 400)
        text = self.upload("plain.txt", b"Not an email")
        self.assertEqual(self.client.get(f"{self.base}/{text}/attachments").status_code, 404)
        damaged = self.upload("damaged.msg", b"Not Outlook")
        response = self.client.get(f"{self.base}/{damaged}/attachments")
        self.assertTrue(response.status_code == 400 or response.json()["unreadable"], response.content)
        saved = self.keep(part).json()["id"]
        self.client.post(f"{self.base}/{saved}/trash")
        self.assertIsNone(self.client.get(self.url).json()["attachments"][0]["saved"])
        refused = self.keep(part)
        self.assertEqual(refused.status_code, 409)
        self.assertIn("in the Trash", refused.json()["detail"])
        self.assertEqual(self.client.delete(f"/api/trash/original/{saved}").status_code, 200)
        self.assertEqual(self.keep(part).status_code, 201)
        self.client.force_login(get_user_model().objects.create_user(username="outsider"))
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.keep(part).status_code, 404)
