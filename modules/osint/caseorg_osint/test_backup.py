from io import BytesIO, StringIO
import json
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase

from caseorg_core.workspaces.models import Matter

from . import backup_archive
from .backup_archive import BackupError
from .documents.scope import original_path
from .models import Investigation

DUMP = b"PGDMP synthetic database copy"


class BackupArchiveTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.vault = Path(folder.name)
        self.enterContext(self.settings(OSINT_VAULT_DIR=self.vault))
        self.owner = get_user_model().objects.create_user(username="keeper")
        self.inv = Investigation.objects.create(owner=self.owner, matter=Matter.objects.create(), title="Ferry")
        self.client.force_login(self.owner)
        self.paths = [self.preserve(data) for data in (b"First notice", b"Second notice")]

    def preserve(self, data):
        row = self.client.post(f"/api/investigations/{self.inv.pk}/originals", {
            "request_id": str(uuid4()), "file": SimpleUploadedFile("notice.txt", data)}).json()
        return original_path(self.inv.matter_id, row["sha256"])

    def backup(self):
        out = BytesIO()
        self.missing = backup_archive.write(BytesIO(DUMP), out)
        return out.getvalue()

    def rebuilt(self, change):
        """Repack a backup after changing its members."""
        members = []
        with tarfile.open(fileobj=BytesIO(self.backup())) as archive:
            members = [(m.name, archive.extractfile(m).read()) for m in archive]
        out = BytesIO()
        with tarfile.open(fileobj=out, mode="w") as archive:
            for name, data in change(members):
                entry = tarfile.TarInfo(name)
                entry.size = len(data)
                archive.addfile(entry, BytesIO(data))
        return BytesIO(out.getvalue())

    def test_round_trip_into_an_empty_vault(self):
        data = self.backup()
        self.assertEqual(self.missing, [])
        with TemporaryDirectory() as empty, self.settings(OSINT_VAULT_DIR=Path(empty)):
            copy = BytesIO()
            manifest = backup_archive.read(BytesIO(data), on_original=backup_archive.restore_original, dump_to=copy)
            self.assertEqual(copy.getvalue(), DUMP)
            self.assertEqual((manifest["investigations"], len(manifest["originals"])), (1, 2))
            self.assertEqual(backup_archive.unverified(), [])
            restored = original_path(self.inv.matter_id, self.paths[0].name)
            self.assertEqual(restored.read_bytes(), b"First notice")
            self.assertEqual(restored.stat().st_mode & 0o777, 0o444)

    def test_missing_original_is_reported_and_restored_without_losing_the_damaged_copy(self):
        good = self.backup()
        self.paths[0].chmod(0o644)
        self.paths[0].write_bytes(b"First n0tice")
        self.assertEqual(len(backup_archive.unverified()), 1)
        partial = self.backup()
        self.assertEqual([row[1] for row in self.missing], [self.paths[0].name])
        self.assertEqual(len(backup_archive.read(BytesIO(partial))["originals"]), 1)
        backup_archive.read(BytesIO(good), on_original=backup_archive.restore_original)
        self.assertEqual(self.paths[0].read_bytes(), b"First notice")
        aside, = self.paths[0].parent.glob("*.damaged-*")
        self.assertEqual(aside.read_bytes(), b"First n0tice")

    def test_damaged_foreign_newer_and_incomplete_backups_are_refused(self):
        def manifest(**changes):
            return lambda members: [(members[0][0], json.dumps({**json.loads(members[0][1]), **changes}).encode()),
                                    *members[1:]]

        whole = self.backup()
        cases = {
            "different product": self.rebuilt(manifest(product="legal")),
            "newer version": self.rebuilt(manifest(migrations=["osint.9999_future"])),
            "database copy": self.rebuilt(lambda m: [m[0], (m[1][0], b"PGDMP changed"), *m[2:]]),
            "preserved file": self.rebuilt(lambda m: [*m[:2], (m[2][0], b"x" * len(m[2][1])), m[3]]),
            "unexpected item": self.rebuilt(lambda m: [*m, ("vault/../../escape", b"no")]),
            "backup is incomplete": self.rebuilt(lambda m: m[:-1]),
            "incomplete": BytesIO(whole[:len(whole) // 2]),
        }
        for reason, source in cases.items():
            with self.subTest(reason=reason), self.assertRaisesRegex(BackupError, reason):
                backup_archive.read(source)
        with self.assertRaises(BackupError):
            backup_archive.read(BytesIO(b"not an archive"))
        with self.assertRaisesRegex(BackupError, "No backup was made"):
            backup_archive.write(BytesIO(b""), BytesIO())


class PasswordTests(TestCase):
    old, new = "synthetic-first-notebook", "synthetic-second-notebook"

    def setUp(self):
        self.owner = get_user_model().objects.create_user(username="keeper", password=self.old)

    def signed_in(self):
        browser = Client()
        self.assertTrue(browser.login(username="keeper", password=self.old))
        return browser

    def test_change_keeps_this_session_and_ends_others(self):
        here, elsewhere = self.signed_in(), self.signed_in()

        def change(browser, current, password):
            return browser.post("/api/auth/password", {"current_password": current, "new_password": password},
                                content_type="application/json").status_code

        self.assertEqual(change(Client(), self.old, self.new), 403)
        self.assertEqual(change(here, "wrong", self.new), 400)
        self.assertEqual(change(here, self.old, "short"), 400)
        self.assertEqual(change(here, self.old, self.new), 200)
        self.assertEqual(here.get("/api/investigations").status_code, 200)
        self.assertEqual(elsewhere.get("/api/investigations").status_code, 403)
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.check_password(self.new))

    def test_local_recovery(self):
        browser = self.signed_in()

        def reset(password):
            out = StringIO()
            with patch("sys.stdin", StringIO(password + "\n")):
                call_command("reset_owner_password", stdout=out)
            return out.getvalue()

        with self.assertRaisesMessage(CommandError, "too short"):
            reset("short")
        self.assertIn("Sign in as keeper", reset(self.new))
        self.assertEqual(browser.get("/api/investigations").status_code, 403)
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.check_password(self.new))
        get_user_model().objects.all().delete()
        with self.assertRaisesMessage(CommandError, "no OSINT account"):
            reset(self.new)


class SealedArchiveTests(TestCase):
    def test_multiple_frames_wrong_password_and_truncation(self):
        from cryptography.exceptions import InvalidTag
        from .sealed_archive import BLOCK, seal, unseal

        data = b"private" * (BLOCK // 7 + 5)
        password = b"synthetic backup password"
        stream = BytesIO()
        seal(BytesIO(data), stream, password)
        encrypted = stream.getvalue()
        self.assertNotIn(data[:32], encrypted)
        restored = BytesIO()
        unseal(BytesIO(encrypted), restored, password)
        self.assertEqual(restored.getvalue(), data)
        for content, secret in [(encrypted, b"wrong password"), (encrypted[:-20], password),
                                (encrypted + b"x", password), (encrypted[:-1] + bytes([encrypted[-1] ^ 1]), password)]:
            with self.assertRaises((InvalidTag, ValueError)):
                unseal(BytesIO(content), BytesIO(), secret)
