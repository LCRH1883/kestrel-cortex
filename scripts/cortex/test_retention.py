"""Exercise release retention with temporary signed packages and a fake Docker CLI."""
from pathlib import Path
import plistlib
import tempfile
import unittest
from unittest.mock import patch

import package
import retention


class LocalRetention(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.keys = Path(tmp.name)
        package.keypair(cls.keys)
        cls.key = cls.keys / 'publisher.pem'

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / 'dist/cortex'
        self.out.mkdir(parents=True)
        self.installed = self.root / 'Info.plist'
        replacements = patch.multiple(retention, OUTPUT=self.out, INSTALLED=self.installed,
                                      docker_desktop=lambda: None)
        replacements.start()
        self.addCleanup(replacements.stop)

    def build(self, minor, flat=False):
        v = f'0.{minor}.0'
        revision = f'{minor:02x}' * 20
        folder = self.out if flat else self.out / f'{v}-{revision[:8]}'
        if not flat:
            kit = folder / 'Server Updater'
            kit.mkdir(parents=True)
            for name in retention.KIT:
                (kit / name).write_bytes(self.key.read_bytes() if name == 'publisher.pem' else b'kit')
            (folder / 'Open Server Updater.command').write_bytes(b'launcher')
        archive = folder / f'CORTEX-CASE-{v}.app.tar.gz'
        archive.write_bytes(b'app')
        (folder / f'{archive.name}.sig').write_bytes(b'sig')
        (folder / f'CORTEX-CASE-{v}.cortexmac').write_bytes(b'appsig' + (3).to_bytes(4, 'big'))
        (folder / f'Cortex-Case-{v}-arm64.dmg').write_bytes(b'dmg')
        package.pack(archive, folder / f'Cortex-Case-{v}-linux-amd64.cortex',
                     self.keys / 'signing.pem', v, revision, 'sha256:' + '1'*64, 'sha256:' + '2'*64)
        return folder

    def test_preview_and_repeat_cleanup_use_numeric_versions_across_layouts(self):
        old = self.build(9)
        self.build(8, flat=True)
        previous = self.build(10)
        self.build(11, flat=True)
        backup = self.out / 'backup.zip'
        backup.write_bytes(b'keep')
        retention.cleanup(self.key)
        self.assertTrue(old.exists())
        self.assertEqual(len(list(retention.releases(self.key))), 4)
        for _ in range(2):
            retention.cleanup(self.key, apply=True)
        self.assertFalse(old.exists())
        self.assertFalse(list(self.out.glob('*0.8.0*')))
        self.assertTrue(previous.exists())
        self.assertEqual(backup.read_bytes(), b'keep')
        self.assertEqual(sorted(r.version for r in retention.releases(self.key)), ['0.10.0', '0.11.0'])

    def test_automatic_only_after_head_pair_in_managed_output(self):
        old = self.build(8)
        self.build(9)
        new = self.build(10)
        with patch.object(retention, 'command', return_value='0a' * 20):
            for path in (self.root / 'custom', old):
                retention.cleanup(self.key, True, path)
                self.assertTrue(old.exists())
            dmg = next(new.glob('*.dmg'))
            dmg.unlink()
            retention.cleanup(self.key, True, new)
            self.assertTrue(old.exists())
            dmg.write_bytes(b'dmg')
            archive = next(new.glob('*.tar.gz'))
            archive.write_bytes(b'bad')
            retention.cleanup(self.key, True, new)
            self.assertTrue(old.exists())
            archive.write_bytes(b'app')
            retention.cleanup(self.key, True, new)
            self.assertFalse(old.exists())

    def test_installed_extra_files_and_symlinks_are_preserved(self):
        self.installed.write_bytes(plistlib.dumps({'CFBundleShortVersionString': '0.7.0'}))
        installed = self.build(7)
        extra = self.build(8)
        (extra / 'Server Updater/backup').write_bytes(b'keep')
        linked = self.build(9)
        dmg = next(linked.glob('*.dmg'))
        dmg.unlink()
        dmg.symlink_to(self.installed)
        self.build(10)
        self.build(11)
        retention.cleanup(self.key, True)
        for path in (installed, extra, linked):
            self.assertEqual(len(list(path.iterdir())), 7)
        self.assertTrue(dmg.is_symlink())

    def test_duplicate_and_corrupt_packages_fail_closed(self):
        old = self.build(7)
        self.build(8)
        new = self.build(9)
        self.build(9, flat=True)
        retention.cleanup(self.key, True)
        self.assertTrue(old.exists())
        next(new.glob('*.cortex')).write_bytes(b'invalid')
        with self.assertRaises(ValueError):
            retention.cleanup(self.key, True)
        self.assertTrue(old.exists())

    def test_remote_docker_is_ignored(self):
        with patch.dict('os.environ', DOCKER_HOST='ssh://example.invalid'), \
                patch.object(retention.sys, 'platform', 'darwin'), patch.object(retention, 'command') as cli:
            self.assertIsNone(retention.docker_desktop())
            cli.assert_not_called()

    @patch('retention.subprocess.run')
    def test_only_unused_older_release_tags_from_this_history(self, run):
        run.return_value.returncode = 0
        previous = retention.Release('0.10.0', 'a'*40, self.out, [])
        server, web = package.refs('b'*40)
        installed, current, wrong = [package.refs(c*40)[0] for c in 'cad']

        def cli(*args):
            if args[1:3] == ('image', 'ls'):
                return '\n'.join([server, web, current, installed, wrong, 'other/web:latest'])
            if args[1:3] == ('image', 'inspect'):
                return 'e'*40 if args[3] == wrong else args[3][-1]*40
            if args[1] == 'show':
                return {'a': '0.10.0', 'b': '0.8.0', 'c': '0.7.0'}[args[2][0]]
            if args[1] == 'ps':
                self.assertIn('-aq', args)
                return 'stopped' if args[-1] == 'ancestor=' + web else ''
            self.fail(args)

        with patch.object(retention, 'command', cli):
            self.assertEqual(list(retention.old_images(('docker',), previous, '0.7.0')), [server])
            run.return_value.returncode = 1
            self.assertFalse(list(retention.old_images(('docker',), previous, None)))
