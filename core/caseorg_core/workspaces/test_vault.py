from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from . import vault


class WriteOnceTests(TestCase):
    def test_concurrent_publishers_reuse_the_verified_original(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            content = b"Synthetic original"
            staged = [vault.stage(BytesIO(content), root / "tmp", 80) for _ in range(2)]
            final = root / "blobs" / staged[0].sha256
            with ThreadPoolExecutor(max_workers=2) as pool:
                list(pool.map(lambda source: vault.publish(source, final, vault_root=root), staged))
            self.assertEqual(list((root / "tmp").iterdir()), [])
            self.assertEqual(final.stat().st_mode & 0o222, 0)
            with vault.open_verified(final, staged[0].sha256, len(content)) as stream:
                self.assertEqual(stream.read(), content)

    def test_damaged_original_is_never_replaced_and_failed_uploads_are_cleaned(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(vault.UploadTooLarge):
                vault.stage(BytesIO(b"oversize"), root / "tmp", 2)
            source = vault.stage(BytesIO(b"source"), root / "tmp", 10)
            path = root / source.sha256
            path.write_bytes(b"broken")
            with self.assertRaises(vault.IntegrityFailure):
                vault.publish(source, path, vault_root=root)
            self.assertEqual(path.read_bytes(), b"broken")
            self.assertEqual(list((root / "tmp").iterdir()), [])
