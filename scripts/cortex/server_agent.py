"""TrueNAS host side of Settings updates. No TCP listener or shell commands from clients."""
import json
import os
from pathlib import Path
import re
import secrets
import socket
import socketserver
import stat
import struct
import tempfile
import time

from installer import HERE, Job, Site, SiteError
from package import LIMIT

CHUNK = 4 * 1024**2


class LocalSite(Site):
    def __init__(self):
        self.host = 'TrueNAS'
        self.remote = []
        self.cmd = ['bash', '-s', '--']


class Upload(Job):
    def __init__(self, site, key):
        super().__init__(site, key)
        self.owner = None
        self.token = None
        self.stage = key.parent

    def dispatch(self, req, stream):
        actor = req['actor']
        if not isinstance(actor, str) or not re.fullmatch('[0-9]{1,20}', actor):
            raise SiteError('Invalid account.')
        action = req['action']
        with self.lock:
            phase = self.state['phase']
            if phase in ('ready', 'receiving') and time.monotonic() - self.updated > 1800:
                self.failed('Upload expired. Choose the package again.')
                phase = 'failed'
            if action == 'begin':
                size = req['size']
                if type(size) is not int or not 1 <= size <= LIMIT + 8192:
                    raise SiteError('Choose a nonempty package up to 6 GB.')
                if phase in ('installing', 'verifying') or (phase in ('ready', 'receiving') and actor != self.owner):
                    raise SiteError('Another update is in progress.')
                if self.file:
                    self.file.close()
                self.file = tempfile.TemporaryFile(dir=self.stage)
                self.owner, self.token, self.size = actor, secrets.token_hex(24), size
                self.set(phase='receiving', message='Uploading package…', package_id=None,
                         version=None, revision=None, steps=[], install_started=False)
                return {'token': self.token}
            if action == 'chunk':
                length = req['length']
                if (actor != self.owner or phase != 'receiving' or req['token'] != self.token
                        or req['offset'] != self.file.tell() or type(length) is not int
                        or not 0 < length <= min(CHUNK, self.size - self.file.tell())):
                    raise SiteError('Upload changed. Choose the file again.')
                block = stream.read(length)
                if len(block) != length:
                    raise SiteError('Incomplete upload.')
                self.file.write(block)
                self.updated = time.monotonic()
                received = self.file.tell()
                if received == self.size:
                    self.set(phase='verifying', message='Verifying signature and server compatibility…')
                    self.start(self.check)
                return {'received': received}
            if action == 'install' and actor == self.owner:
                self.confirm(req['package_id'])
            elif action != 'status':
                raise SiteError('Check the package again.')
            state = self.snapshot()
            if actor != self.owner:
                state['package_id'] = None
            return {k: state[k] for k in ('phase', 'message', 'version', 'revision', 'package_id')}


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        _, uid, _ = struct.unpack('3i', self.request.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if uid != 1000:
            return
        self.request.settimeout(15)
        try:
            request = json.loads(self.rfile.readline(2048))
            result = self.server.job.dispatch(request, self.rfile)
        except SiteError as exc:
            result = {'detail': str(exc)}
        except (KeyError, TypeError, ValueError, OSError):
            result = {'detail': 'Upload failed. Check storage and choose the file again.'}
        self.wfile.write(json.dumps(result).encode() + b'\n')


def nas_folder():
    config = HERE.parent
    os.environ['CORTEX_CONFIG_DIR'] = str(config)
    if (config / 'site.json').is_file():
        dataset = json.loads((config / 'site.json').read_text())['data_dataset']
    else:
        dataset, = re.findall(r'^STORAGE_ROOT=/mnt/(.+)$', (config / '.env').read_text(), re.M)
    if not re.fullmatch(r'[a-zA-Z0-9_.-]+(?:/[a-zA-Z0-9_.-]+)+', dataset) or '..' in dataset.split('/'):
        raise ValueError('Invalid dataset')
    folder = Path('/mnt') / dataset / 'backups'
    if folder.resolve() != folder or folder.stat().st_uid != 1000 or folder.stat().st_mode & 0o077:
        raise ValueError('Expected private application backup directory.')
    return folder


def serve():
    if os.environ.get('CORTEX_PROJECT'):
        from compose_site import ComposeSite
        folder = Path('/backups')
        site = ComposeSite('/site', os.environ['CORTEX_PROJECT'])
    else:
        site = LocalSite()
        folder = nas_folder()
    path = folder / '.cortex-update.sock'
    try:
        if not stat.S_ISSOCK(path.lstat().st_mode):
            raise ValueError('Unexpected socket path.')
        path.unlink()
    except FileNotFoundError:
        pass
    # Only the app can traverse this directory. Check the peer UID as well.
    os.umask(0o111)
    with socketserver.UnixStreamServer(str(path), Handler) as server:
        os.umask(0o077)
        server.job = Upload(site, HERE / 'publisher.pem')
        server.serve_forever()


if __name__ == '__main__':
    serve()
