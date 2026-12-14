"""Only synthetic archives and fake deployments."""
import io
import unittest

import installer
import server_agent
import test_package


class UploadTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_package.OfflineUpdate.setUpClass()
        cls.addClassCleanup(test_package.OfflineUpdate.doClassCleanups)

    def setUp(self):
        self.site = test_package.SyntheticSite()
        self.job = server_agent.Upload(self.site, test_package.OfflineUpdate.publisher)
        self.job.start = lambda fn: fn()
        self.addCleanup(lambda: self.job.file and self.job.file.close())

    def request(self, action, actor="1", payload=b"", **fields):
        return self.job.dispatch(dict(actor=actor, action=action, **fields), io.BytesIO(payload))

    def test_order_owner_confirmation_and_replay(self):
        data = test_package.OfflineUpdate.signed
        token = self.request("begin", size=len(data))["token"]
        part = dict(token=token, length=10, payload=data[:10])
        for actor, offset in [("2", 0), ("1", 10)]:
            with self.assertRaises(installer.SiteError):
                self.request("chunk", actor, offset=offset, **part)
        self.request("chunk", offset=0, **part)
        self.request("chunk", offset=10, token=token, length=len(data)-10, payload=data[10:])
        self.assertFalse(self.site.transfers)
        package_id = self.request("status")["package_id"]
        self.assertTrue(package_id)
        self.assertIsNone(self.request("status", "2")["package_id"])
        for actor, pin in [("1", "stale"), ("2", package_id)]:
            with self.assertRaises(installer.SiteError):
                self.request("install", actor, package_id=pin)
        self.assertEqual(self.request("install", package_id=package_id)["phase"], "done")
        self.assertEqual(self.site.transfers[0][0], test_package.PAYLOAD)
        with self.assertRaises(installer.SiteError):
            self.request("install", package_id=package_id)

    def test_corrupt_upload_never_reaches_docker(self):
        token = self.request("begin", size=5)["token"]
        with self.assertRaises(ValueError):
            self.request("chunk", offset=0, token=token, length=5, payload=b"wrong")
        self.assertEqual(self.site.checks, 0)
        self.assertFalse(self.site.transfers)
