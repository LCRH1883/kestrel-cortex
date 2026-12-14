"""Replace only the application services in one preconfigured Docker Compose project."""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

from installer import SiteError
from package import loaded_id, refs, version

SERVICES = ['web', 'worker', 'app', 'backup-export', 'migrate']


def run(*args, **kwargs):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          timeout=1800, **kwargs).stdout


class ComposeSite:
    host = 'Docker Compose'

    def __init__(self, folder, project):
        if not re.fullmatch(r'[a-z0-9][a-z0-9_-]*', project):
            raise ValueError('Missing Compose project name.')
        self.folder = Path(folder)
        self.env = self.folder / '.env'
        self.command = ['docker', 'compose', '-p', project, '-f', str(self.folder / 'compose.yaml')]

    def compose(self, *args):
        return run(*self.command, '--env-file', str(self.env), *args)

    def status(self):
        running = self.compose('ps', '--services', '--status', 'running').decode().split()
        if not {'db', 'app', 'web', 'worker', 'backup-export'}.issubset(running):
            raise SiteError('Check the Docker services before updating.')
        meta = json.loads(self.compose('exec', '-T', 'web', 'wget', '-qO-', 'http://127.0.0.1/api/meta'))
        if meta['schema']['status'] != 'up_to_date' or meta['sync_protocol'] != 2:
            raise SiteError('Check database and sync compatibility before updating.')
        return (meta['version'], meta['commit'], self.env.read_bytes(),
                self.compose('ps', '-q', 'app').strip(), self.compose('ps', '-q', 'web').strip())

    def install(self, stream, meta, before, progress):
        if self.status() != before or version(meta['version']) <= version(before[0]):
            raise SiteError('Installation changed. Check the package again.')
        progress('Loading and checking the signed images…')
        # The file object is buffered. Synchronize its file descriptor before handing it to Docker.
        offset = stream.tell()
        os.lseek(stream.fileno(), offset, os.SEEK_SET)
        run('docker', 'load', '--quiet', stdin=stream)
        server, web = refs(meta['revision'])
        candidate = before[2]
        images = {}
        for role, name in [('server', server), ('web', web)]:
            info = json.loads(run('docker', 'image', 'inspect', name))[0]
            if (info['Config']['Labels']['org.opencontainers.image.revision'] != meta['revision']
                    or info['Os'] != 'linux' or info['Architecture'] != 'amd64'
                    or (info['Id'] != meta[role] and loaded_id(name) != meta[role])):
                raise SiteError('The image identity does not match the signed package.')
            images[role] = info['Id']
            key = role.upper().encode() + b'_IMAGE='
            candidate, count = re.subn(b'(?m)^' + key + b'.*$', key + name.encode(), candidate)
            if count != 1:
                raise SiteError('Check the image references in the deployment configuration.')
        with tempfile.NamedTemporaryFile(dir=self.folder, delete=False) as tmp:
            tmp.write(candidate)
            tmp.flush()
            os.fsync(tmp.fileno())
        path = Path(tmp.name)
        try:
            config = json.loads(run(*self.command, '--env-file', str(path), 'config', '--format', 'json'))
            for service in SERVICES:
                if config['services'][service]['image'] != (web if service == 'web' else server):
                    raise SiteError('Deployment does not use the expected image references.')
            # Verify the signed release without access to the network, site data or secrets.
            run('docker', 'run', '--rm', '--pull', 'never', '--network', 'none', '--cap-drop', 'ALL',
                '--security-opt', 'no-new-privileges', '-e', 'DJANGO_SECRET_KEY=synthetic-preflight',
                server, 'python', '-c',
                'import sys; from caseorg_core.platform.version import APP_VERSION,GIT_COMMIT,SYNC_PROTOCOL; '
                'sys.exit((APP_VERSION,GIT_COMMIT,SYNC_PROTOCOL)!=(sys.argv[1],sys.argv[2],2))',
                meta['version'], meta['revision'])
            progress('Backing up the database and vault…')
            self.compose('exec', '-T', 'app', 'python', 'manage.py', 'backup')
            if self.status() != before:
                raise SiteError('Deployment changed during backup. Check the package again.')
            progress('Restarting the server and applying migrations…')
            try:
                self.compose('stop', *SERVICES)
                os.replace(path, self.env)
                self.compose('up', '-d', '--no-build', '--pull', 'never', '--wait', '--wait-timeout', '900',
                             *SERVICES)
                for service in ('app', 'worker', 'backup-export', 'web'):
                    cid = self.compose('ps', '-q', service).strip().decode()
                    actual = run('docker', 'inspect', '-f', '{{.Image}}', cid).decode().strip()
                    if actual != images['web' if service == 'web' else 'server']:
                        raise SiteError('Unexpected running image.')
                for _ in range(45):
                    try:
                        ready = self.compose('exec', '-T', 'web', 'wget', '-qO-', 'http://127.0.0.1/api/health/ready')
                        if json.loads(ready)['ok'] and self.status()[:2] == (meta['version'], meta['revision']):
                            break
                    except (subprocess.CalledProcessError, ValueError, SiteError):
                        pass
                    time.sleep(2)
                else:
                    raise SiteError('Could not confirm server readiness.')
                for check in ('upgrade --check', 'sync_identity --check', 'verify_vault --quick', 'verify_binder_maps'):
                    self.compose('exec', '-T', 'app', 'python', 'manage.py', *check.split())
            except Exception as exc:
                self.compose('stop', *SERVICES)
                raise SiteError('Deployment failed. Keep the services stopped and review Docker logs.') from exc
        finally:
            path.unlink(missing_ok=True)
