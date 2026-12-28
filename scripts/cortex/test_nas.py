"""Run the NAS script against a synthetic appliance. Never access Docker, ZFS or SSH."""
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest

SOURCE = Path(__file__).with_name('nas.sh')
SHA = 'f' * 40
SOURCE_SHA = 'a' * 40
DEVICE = hashlib.sha256(b'pair\n').hexdigest()
SERVER = 'registry.example.org/repo/server@sha256:' + '1' * 64
WEB = 'registry.example.org/repo/web@sha256:' + '2' * 64

# Replace every appliance command *before* loading the deployment script.
APPLIANCE = r"""
id() { echo 0; }
fuser() { [[ $problem == lock ]]; }
flock() { : >&9; locked=yes; }
sleep() { return 0; }
midclt() {
  case "$*" in
    *app.query*) printf '[{"state":"%s"}]\n' "$(cat state)" ;;
    *core.get_jobs*)
      if [[ $problem == busy ]]; then echo '[{"state":"RUNNING","method":"app.start"}]'
      else echo '[]'; fi ;;
    *app.stop*)
      echo stop >>ops
      if [[ $problem == stop && -f switched ]]; then return 1; fi
      echo STOPPED >state ;;
    *app.start*)
      echo start >>ops; touch switched; echo RUNNING >state
      [[ $problem != migration && $problem != stop ]] ;;
    *) return 1 ;;
  esac
}
curl() {
  case "$*" in
    */api/health/ready*) echo '{"ok":true}' ;;
    */api/meta*)
      fingerprint=s-181-cb41c5
      if [[ -f switched ]]; then
        commit=$sha v=$version
        if [[ $problem != old_schema ]]; then fingerprint=s-294-66e156; fi
      else commit=$old v=0.9.21; fi
      printf '{"version":"%s","commit":"%s","schema":{"status":"up_to_date","fingerprint":"%s"},"sync_protocol":2}\n' "$v" "$commit" "$fingerprint" ;;
    *) return 0 ;;
  esac
}
zfs() {
  case "$1" in
    get) echo "/mnt/${6}" ;;
    snapshot) echo snapshot >>ops; [[ $problem != snapshot ]] ;;
    list) echo snapshots ;;
    *) return 1 ;;
  esac
}
docker() {
  local last=${!#} role id
  case "$1" in
    compose) return 0 ;;
    load)
      [[ $locked == yes && $2 == --quiet ]] || return 1
      [[ $(cat) == "synthetic archive" ]] || return 1
      echo load >>ops ;;
    exec)
      case "$*" in
        *sync_syncdevice*)
          if [[ $problem == pairing && -f dumped ]]; then echo changed; else echo pair; fi ;;
        *django_migrations*) echo 1 ;;
        *pg_dump*) echo dump >>ops; touch dumped; echo synthetic ;;
        *pg_restore*) cat >/dev/null; echo listed >>ops; [[ $problem != dump ]] ;;
        *verify_vault*) echo vault >>ops; [[ $problem != vault ]] ;;
        *) return 0 ;;
      esac ;;
    pull) echo pull >>ops; test -n "$DOCKER_CONFIG" && [[ $problem != pull ]] ;;
    run) echo schema >>ops; [[ $problem != schema ]] ;;
    logs) echo "$2" >>ops ;;
    inspect)
      role=server; [[ $last != *web* ]] || role=web
      case "$3" in
        *ExitCode*) echo 'exited 0' ;;
        *Health*) echo healthy ;;
        *Status*) echo running ;;
        *Config.Image*)
          if [[ -f switched ]]; then echo "${!role}"; else echo "$role:old"; fi ;;
        *)
          if [[ -f switched ]]; then id="${role}_id"; echo "${!id}"; else echo "$role-old"; fi ;;
      esac ;;
    image)
      role=server; [[ $last != *web* ]] || role=web
      if [[ $last == *:old ]]; then echo "$role-old"; return; fi
      id=sha256:$(printf %064d 4)
      [[ $role != web ]] || id=sha256:$(printf %064d 5)
      if [[ $problem == retag && -f dumped ]]; then id=sha256:$(printf %064d 9); fi
      case "$4" in
        *RepoDigests*)
          if [[ $problem == digest ]]; then echo '[]'; else printf '["%s"]\n' "$last"; fi ;;
        *Architecture*) echo "linux/amd64 $id $sha" ;;
        *) echo "$id" ;;
      esac ;;
    *) return 1 ;;
  esac
}
"""


