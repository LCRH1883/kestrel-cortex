import json
import tempfile
import unittest
from pathlib import Path

from release_manifest import generate


class ManifestTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "manifest"
        self.folder = self.root / "desktop-darwin-aarch64"
        self.folder.mkdir()
        self.file = self.folder / "Example App.app.tar.gz"
        self.signature = self.folder / (self.file.name + ".sig")

    def publish(self, repo="example/project"):
        generate(self.root, self.out, version="1.2.3", repo=repo, release=True,
                 endpoints=["https://github.com/example/project/releases/latest/download/stable.json"])

    def test_manifest_targets_the_release(self):
        self.file.write_bytes(b"sample")
        self.signature.write_text("signature")
        self.publish()
        data = json.loads((self.out / "stable.json").read_text())
        self.assertEqual(data["platforms"]["darwin-aarch64"], {
            "signature": "signature",
            "url": "https://github.com/example/project/releases/download/legal%2Fv1.2.3/Example%20App.app.tar.gz",
        })
        self.assertIn(self.file.name, (self.out / "SHA256SUMS.txt").read_text())

    def test_offline_build_still_checks_publication_repository(self):
        self.file.write_bytes(b"sample")
        self.signature.write_text("signature")
        with self.assertRaisesRegex(ValueError, "repository"):
            generate(self.root, self.out, version="1.2.3", repo="example/other", release=True, endpoints=[])
        generate(self.root, self.out, version="1.2.3", repo="lcrh1883/kestrel-cortex", release=True, endpoints=[])
        self.assertTrue((self.out / "stable.json").is_file())

    def test_rejects_wrong_channel_missing_files_or_unsigned_update(self):
        with self.assertRaisesRegex(ValueError, "repository"):
            self.publish(repo="example/other")
        with self.assertRaisesRegex(ValueError, "signed"):
            self.publish()
        self.signature.write_text("signature")
        with self.assertRaisesRegex(ValueError, "artifact"):
            self.publish()
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
