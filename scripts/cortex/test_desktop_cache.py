from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import desktop_cache as cache


class RetentionTests(unittest.TestCase):
    def test_only_idle_known_caches_expire(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(cache, 'AGE', Path(tmp).resolve()):
            calls = []
            def fake(*args):
                calls.append(args)
                if args[:2] == ('volume','ls'):
                    return 'cortex-desktop-windows\ncortex-desktop-linux-amd64\nother-data'
                if args[:2] == ('image','ls'):
                    return 'cortex-desktop-windows:build\nother-image:latest'
                if args[0] == 'ps':
                    return 'stopped' if args[-1].endswith('amd64') else ''
                if 'inspect' in args:
                    return 'local map[]' if 'Driver' in args[-2] else 'id'
                return ''
            with patch.object(cache, 'docker', fake):
                cache.rotate(0)
                for p in cache.AGE.iterdir():
                    os.utime(p,(100,100))
                cache.rotate(100+13*86400)
                self.assertFalse(any('rm' in c for c in calls))
                cache.rotate(100+14*86400)
                self.assertEqual([c[-1] for c in calls if 'rm' in c],
                                 ['cortex-desktop-windows','cortex-desktop-windows:build'])

    def test_nas_keeps_current_snapshot_in_use_and_staged_tags(self):
        code = Path(__file__).with_name('nas.sh').read_text().split("<<'IMAGE_RETENTION'",1)[1]
        code = code.split('\n',1)[1].split('\nIMAGE_RETENTION')[0]
        def env(p):
            c = {'one':'b','two':'c'}.get(p.parent.name,'a')
            return f'SERVER_IMAGE=cortex-case/server:{c*12}\nWEB_IMAGE=cortex-case/web:{c*12}'
        def run(args, **kwargs):
            if args[0] == 'zfs':
                return 'site@one\nsite@two'
            if args[1:3] == ('image','ls'):
                return '\n'.join(f'cortex-case/{r}:{c*12}' for c in 'abcdef' for r in ['server','web'])
            if 'inspect' in args:
                c = args[-1][-1]
                return 'id '+dict(d='1',e='1',f='3').get(c,'2')+' '+c*40
            if args[1]=='ps':
                return 'container' if args[-1].endswith('e') else ''
            removed.append(args[-1])
            return ''
        removed = []
        with patch.object(sys,'argv',['-', 'site','apply']), patch.object(Path,'is_file',return_value=True), \
                patch.object(Path,'is_symlink',return_value=False), patch.object(Path,'read_text',env), \
                patch.object(subprocess,'check_output',run):
            exec(code,{})
        self.assertEqual(removed,['cortex-case/server:'+'d'*12,'cortex-case/web:'+'d'*12])
