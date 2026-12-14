"""One-shot, loopback-only update window for an administrator's existing TrueNAS site."""
import argparse
import base64
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser

from nas_connection import remote_command
from package import DIGEST, LIMIT, SHA, refs, verify, version

HERE = Path(__file__).resolve().parent
HOME = Path.home()/'.config/cortex-release'
BUSY = {'receiving', 'verifying', 'installing'}


class SiteError(Exception):
    pass


class Site:
    """All SSH parameters originate in local admin configuration, never the browser."""
    def __init__(self, config):
        self.host = config['host']
        self.remote = remote_command(config)
        self.cmd = [*self.remote, 'bash', '-s', '--']

    def enable_settings(self, key):
        from enable_settings import FILES
        files = {name: (key if name == 'publisher.pem' else HERE / name).read_text() for name in FILES}
        program = (HERE / 'enable_settings.py').read_text()
        subprocess.run([*self.remote, shlex.join(['python3', '-I', '-c', program])],
                       input=json.dumps(files).encode(), capture_output=True, timeout=90, check=True)

    def status(self):
        p = subprocess.run([*self.cmd,'package-status'], input=(HERE/'nas.sh').read_bytes(),
                           capture_output=True, timeout=75)
        fields = p.stdout.decode().split()
        if p.returncode == 255:
            raise SiteError('Cannot reach TrueNAS. Check the network, SSH identity and trusted host.')
        if p.returncode or len(fields)!=6 or fields[0]!='RUNNING':
            raise SiteError('The server is stopped, busy or failed its health checks. Check TrueNAS before retrying.')
        _,server,web,devices,current,sha = fields
        for pattern,item in [(DIGEST,server),(DIGEST,web),(r'[0-9a-f]{64}',devices),(SHA,sha)]:
            if not re.fullmatch(pattern,item):
                raise SiteError('The server returned an invalid release identity.')
        version(current)
        return current,sha,devices,server,web

    def install(self, stream, meta, before, progress):
        if self.status()!=before:
            raise SiteError('The installation or pairing changed. Check the package again.')
        _,source,devices,server,web = before
        args=[meta['revision'],meta['version'],devices,server,web,*refs(meta['revision']),
              source,meta['server'],meta['web']]
        progress('Transferring verified images to TrueNAS. The server is still available.')
        # SSH joins remote arguments with spaces. Quote the local script and keep
        # stdin exclusively for the verified archive, already past its header.
        args_load = ['bash', '-c', (HERE/'nas.sh').read_text(), '--', 'package-status', '--load', *before]
        load = [*self.remote, shlex.join(args_load)] if self.remote else args_load
        with subprocess.Popen(load,stdin=subprocess.PIPE,
                              stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL) as proc:
            try:
                with proc.stdin:
                    shutil.copyfileobj(stream,proc.stdin,1024*1024)
            except BrokenPipeError:
                raise SiteError('Transfer stopped. Check the server state, update lock, storage and connection.')
            if proc.wait()!=0:
                raise SiteError('TrueNAS could not load the images. Check the update lock and free space. No services stopped.')
        for action in ['stage-package','deploy-package']:
            with subprocess.Popen([*self.cmd,action,*args],stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as proc:
                with proc.stdin:
                    proc.stdin.write((HERE/'nas.sh').read_bytes())
                with proc.stdout:
                    for raw in proc.stdout:
                        line = raw.decode(errors='replace').strip()
                        if line.startswith('NAS progress '):
                            progress(line[13:])
                        elif line.startswith(('NAS diagnostics /mnt/', 'Verified NAS database backup /mnt/')):
                            progress(line)
                        elif re.fullmatch(r'NAS [a-z-]+ failed at line [0-9]+',line):
                            progress(line)
                if proc.wait()!=0:
                    if action=='stage-package':
                        raise SiteError('The server rejected the staged images. No services stopped.')
                    raise SiteError('Deployment failed. Check TrueNAS and saved diagnostics. Keep a stopped site stopped.')
        after = self.status()
        if after!=(meta['version'],meta['revision'],devices,meta['server'],meta['web']):
            raise SiteError('Final server identity did not match. Check TrueNAS diagnostics.')


class Job:
    def __init__(self,site,key):
        self.site,self.key=site,key
        self.lock=threading.RLock()
        self.state=dict(phase='idle',message='Choose a server package.',site=site.host,
                        current=None,version=None,revision=None,package_id=None,steps=[])
        self.file=None
        self.updated=time.monotonic()

    def snapshot(self):
        with self.lock:
            return {**self.state,'steps':self.state['steps'][:]}

    def set(self,**values):
        with self.lock:
            self.state.update(values)
            self.updated=time.monotonic()

    def progress(self,message):
        with self.lock:
            self.set(message=message,steps=(self.state['steps']+[message])[-25:])

    def receive(self,source,length):
        with self.lock:
            if self.state['phase'] in BUSY or self.state.get('install_started'):
                raise SiteError('An operation is already underway or complete.')
            if self.file: self.file.close()
            self.set(phase='receiving',message='Reading package…',version=None,revision=None,
                     current=None,package_id=None,steps=[])
        try:
            self.file=tempfile.TemporaryFile()
            while length:
                chunk=source.read(min(length,2**20))
                if not chunk: raise ValueError('Incomplete transfer. Choose the file again.')
                self.file.write(chunk)
                length-=len(chunk)
            self.set(phase='verifying',message='Checking the publisher signature and file integrity…')
            self.start(self.check)
        except Exception:
            self.failed('Upload interrupted. Check free space and try again.')
            raise

    def check(self):
        self.meta=verify(self.file,self.key)
        self.progress('Signature and contents verified. Checking the installed version…')
        self.before=self.site.status()
        cur=self.before[0]
        self.set(current=cur,version=self.meta['version'],revision=self.meta['revision'])
        if version(cur)>=version(self.meta['version']) or self.before[1]==self.meta['revision']:
            raise SiteError('This version is installed or older. Choose a newer release.')
        self.set(package_id=secrets.token_hex(24),phase='ready',message='Ready to install.')

    def confirm(self,package_id, enable=False):
        with self.lock:
            if self.state['phase']!='ready' or not package_id or package_id!=self.state['package_id']:
                raise SiteError('This confirmation expired. Check the package again.')
            self.set(phase='installing',install_started=True,package_id=None,message='Checking the server again…')
            self.enable = enable
            self.start(self.apply)

    def apply(self):
        self.site.install(self.file,self.meta,self.before,self.progress)
        self.file.close()
        if self.enable:
            self.progress('Enabling updates from server settings…')
            try:
                self.site.enable_settings(self.key)
            except Exception:
                raise SiteError('The server was updated, but Settings updates could not be enabled. Check the host service.')
        self.set(phase='done',current=self.meta['version'],message='The server is updated and verified.')

    def failed(self,message):
        if self.file:self.file.close()
        self.set(phase='failed',message=message,package_id=None)

    def start(self,fn):
        def work():
            try:fn()
            except (SiteError,ValueError) as exc:self.failed(str(exc))
            except Exception:self.failed('Operation interrupted. Check the connection and server status.')
        threading.Thread(target=work,daemon=False).start()


def serve(job, token):
    page=(HERE/'installer.html').read_bytes()
    script,=re.findall(b'<script>(.*?)</script>',page,re.S)
    script_hash=base64.b64encode(hashlib.sha256(script).digest()).decode()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_): pass

        def reply(self,status,value):
            html=isinstance(value,bytes)
            data=value if html else json.dumps(value).encode()
            self.send_response(status)
            self.send_header('Content-Type',('text/html' if html else 'application/json')+'; charset=utf-8')
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Referrer-Policy','same-origin')
            self.send_header('Content-Security-Policy',
                f"default-src 'none'; script-src 'sha256-{script_hash}'; style-src 'unsafe-inline'; "
                "img-src data:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
            self.send_header('Content-Length',str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            host=f'127.0.0.1:{self.server.server_port}'
            if self.headers.get('Host')!=host or self.headers.get('Origin','http://'+host)!='http://'+host:
                return self.reply(403,{'error':'Invalid origin.'})
            if self.command=='GET' and self.path=='/':return self.reply(200,page)
            if not hmac.compare_digest(self.headers.get('X-Cortex-Session','').encode(),token.encode()):
                return self.reply(403,{'error':'Reopen the local installer to start a session.'})
            if self.command=='GET' and self.path=='/api/status':return self.reply(200,job.snapshot())
            if self.command!='POST' or self.path not in ('/api/upload','/api/install'):
                return self.reply(404,{'error':'Unknown request.'})
            upload=self.path=='/api/upload'
            size=self.headers.get('Content-Length','')
            if (self.headers.get('Transfer-Encoding') or len(self.headers.get_all('Content-Length',[]))!=1
                or not re.fullmatch(r'[0-9]{1,12}',size) or not 0<int(size)<=(LIMIT+8192 if upload else 1024)):
                return self.reply(413,{'error':'Invalid upload size.'})
            if self.headers.get_content_type()!=('application/octet-stream' if upload else 'application/json'):
                return self.reply(415,{'error':'Unexpected file type.'})
            try:
                self.connection.settimeout(90)
                if upload:job.receive(self.rfile,int(size))
                else:
                    data=json.loads(self.rfile.read(int(size)))
                    job.confirm(data.get('package_id') if isinstance(data,dict) else None,
                                isinstance(data,dict) and data.get('enable') is True)
            except SiteError as e:return self.reply(409,{'error':str(e)})
            except (ValueError,OSError):return self.reply(400,{'error':'Could not read the request.'})
            self.reply(202,job.snapshot())
        do_POST=do_GET
    return ThreadingHTTPServer(('127.0.0.1',0),Handler)


def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--site',type=Path,default=HOME/'site.json')
    parser.add_argument('--key',type=Path,default=HOME/'publisher.pem')
    args=parser.parse_args()
    if not args.key.is_file():sys.exit('Install the trusted publisher.pem before updating.')
    if not args.site.exists():
        host=input('TrueNAS host or IP address: ').strip()
        identity=input('SSH identity file (blank for SSH defaults): ').strip()
        config=dict(host=host,identity=identity,config_dir=input('TrueNAS configuration directory under /mnt: ').strip())
        if not config['config_dir']:sys.exit('Specify the existing TrueNAS app configuration directory.')
        Site(config)
        args.site.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        with args.site.open('x') as f:json.dump(config,f)
    job=Job(Site(json.loads(args.site.read_text())),args.key)
    token=secrets.token_urlsafe(32)
    with serve(job,token) as http:
        http.timeout=2
        print('Opening the local installer. Leave this window open until verification completes.')
        if not webbrowser.open(f'http://127.0.0.1:{http.server_port}/#{token}'):
            sys.exit('No default browser. Run on a computer with a browser.')
        try:
            while job.snapshot()['phase'] in BUSY or time.monotonic()-job.updated<1800:
                http.handle_request()
        except KeyboardInterrupt:
            print('Closing the window. Any active deployment will finish before exit.')
        if job.file and job.snapshot()['phase'] not in BUSY:job.file.close()


if __name__=='__main__':main()
