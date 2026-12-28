"""Synthetic paired updater retention tests. No live Docker or ZFS calls."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import update


class BackupRetention(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def test_mac_preserves_unique_files(self):
        folders = []
        for day in range(1, 5):
            p = self.root / 'backups' / f'before-update-2026010{day}T120000Z'
            (p / 'vault').mkdir(parents=True)
            (p / 'desktop.dump').write_bytes(b'dump')
            folders.append(p)
        (folders[0] / 'vault/unique').write_bytes(b'only copy')
        with patch.object(update, 'DATA', self.root), patch.object(update, 'run') as run:
            update.retain_desktop_backups(folders[-1])
        self.assertEqual(run.call_count, 2)
        self.assertEqual([p.exists() for p in folders], [True, False, True, True])

    def test_nas_rotates_complete_sets_only_after_checks(self):
        script = Path(__file__).with_name('nas.sh').read_text().split("<<'RETENTION'",1)[1]
        body = script.split('\n',1)[1].split('\nRETENTION\n')[0]
        body = body.replace("Path('/mnt')", "Path(" + repr(str(self.root)) + ")")
        folder = self.root / 'pool/data/backups'
        folder.mkdir(parents=True)
        dumps = [folder / f'cortex-2026010{i}T120000Z-ABCDEF.dump' for i in range(1,4)]
        special = folder / 'preflight.dump'
        for p in [*dumps, special]:
            p.write_bytes(b'dump')
        tags = [f'pre-update-2026010{i}T120000Z-abcdef123456' for i in range(1,4)]
        datasets = ['pool/config','pool/data'] + ['pool/data/'+x for x in ('vault','backups','imports','postgres')]
        rows = [ds+'@'+tag+'\t0\t-' for ds in datasets for tag in tags]
        args = ['-', 'pool/data', 'pool/config', str(dumps[-1]), tags[-1]]
        with patch.object(sys, 'argv', args), patch.object(subprocess, 'run') as run, \
                patch.object(subprocess, 'check_output') as ls:
            ls.return_value = '\n'.join(rows[:-1])
            with self.assertRaises(SystemExit):
                exec(body, {})
            self.assertTrue(dumps[0].exists())
            ls.return_value = '\n'.join(rows)
            run.side_effect = subprocess.CalledProcessError(1, 'pg_restore')
            with self.assertRaises(subprocess.CalledProcessError):
                exec(body, {})
            self.assertTrue(dumps[0].exists())
            run.side_effect = None
            exec(body, {})
            deleted = [c.args[0][-1] for c in run.call_args_list if c.args[0][:2] == ['zfs','destroy'] and '-n' not in c.args[0]]
            self.assertEqual(sorted(deleted), sorted(ds+'@'+tags[0] for ds in datasets))
        self.assertFalse(dumps[0].exists())
        self.assertTrue(all(p.exists() for p in [special,*dumps[1:]]))
