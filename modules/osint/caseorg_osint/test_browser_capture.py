import base64
import hashlib
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from PIL import Image

from caseorg_core.workspaces.models import Matter

from .models import Acquisition, Investigation


class BrowserCaptureTests(TestCase):
    def setUp(self):
        self.enterContext(self.settings(OSINT_VAULT_DIR=Path(self.enterContext(TemporaryDirectory()))))
        owner = get_user_model().objects.create_user(username="synthetic-reader")
        self.client.force_login(owner)
        investigation = Investigation.objects.create(owner=owner, matter=Matter.objects.create(), title="Synthetic notice")
        self.base = f"/api/investigations/{investigation.pk}"
        pixels = BytesIO()
        Image.new("RGB", (3, 2), color="white").save(pixels, format="PNG")
        self.png = pixels.getvalue()
        self.packet = {"format": "kestrel-osint-browser-capture", "version": 1, "title": "Road closure",
                       "url": "https://example.test/notice", "captured_at": "2026-12-26T10:12:00Z",
                       "html": '<html><body><p>Bridge closes on Friday.</p><img src="https://example.test/map.png"></body></html>',
                       "screenshot": base64.b64encode(self.png).decode(), "limitations": ["Map was unloaded."]}

    def upload(self, path="", **fields):
        data = json.dumps(self.packet).encode()
        return self.client.post(self.base + "/browser-captures" + path, {
            "file": SimpleUploadedFile("notice.osintcapture", data), **fields,
        })

    def test_watch_pins_only_changes_and_stops_on_revocation(self):
        from unittest.mock import patch
        from . import page_watch

        pk = self.upload(preview_sha256=self.upload("/preview").json()["sha256"], request_id=str(uuid4())).json()["id"]
        url = self.base + "/watches"
        def action(action, **fields):
            return self.client.post(f"{url}/{pk}", {"action": action, **fields}, content_type="application/json")

        self.assertEqual(action("enable").status_code, 200)
        row = page_watch.PageWatch.objects.get()
        with patch.object(page_watch, "enqueue") as queued:
            page_watch.dispatch()
            queued.assert_called_once_with(row.pk)
        with patch.object(page_watch.public_page, "fetch", return_value=b"<p>Now Monday</p>") as fetch:
            page_watch.check(row.pk)
            entry = self.client.get(url).json()[0]
            self.assertTrue(entry["changed"])
            self.assertEqual(Acquisition.objects.count(), 2)
            self.assertFalse(Acquisition.objects.get(pk=entry["latest"]).report_allowed)
            self.assertEqual(action("review", latest=pk).status_code, 409)
            action("review", latest=entry["latest"])
            action("check")
            page_watch.check(row.pk)
            self.assertFalse(self.client.get(url).json()[0]["changed"])
            self.assertEqual(Acquisition.objects.count(), 2)
            action("check")
            def pause_mid_check(url):
                action("pause")
                return b"<p>Another change</p>"
            fetch.side_effect = pause_mid_check
            page_watch.check(row.pk)
            self.assertEqual(Acquisition.objects.count(), 2)
            action("enable")
            self.client.patch(f"{self.base}/originals/{pk}", {"read_allowed": False}, content_type="application/json")
            page_watch.check(row.pk)
            self.assertEqual(fetch.call_count, 3)
            self.assertEqual(self.client.get(url).json(), [])

    def test_watch_needs_new_consent_after_restore_or_closure(self):
        from django.core.management import call_command
        from .models import PageWatch

        pk = self.upload(preview_sha256=self.upload("/preview").json()["sha256"], request_id=str(uuid4())).json()["id"]
        url = f"{self.base}/watches/{pk}"
        def start():
            return self.client.post(url, {"action": "enable"}, content_type="application/json")

        self.assertEqual(start().status_code, 200)
        call_command("workspace_backup", "after-restore")
        self.assertFalse(PageWatch.objects.get().active)
        self.assertEqual(start().status_code, 200)
        self.client.patch(self.base, {"status": "closed"}, content_type="application/json")
        self.assertFalse(PageWatch.objects.get().active)
        self.assertEqual(start().status_code, 400)

    def test_watch_accepts_complete_html_and_rejects_redirects_and_truncation(self):
        from http.client import HTTPResponse
        from unittest.mock import Mock, patch
        from . import public_page

        with patch.object(public_page, "PublicPage") as connection:
            for status, length in ((200, 4), (302, 4), (200, 5)):
                socket = Mock()
                socket.makefile.return_value = BytesIO(
                    f"HTTP/1.1 {status} Test\r\nContent-Type: text/html\r\nContent-Length: {length}\r\n\r\ntest".encode())
                response = HTTPResponse(socket)
                response.begin()
                connection.return_value.getresponse.return_value = response
                if status == 200 and length == 4:
                    self.assertEqual(public_page.fetch("https://example.test/news"), b"test")
                else:
                    with self.assertRaises(ValueError):
                        public_page.fetch("https://example.test/news")

    def test_watch_does_not_connect_to_private_hosts(self):
        from unittest.mock import patch
        from .public_page import address, fetch

        for invalid in ("http://example.test", "https://user@example.test", "https://example.test/?key=123"):
            with self.assertRaises(ValueError):
                address(invalid)
        with patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("127.0.0.1", 443))]), patch("socket.socket") as connect:
            with self.assertRaises(ValueError):
                fetch("https://example.test/")
            connect.assert_not_called()

    def test_one_receipt_preserves_snapshot_and_viewport_under_the_same_grant(self):
        preview = self.upload("/preview").json()
        self.assertFalse(Acquisition.objects.exists())
        self.assertIn("Bridge closes", preview["excerpt"])
        request = {"preview_sha256": preview["sha256"], "request_id": str(uuid4())}
        receipt = self.upload(**request)
        self.assertEqual(receipt.status_code, 201, receipt.content)
        self.assertEqual(receipt.json()["kind"], "browser")
        self.assertEqual(self.upload(**request).status_code, 200)
        original = self.base + f"/originals/{receipt.json()['id']}"
        detail = self.client.get(original + "/browser-capture").json()
        self.assertEqual(detail["html_sha256"], hashlib.sha256(self.packet["html"].encode()).hexdigest())
        html = self.client.get(detail["html_url"])
        self.assertEqual(html.content, self.packet["html"].encode())
        self.assertTrue(html["Content-Disposition"].startswith("attachment"))
        replay = self.client.get(detail["replay_url"])
        self.assertContains(replay, "<p>Bridge closes on Friday.</p>")
        self.assertNotContains(replay, "map.png")
        self.assertEqual(self.client.get(detail["screenshot_url"]).content, self.png)
        self.assertEqual(b"".join(self.client.get(original + "/file").streaming_content), json.dumps(self.packet).encode())
        anchor = self.client.post(original + "/anchors", {"kind": "text", "page": 1, "start": 0, "end": 6},
                                  content_type="application/json")
        self.assertEqual(anchor.json()["quote"], "Bridge")
        self.client.patch(original, {"read_allowed": False}, content_type="application/json")
        for url in (detail["html_url"], detail["replay_url"], detail["screenshot_url"], original + "/browser-capture"):
            self.assertEqual(self.client.get(url).status_code, 404)

    def test_incomplete_capture_needs_a_fresh_preview_and_invalid_images_are_rejected(self):
        self.packet["screenshot"] = None
        preview = self.upload("/preview").json()
        self.assertFalse(preview["has_screenshot"])
        self.assertIn("No viewport screenshot is included.", preview["limitations"])
        self.packet["html"] = "<p>Corrected notice.</p>"
        response = self.upload(request_id=str(uuid4()), preview_sha256=preview["sha256"])
        self.assertEqual(response.status_code, 409)
        self.packet["screenshot"] = base64.b64encode(b"not a PNG").decode()
        self.assertEqual(self.upload("/preview").status_code, 400)
        self.assertFalse(Acquisition.objects.exists())
