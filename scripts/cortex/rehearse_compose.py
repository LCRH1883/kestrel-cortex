"""Exercise the offline Docker Compose stack with disposable data and no published ports.

Arguments are three *already loaded*, trusted images. No registry
logins, existing site paths, developer checkout mounts or production credentials.
"""
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time


SOURCE = Path(__file__).resolve().parents[2] / 'apps/legal/server/offline'


def run(server, web, postgres):
    project = 'kestrel-cortex-check-' + secrets.token_hex(10)
    # Never inherit COMPOSE_ overrides, deployment credentials or site defaults.
    env = {k: os.environ[k] for k in ('HOME', 'PATH', 'DOCKER_HOST', 'DOCKER_CONTEXT') if k in os.environ}
    with tempfile.TemporaryDirectory(prefix=project) as tmp:
        base = Path(tmp)
        values = dict(SERVER_IMAGE=server, WEB_IMAGE=web, POSTGRES_IMAGE=postgres,
                      PUBLIC_URL='https://case.example.org', DATA_ROOT='/unused',
                      POSTGRES_USER='caseorg', POSTGRES_APP_USER='caseorg_app', POSTGRES_DB='caseorg_legal',
                      DJANGO_SECRET_KEY=secrets.token_hex(48), POSTGRES_PASSWORD=secrets.token_hex(32),
                      POSTGRES_APP_PASSWORD=secrets.token_hex(32))
        if any('\n' in v or '\r' in v for v in values.values()):
            raise ValueError('Bad image name')
        (base / '.env').write_text(''.join(f'{k}={v}\n' for k, v in values.items()))
        (base / 'compose.yaml').write_bytes((SOURCE / 'compose.yaml').read_bytes())
        command = ['docker', 'compose', '--project-name', project, '--env-file', str(base / '.env')]

        def compose(*args, file='isolated.json', allow_failure=False):
            result = subprocess.run([*command, '-f', str(base / file), *args], env=env, cwd=base,
                                    capture_output=True, timeout=420)
            if result.returncode and not allow_failure:
                raise RuntimeError(f'Isolated {args[0]} failed with exit {result.returncode}')
            return result

        # Render the portable Compose file. Never run this original
        # spec, even during cleanup. Rewrite every mount to a project volume.
        spec = json.loads(compose('config', '--format', 'json', file='compose.yaml').stdout)
        services = spec['services']
        if set(services) != {'db', 'migrate', 'backup-export', 'app', 'worker', 'web'}:
            raise RuntimeError('Unexpected service graph')
        spec['networks'] = {'default': {'internal': True}}
        spec['volumes'] = {}
        for name, service in services.items():
            if any(k in service for k in ('container_name', 'network_mode', 'privileged', 'build', 'devices')):
                raise RuntimeError('Unexpected host access')
            service.pop('ports', None)
            for mount in service.get('volumes', []):
                volume = 'data_' + mount['target'].strip('/').replace('/', '_').replace('-', '_')
                spec['volumes'][volume] = {}
                mount.pop('bind', None)
                mount.update(type='volume', source=volume)
        config = base / 'isolated.json'
        migrate = services['migrate']
        original = migrate['command']
        try:
            # A one-shot job exits nonzero before opening its database. The
            # backup service, application and worker must never start.
            migrate['command'] = ['python', '-c', 'raise SystemExit(71)']
            config.write_text(json.dumps(spec))
            result = compose('up', '-d', '--pull', 'never', allow_failure=True)
            exited = compose('ps', '-a', '--format', '{{.ExitCode}}', 'migrate').stdout.strip()
            running = compose('ps', '--services', '--status', 'running').stdout.split()
            if not result.returncode or exited != b'71' or running != [b'db']:
                raise RuntimeError('Failed migration did not block dependent services')
            print('Failed migration exited 71. Only the disposable database ran.', flush=True)
            migrate['command'] = original
            config.write_text(json.dumps(spec))
            compose('up', '-d', '--pull', 'never')
            for _ in range(30):
                ready = compose('exec', '-T', 'web', 'wget', '-qO-', 'http://127.0.0.1/api/health/ready',
                                allow_failure=True)
                if not ready.returncode and json.loads(ready.stdout)['ok']:
                    break
                time.sleep(2)
            else:
                raise RuntimeError('Isolated server unavailable')
            for check in ('setup_db_hardening --check', 'sync_identity --check', 'verify_vault --quick',
                          'verify_binder_maps', 'upgrade --check'):
                compose('exec', '-T', 'app', 'python', 'manage.py', *check.split())
            running = set(compose('ps', '--services', '--status', 'running').stdout.split())
            if running != {b'db', b'app', b'worker', b'web', b'backup-export'}:
                raise RuntimeError('Incomplete service graph')
            print('Isolated install, readiness, schema, roles, worker, backup export and vault checks passed.')
        finally:
            if config.is_file():
                compose('down', '--volumes')


if __name__ == '__main__':
    if len(sys.argv) != 4:
        raise SystemExit('Usage: rehearse_compose.py SERVER_IMAGE WEB_IMAGE POSTGRES_IMAGE')
    run(*sys.argv[1:])