class Nas(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = self.root / 'pool/config'
        self.config.mkdir(parents=True)
        (self.root / 'pool/service/backups').mkdir(parents=True)
        (self.config / 'site.json').write_text(json.dumps(dict(
            public_url='https://case.example.org', data_dataset='pool/service', config_dataset='pool/config')))
        self.env = self.config / '.env'
        self.initial = 'PRESERVE=synthetic-private\nSERVER_IMAGE=server:old\nWEB_IMAGE=web:old\n'
        self.env.write_text(self.initial)

    def execute(self, action='deploy-registry', *, problem='', version='0.18.0', server=SERVER, bad_id=False, ok=True):
        (self.config / 'state').write_text('RUNNING\n')
        ops = self.config / 'ops'
        ops.write_text('')
        script = (APPLIANCE + SOURCE.read_text()).replace('/mnt/', str(self.root) + '/')
        command = ['bash', '-s', '--', action, SHA, version, DEVICE, 'server-old', 'web-old',
                   server, WEB, SOURCE_SHA]
        if action == 'deploy':
            command[-3:] = [f'sha256:{4:064d}', f'sha256:{5:064d}']
        if action.endswith('-package'):
            command[-3:] = [f'cortex-case/server:{SHA[:12]}', f'cortex-case/web:{SHA[:12]}', SOURCE_SHA,
                            f'sha256:{9 if bad_id else 4:064d}', f'sha256:{5:064d}']
        if action == 'load':
            before = ['0.9.21', SOURCE_SHA, DEVICE, 'server-old', 'web-old']
            if problem == 'changed':
                before[2] = '0' * 64
            remote = shlex.join(['bash', '-c', script, '--', 'package-status', '--load', *before])
            command = ['bash', '-c', remote]
            script = 'synthetic archive'
        result = subprocess.run(command, text=True, input=script, capture_output=True, timeout=20,
                                env=dict(PATH=os.environ['PATH'], CORTEX_CONFIG_DIR=str(self.config),
                                         DOCKER_CONFIG=str(self.root), problem=problem, old=SOURCE_SHA))
        self.assertNotIn('synthetic-private', result.stdout + result.stderr)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        self.output = result.stdout
        if action == 'status':
            self.assertEqual(result.stdout.strip(), f'RUNNING server-old web-old {DEVICE}')
        if action == 'package-status':
            self.assertEqual(result.stdout.strip(), f'RUNNING server-old web-old {DEVICE} 0.9.21 {SOURCE_SHA}')
        self.assertFalse(list(self.config.glob('.env.next.*')))
        return ops.read_text().splitlines()

    def test_original_operator_status_and_deploy_are_compatible(self):
        self.assertEqual(self.execute('status'), [])
        ops = self.execute('deploy')
        self.assertNotIn('pull', ops)
        self.assertIn('start', ops)
        self.assertIn('caseorg-legal-server:' + SHA[:12], self.env.read_text())

    def test_package_status_returns_verified_release(self):
        self.assertEqual(self.execute('package-status'), [])

    def test_load_revalidates_under_lock_and_preserves_archive(self):
        for problem in ['lock', 'busy', 'changed']:
            with self.subTest(problem=problem):
                self.assertEqual(self.execute('load', problem=problem, ok=False), [])
        self.assertEqual(self.execute('load'), ['load'])
        self.assertEqual(self.env.read_text(), self.initial)

    def test_retag_before_swap_preserves_config_and_reports_stop(self):
        self.assertNotIn('start', self.execute('deploy-package', problem='retag', ok=False))
        self.assertEqual(self.env.read_text(), self.initial)
        self.assertIn('NAS progress Verified ZFS snapshots pool/service@pre-update-', self.output)
        self.assertIn(' and pool/config@pre-update-', self.output)
        self.assertIn('NAS progress TrueNAS confirmed the application is STOPPED.', self.output)

    def test_cleanup_reports_unconfirmed_stop(self):
        self.execute('deploy-package', problem='stop', ok=False)
        self.assertIn('NAS progress Could not confirm the application stopped.', self.output)
        self.assertNotIn('application is STOPPED.', self.output)

    def test_stage_preserves_state(self):
        self.assertEqual(self.execute('stage-registry'), ['pull', 'pull', 'schema'])
        self.assertEqual(self.env.read_text(), self.initial)

    def test_stage_rejects_missing_manifest_and_failed_pull(self):
        for problem in ('digest', 'pull', 'schema'):
            self.assertNotIn('stop', self.execute('stage-registry', problem=problem, ok=False))
        self.assertEqual(self.env.read_text(), self.initial)

    def test_preflight_fails_closed(self):
        for options in [dict(version='0.9.21'), dict(version='0.9.23'), dict(version='0.9.24'), dict(version='0.9.25'), dict(version='0.9.26'), dict(version='0.10.1'), dict(version='0.10.2'), dict(version='0.10.3'), dict(version='0.10.6'), dict(version='0.10.9'), dict(version='0.9.9'), dict(server='untrusted:latest'),
                        *(dict(problem=p) for p in ['busy', 'lock', 'dump', 'pairing'])]:
            with self.subTest(options=options):
                self.assertNotIn('stop', self.execute(ok=False, **options))
                self.assertEqual(self.env.read_text(), self.initial)

    def test_offline_package_ids_are_mandatory(self):
        self.assertEqual(self.execute('stage-package'), ['schema'])
        self.assertEqual(self.execute('deploy-package', bad_id=True, ok=False), [])
        self.assertEqual(self.env.read_text(), self.initial)
        ops = self.execute('deploy-package')
        self.assertNotIn('pull', ops)
        self.assertIn('start', ops)
        self.assertIn('cortex-case/server:' + SHA[:12], self.env.read_text())

    def test_deploy_does_not_pull_in_maintenance(self):
        ops = self.execute()
        self.assertNotIn('pull', ops)
        self.assertEqual([o for o in ops if not o.startswith('ix-')],
                         ['schema', 'dump', 'listed', 'stop', 'snapshot', 'snapshot', 'start', 'vault'])
        self.assertEqual(self.env.read_text(), self.initial.replace('server:old', SERVER).replace('web:old', WEB))

    def test_snapshot_failure_keeps_old_references_and_stays_stopped(self):
        self.assertNotIn('start', self.execute(problem='snapshot', ok=False))
        self.assertEqual(self.env.read_text(), self.initial)
        self.assertEqual((self.config / 'state').read_text().strip(), 'STOPPED')

    def test_migration_failure_saves_logs_and_keeps_stopped(self):
        ops = self.execute(problem='migration', ok=False)
        self.assertEqual(ops[-4:], ['ix-cortex-case-migrate-1', 'ix-cortex-case-app-1',
                                    'ix-cortex-case-worker-1', 'stop'])
        self.assertEqual((self.config / 'state').read_text().strip(), 'STOPPED')
        self.assertIn(SERVER, self.env.read_text())

    def test_mismatched_schema_on_new_version_keeps_site_stopped(self):
        self.assertEqual(self.execute(problem='old_schema', ok=False)[-1], 'stop')

    def test_paired_rejects_unknown_schema_before_backup(self):
        self.assertEqual(self.execute('deploy', problem='schema', ok=False), ['schema'])

    def test_vault_failure_stops_the_service(self):
        self.assertEqual(self.execute(problem='vault', ok=False)[-1], 'stop')
        self.assertEqual((self.config / 'state').read_text().strip(), 'STOPPED')


if __name__ == '__main__':
    unittest.main()
