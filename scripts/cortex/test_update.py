import json
import tempfile
import unittest
from contextlib import ExitStack
from unittest.mock import patch
import update as u


class OperatorConfig(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = u.Path(tmp.name) / 'site.json'
        self.config = dict(host='nas.example.invalid', config_dir='/mnt/example/config',
                           public_url='https://case.example.invalid',
                           repository='https://git.example.invalid/org/project.git')
        settings = patch.multiple(u, SSH=[], BASE='', REPO='')
        settings.start()
        self.addCleanup(settings.stop)

    def test_no_fallback_to_a_private_site(self):
        with self.assertRaises(RuntimeError):
            u.configure(self.path)
        for key, value in [('repository', 'https://name:pass@git.example.invalid/o/p.git'),
                           ('public_url', 'http://case.example.invalid'),
                           ('config_dir', '/mnt/../config'), ('host', 'host; command')]:
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                self.path.write_text(json.dumps({**self.config, key: value}))
                u.configure(self.path)
        self.assertEqual((u.SSH, u.BASE, u.REPO), ([], '', ''))

    def test_pins_origin_and_uses_its_forgejo_endpoint(self):
        self.path.write_text(json.dumps(self.config))
        u.configure(self.path)
        self.assertEqual(u.SSH[-2:], ['root@nas.example.invalid', 'CORTEX_CONFIG_DIR=/mnt/example/config'])
        with patch.object(u, 'git', return_value='https://other.example.invalid/org/project.git'), \
                self.assertRaisesRegex(RuntimeError, 'Unexpected Git origin'):
            u.published()
        with patch.object(u, 'run', return_value='username=test\npassword=test') as run, \
                patch.object(u.urllib.request, 'urlopen') as open_url:
            open_url.return_value.__enter__.return_value.read.return_value = b'{"workflow_runs":[]}'
            self.assertEqual(u.approved('a'*40), 'pending')
            self.assertEqual(run.call_args.kwargs['data'], b'url=https://git.example.invalid/org/project.git\n\n')
            self.assertEqual(open_url.call_args.args[0].full_url,
                             'https://git.example.invalid/api/v1/repos/org/project/actions/runs')

    def test_push_checks_cannot_authorize_a_build(self):
        self.path.write_text(json.dumps(self.config))
        u.configure(self.path)
        sha = "a" * 40
        check = dict(workflow_id="checks.yml", commit_sha=sha, prettyref="main", status="success")
        with patch.object(u, "run", return_value="username=test\npassword=test"), \
                patch.object(u.urllib.request, "urlopen") as open_url:
            response = open_url.return_value.__enter__.return_value
            response.read.return_value = json.dumps({"workflow_runs": [check]}).encode()
            self.assertEqual(u.approved(sha), "pending")
            release = dict(check, workflow_id="cortex.yml")
            response.read.return_value = json.dumps({"workflow_runs": [check, release]}).encode()
            self.assertEqual(u.approved(sha), "success")


class ForwardOnly(unittest.TestCase):
    def setUp(self):
        self.server = dict(edition='server',version='0.9.17',commit='unknown')
        self.mac = dict(self.server,edition='desktop')
        self.sha = 'a'*40

    def guard(self, target='0.9.18', ids=u.LEGACY):
        with patch.object(u,'check_source'), patch.object(u,'git') as git:
            u.guard(self.server,self.mac,ids,self.sha,target)
            git.assert_called_once_with('merge-base','--is-ancestor',
                'de2413612f54ead63c5a26d3d8c9392d5ad36351',self.sha)

    def test_legacy_pair(self):
        self.guard()

    def test_unknown_build(self):
        with self.assertRaises(RuntimeError):
            self.guard(ids=[u.LEGACY[0], 'unknown'])

    def test_no_rollback(self):
        for v in ['0.9.16','0.9.17','0.9.18-rc']:
            with self.assertRaises(RuntimeError):
                self.guard(v)

    def test_reviewed_schema_transition(self):
        for release, fingerprint in [('0.9.21','s-181-cb41c5'), ('0.9.22','s-181-cb41c5'),
                                     ('0.9.23','s-187-921f36'), ('0.9.24','s-192-f6361c'),
                                     ('0.9.25','s-196-2e0dcd'), ('0.9.26','s-203-1eab82'),
                                     ('0.10.0','s-203-1eab82'), ('0.10.1','s-203-1eab82'),
                                     ('0.10.2','s-204-c47d46'), ('0.10.3','s-205-95f6ee'), ('0.10.4','s-206-8f0532'),
                                     ('0.10.6','s-206-8f0532'), ('0.10.7','s-215-a87087'),
                                     ('0.10.9','s-215-a87087'), ('0.10.10','s-244-3b3441'),
                                     ('0.11.0','s-254-d5c132'), ('0.12.0','s-256-282bf7'), ('0.13.0','s-257-e17704'),
                                     ('0.14.0','s-258-94e2b7'), ('0.15.0','s-269-755172'),
                                     ('0.16.0','s-291-fcb17d'), ('0.17.0','s-293-b43721'),
                                     ('0.18.0','s-294-66e156')]:
            self.assertEqual(u.expected_schema(release), {'status':'up_to_date','fingerprint':fingerprint})

    def test_incompatible_changes(self):
        for protocol,diff in [('SYNC_PROTOCOL = 1',''),('SYNC_PROTOCOL = 2','new_migration')]:
            with patch.object(u,'git',side_effect=[protocol,'',diff]), self.assertRaises(RuntimeError):
                u.check_source(self.sha)

    def test_desktop_ahead(self):
        self.mac['version']='0.10.0'
        with self.assertRaises(RuntimeError):
            self.guard()

    def test_same_version_rebuild_cannot_be_installed(self):
        installed='b'*40
        ids=['server-id','web-id']
        with tempfile.TemporaryDirectory() as tmp, patch.object(u,'ROOT',u.Path(tmp)), \
                patch.object(u,'check_source'), patch.object(u,'git'):
            (u.ROOT/installed).mkdir()
            (u.ROOT/installed/'release.json').write_text(json.dumps({'images':ids}))
            server=dict(edition='server',version='0.9.20',commit=installed)
            mac=dict(server,edition='desktop')
            with self.assertRaisesRegex(RuntimeError,'Publish a newer version'):
                u.guard(server,mac,ids,self.sha,'0.9.20')


class DesktopPanel(unittest.TestCase):
    def setUp(self):
        stack=ExitStack()
        self.addCleanup(stack.close)
        root=u.Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.multiple(u,ROOT=root,DATA=root,LOG=root/'history.log',panel=None))
        (root/'django.pid').write_text('100')
        self.sha='f'*40
        for name,result in dict(nas=['RUNNING','server-id','web-id','private-pairing'],
                                published=(self.sha,'0.9.20'),approved='success',
                                metadata={'version':'0.9.19','commit':'a'*40},
                                wait_mac={'version':'0.9.19','commit':'a'*40},
                                paired=['synced','12345'],sync_pause=None,guard=None,update=None).items():
            stack.enter_context(patch.object(u,name,return_value=result))

    def test_check_records_only_operator_status(self):
        u.run_panel('check',None)
        raw=(u.ROOT/'panel.json').read_text()
        self.assertNotIn('private-pairing',raw)
        report=json.loads(raw)
        self.assertTrue(report['available'])
        self.assertEqual(report['sha'],self.sha)
        self.assertEqual(report['status'],'done')
        u.update.assert_not_called()

    def test_install_rejects_moved_main_before_backups_or_shutdown(self):
        for revision in (None,'--force','a'*40):
            with self.assertRaises(RuntimeError):
                u.run_panel('update',revision)
        u.update.assert_not_called()

    def test_unversioned_push_checks_installed_receipt_and_ancestry(self):
        installed='a'*40
        u.published.return_value=(self.sha,'0.9.19')
        u.approved.return_value='pending'
        with patch.object(u,'git') as git:
            u.run_panel('check',None)
            git.assert_called_once_with('merge-base','--is-ancestor',installed,self.sha)
        self.assertEqual(u.guard.call_args.args[2:],(['server-id','web-id'],installed,'0.9.19'))
        report=json.loads((u.ROOT/'panel.json').read_text())
        self.assertTrue(report['current'])
        self.assertFalse(report['available'])
        self.assertEqual(report['sha'],installed)
        u.update.assert_not_called()

    def test_unversioned_push_cannot_hide_mismatched_installations(self):
        u.published.return_value=(self.sha,'0.9.19')
        u.wait_mac.return_value['commit']='b'*40
        u.guard.side_effect=RuntimeError('Mismatched installations')
        with self.assertRaisesRegex(RuntimeError,'Mismatched installations'):
            u.run_panel('check',None)
        self.assertEqual(u.guard.call_args.args[3],self.sha)

    def test_ci_failure_blocks_install(self):
        u.approved.return_value='failure'
        with self.assertRaisesRegex(RuntimeError,'Forgejo'):
            u.run_panel('update',self.sha)
        u.update.assert_not_called()

    def test_recovery_check_preserves_embedded_panel_and_pins_the_release(self):
        embedded=u.ROOT/'panel.json'
        embedded.write_text('unchanged')
        with patch.object(u,'panel_file','recovery.json'):
            u.run_panel('check',None)
            receipt=json.loads((u.ROOT/'recovery.json').read_text())
            self.assertTrue(receipt['available'])
            self.assertEqual(receipt['sha'],self.sha)
            self.assertEqual(embedded.read_text(),'unchanged')
            u.published.return_value=('e'*40,'0.9.21')
            with self.assertRaisesRegex(RuntimeError,'release changed'):
                u.run_panel('update',receipt['sha'])
        u.update.assert_not_called()

    def test_closed_mac_only_offers_a_newer_approved_release(self):
        (u.DATA/'django.pid').unlink()
        info=u.ROOT/'Contents/Info.plist'
        info.parent.mkdir()
        info.write_bytes(u.plistlib.dumps({'CFBundleShortVersionString':'0.9.19'}))
        with patch.object(u,'APP',u.ROOT), patch.object(u,'check_source'):
            for version,status,available in [('0.9.19','success',False),('0.9.20','pending',False),
                                             ('0.9.20','success',True)]:
                u.published.return_value=(self.sha,version)
                u.approved.return_value=status
                u.run_panel('check',None)
                self.assertEqual(u.panel.get('available',False),available)
        u.update.assert_not_called()

    def test_a_paused_sync_is_said_before_installing(self):
        u.sync_pause.return_value=PAUSE
        u.run_panel('check',None)
        report=json.loads((u.ROOT/'panel.json').read_text())
        self.assertTrue(report['available'])
        self.assertEqual(report['sync'],'paused')
        self.assertIn('pauses it again afterwards',report['message'])
        self.assertTrue(u.agreed(PAUSE))
        self.assertFalse(u.agreed(['2026-12-25T09:00:00+00:00','','1']))

    def test_panel_does_not_offer_operator_only_commands(self):
        for command in ('auto','stop','deploy','arbitrary'):
            with self.assertRaises(RuntimeError):
                u.run_panel(command,None)
        u.nas.assert_not_called()


