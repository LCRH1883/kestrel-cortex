"""Offline package and loopback installer tests. No real site, Docker, or publisher keys."""

import base64
from contextlib import closing
import hashlib
from http.client import HTTPConnection
import io
import json
from pathlib import Path
import re
import secrets
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import installer
import package

PAYLOAD = b"synthetic image archive"
REVISION = "a" * 40
SERVER = "sha256:" + "1" * 64
WEB = "sha256:" + "2" * 64


class SyntheticSite:
    host = "synthetic.invalid"
    current = "0.9.99"
    revision = "b" * 40
    fail_install = False

    def __init__(self):
        self.checks = 0
        self.transfers = []

    def status(self):
        self.checks += 1
        return self.current, self.revision, "c" * 64, SERVER, WEB

    def install(self, stream, meta, before, progress):
        self.transfers.append((stream.read(), meta["revision"], before[0]))
        progress("Backup checked")
        if self.fail_install:
            progress("NAS diagnostics /mnt/synthetic/logs")
            raise installer.SiteError("Synthetic deployment stopped.")


class OfflineUpdate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = root = Path(tmp.name)
        package.keypair(root)
        cls.publisher = root / "publisher.pem"
        archive = root / "images"
        archive.write_bytes(PAYLOAD)
        output = root / "test.cortex"
        package.pack(archive, output, root / "signing.pem", "0.10.0", REVISION, SERVER, WEB)
        cls.signed = output.read_bytes()

    def test_only_verified_payload_is_left_for_image_transfer(self):
        stream = io.BytesIO(self.signed)
        meta = package.verify(stream, self.publisher)
        self.assertEqual(stream.read(), PAYLOAD)
        self.assertEqual((meta["version"], meta["revision"]), ("0.10.0", REVISION))
        self.assertEqual((meta["server"], meta["web"]), (SERVER, WEB))
        self.assertEqual(package.refs(REVISION), ["cortex-case/server:aaaaaaaaaaaa", "cortex-case/web:aaaaaaaaaaaa"])

    def test_key_cannot_be_replaced_or_supplied_by_another_publisher(self):
        with self.assertRaises(ValueError):
            package.keypair(self.root)
        other = self.root / "unrelated"
        package.keypair(other)
        with self.assertRaisesRegex(ValueError, "Signature"):
            package.verify(io.BytesIO(self.signed), other / "publisher.pem")

    def test_damaged_package_and_signed_metadata_changes_are_rejected(self):
        for damaged in (
            PAYLOAD,
            package.MAGIC + b"\x00\x01",
            self.signed.replace(REVISION.encode(), b"c" * 40),
            self.signed.replace(b"0.10.0", b"9.99.9"),
            self.signed[:-1],
            self.signed + b"extra",
            self.signed[:-1] + b"x",
        ):
            with self.subTest(length=len(damaged)), self.assertRaises(ValueError):
                package.verify(io.BytesIO(damaged), self.publisher)

    def test_metadata_restricts_platform_version_digests_and_archive_size(self):
        meta = package.verify(io.BytesIO(self.signed), self.publisher)
        for fields in (
            {"platform": "linux/arm64"}, {"product": "other"}, {"revision": "x" * 40},
            {"server": "latest"}, {"web": "sha256:" + "1" * 63}, {"bytes": True},
            {"bytes": 0}, {"bytes": package.LIMIT + 1}, {"version": "0.10.0-rc"},
            {"version": "0.010.0"}, {"extra": "unexpected"},
        ):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                package.validate({**meta, **fields})

    def test_site_change_after_review_stops_before_transfer(self):
        site = installer.Site({"host": SyntheticSite.host, "config_dir": "/mnt/example/config"})
        before = SyntheticSite().status()
        changed_pairing = (*before[:2], "d" * 64, *before[3:])
        with patch.object(site, "status", return_value=changed_pairing), patch.object(installer, "subprocess") as child:
            with self.assertRaisesRegex(installer.SiteError, "changed"):
                site.install(io.BytesIO(PAYLOAD), {}, before, lambda _: None)
            self.assertFalse(child.mock_calls)

    def start_server(self):
        self.site = SyntheticSite()
        self.job = installer.Job(self.site, self.publisher)
        self.token = secrets.token_urlsafe(32)
        server = installer.serve(self.job, self.token)
        self.address = server.server_address
        self.assertEqual(self.address[0], "127.0.0.1")
        self.origin = "http://127.0.0.1:" + str(server.server_port)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        self.addCleanup(self.close_job)
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.shutdown)

    def close_job(self):
        self.wait_for_job()
        if self.job.file:
            self.job.file.close()

    def wait_for_job(self):
        deadline = time.monotonic() + 10
        while self.job.snapshot()["phase"] in installer.BUSY:
            if time.monotonic() > deadline:
                self.fail("Local installer did not finish")
            time.sleep(0.01)

    def request(self, path, body=None, expected=200, **headers):
        defaults = {"Origin": self.origin, "X-Cortex-Session": self.token}
        if isinstance(body, dict):
            body = json.dumps(body).encode()
            defaults["Content-Type"] = "application/json"
        elif body is not None:
            defaults["Content-Type"] = "application/octet-stream"
        with closing(HTTPConnection(*self.address, timeout=5)) as client:
            client.request("GET" if body is None else "POST", path, body, {**defaults, **headers})
            response = client.getresponse()
            payload = response.read()
            self.assertEqual(response.status, expected)
            if path == "/":
                return response.headers, payload
            return json.loads(payload)

    def finish(self, phase):
        self.wait_for_job()
        state = self.request("/api/status")
        self.assertEqual(state["phase"], phase, state["message"])
        return state

    def upload(self, phase="ready"):
        self.request("/api/upload", self.signed, 202)
        return self.finish(phase)

    def test_installer_page_and_session_boundaries(self):
        self.start_server()
        headers, page = self.request("/", **{"X-Cortex-Session": ""})
        self.assertFalse(self.token.encode() in page)
        self.assertEqual(headers["Cache-Control"], "no-store")
        script, = re.findall(b"<script>(.*?)</script>", page, re.S)
        digest = base64.b64encode(hashlib.sha256(script).digest()).decode()
        self.assertIn("script-src 'sha256-" + digest + "'", headers["Content-Security-Policy"])
        self.request("/api/status", expected=403, **{"X-Cortex-Session": ""})
        self.request("/api/upload", self.signed, 403, Origin="https://unrelated.invalid")
        self.request("/api/upload", self.signed, 403, Host="unrelated.invalid")
        self.request("/api/upload", self.signed, 403, **{"X-Cortex-Session": "invalid"})
        self.request("/api/install", {}, 403, **{"X-Cortex-Session": ""})
        self.request("/api/upload", {}, 415)
        self.request("/api/upload", b"", 413)
        self.request("/api/install", b"x" * 1025, 413)
        self.finish("idle")
        self.assertEqual(self.site.checks, 0)

    def test_corrupt_upload_is_replaceable_and_stale_confirmation_cannot_install(self):
        self.start_server()
        self.request("/api/upload", self.signed[:-1], 202)
        self.assertIsNone(self.finish("failed")["package_id"])
        self.assertEqual(self.site.checks, 0)
        first = self.upload()
        second = self.upload()
        self.assertEqual((second["current"], second["version"]), ("0.9.99", "0.10.0"))
        self.assertTrue(second["package_id"] and second["package_id"] != first["package_id"])
        for stale in ({}, {"package_id": first["package_id"]}):
            self.request("/api/install", stale, 409)
        self.finish("ready")
        self.assertFalse(self.site.transfers)
        confirm = {"package_id": second["package_id"]}
        self.request("/api/install", confirm, 202)
        self.assertEqual(self.finish("done")["current"], "0.10.0")
        self.request("/api/install", confirm, 409)
        self.request("/api/upload", self.signed, 409)
        self.assertEqual(self.site.transfers, [(PAYLOAD, REVISION, "0.9.99")])

    def test_same_version_downgrade_or_same_revision_cannot_be_confirmed(self):
        self.start_server()
        for current, revision in (("0.10.0", "b" * 40), ("0.10.1", "b" * 40), ("0.9.99", REVISION)):
            with self.subTest(current=current):
                self.site.current, self.site.revision = current, revision
                self.assertIsNone(self.upload("failed")["package_id"])
                self.request("/api/install", {"package_id": "invalid"}, 409)
        self.assertFalse(self.site.transfers)

    def test_failed_application_keeps_diagnostics_and_disallows_retries(self):
        self.start_server()
        self.site.fail_install = True
        confirm = {"package_id": self.upload()["package_id"]}
        self.request("/api/install", confirm, 202)
        failed = self.finish("failed")
        self.assertTrue(failed["install_started"])
        self.assertIsNone(failed["package_id"])
        self.assertEqual(failed["message"], "Synthetic deployment stopped.")
        self.assertIn("NAS diagnostics /mnt/synthetic/logs", failed["steps"])
        self.assertTrue(self.job.file.closed)
        self.request("/api/install", confirm, 409)
        self.request("/api/upload", self.signed, 409)
        self.assertEqual(self.finish("failed"), failed)
        self.assertEqual(len(self.site.transfers), 1)


if __name__ == "__main__":
    unittest.main()