PAUSE = ['2026-12-25T08:00:00.12+00:00','2099-12-26T16:00:00+00:00','7']


class PausedSync(unittest.TestCase):
    """The operator sees a pause, lifts it for the update and puts it back. No database: the calls are recorded."""

    def setUp(self):
        stack=ExitStack()
        self.addCleanup(stack.close)
        self.root=u.Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.multiple(u,ROOT=self.root,LOG=self.root/'history.log',panel=None))
        stack.enter_context(patch.object(u.time,'sleep'))
        self.steps=[]
        self.rows='|'.join(PAUSE)
        self.finishes=True
        stack.enter_context(patch.object(u,'db',side_effect=self.db))
        stack.enter_context(patch.object(u,'paired',side_effect=self.paired))
        self.install=stack.enter_context(patch.object(u,'install',side_effect=lambda *a: self.steps.append('install')))

    def db(self,tool,*args):
        sql=args[-1]
        if sql.startswith('select'): return self.rows
        if 'paused_at=null' in sql: self.steps.append('resume'); self.rows=''
        else: self.steps.append('pause'); self.rows='|'.join(PAUSE); self.sql=sql
        return ''

    def paired(self):
        return ['synced',str(int(u.time.time())+5)] if self.finishes else ['synced','12']

    def run_update(self):
        u.update('f'*40,'0.99.0',[],{},{})

    def test_no_pause_installs_as_before(self):
        self.rows=''
        self.run_update()
        self.assertEqual(self.steps,['install'])

    def test_resumes_waits_installs_and_pauses_again_as_it_was(self):
        (self.root/'pause-seen').write_text(PAUSE[0])
        self.run_update()
        self.assertEqual(self.steps,['resume','install','pause'])
        for part in PAUSE: self.assertIn(part,self.sql)
        self.assertIn('paused_at is null',self.sql)

    def test_a_pause_the_person_was_not_told_about_stops_before_anything(self):
        with self.assertRaisesRegex(RuntimeError,'Check for updates again'): self.run_update()
        self.assertEqual(self.steps,[])

    def test_no_fresh_sync_or_a_failed_install_still_pauses_again(self):
        (self.root/'pause-seen').write_text(PAUSE[0])
        self.finishes=False
        with self.assertRaisesRegex(RuntimeError,'No installation changed'): self.run_update()
        self.assertEqual(self.steps,['resume','pause'])
        self.finishes=True
        self.install.side_effect=RuntimeError('Build failed.')
        with self.assertRaisesRegex(RuntimeError,'Build failed'): self.run_update()
        self.assertEqual(self.steps[2:],['resume','pause'])

    def test_a_closed_app_does_not_hide_why_the_update_failed(self):
        (self.root/'pause-seen').write_text(PAUSE[0])
        def fail(*args):
            u.db.side_effect=RuntimeError('psql failed')
            raise RuntimeError('Server revision does not match.')
        self.install.side_effect=fail
        with self.assertRaisesRegex(RuntimeError,'Server revision'): self.run_update()
        self.assertIn('could not be paused again',(self.root/'history.log').read_text())

    def test_odd_values_never_reach_a_statement(self):
        self.rows="2026-12-25T08:00:00+00:00|'; drop table x|1"
        with self.assertRaises(RuntimeError): u.sync_pause()


if __name__=='__main__':
    unittest.main()
