"""Daily Mac maintenance for the five Cortex cross-build caches only."""
import argparse
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import time

ROOT = Path.home() / 'Library/Application Support/Cortex Case Updater'
AGE = ROOT / 'cache-age'
LABEL = 'com.kestrelcortex.cortex-case-cache'
DAYS = 14
CACHES = {
    'linux-arm64': 'cortex-desktop-linux:arm64',
    'linux-amd64': 'cortex-desktop-linux:amd64',
    'windows': 'cortex-desktop-windows:build',
    'windows-check': None,
    'updates-test': None,
}


def docker(*args):
    socket = Path.home() / '.docker/run/docker.sock'
    return subprocess.check_output(['docker', '--host', 'unix://' + str(socket), *args],
                                   text=True, timeout=180).strip()


def rotate(now):
    AGE.mkdir(parents=True, exist_ok=True, mode=0o700)
    if AGE.resolve() != AGE:
        raise RuntimeError('Unexpected cache state path')
    volumes = set(docker('volume','ls','--format','{{.Name}}').splitlines())
    images = set(docker('image','ls','--format','{{.Repository}}:{{.Tag}}').splitlines())
    for key, tag in CACHES.items():
        name = 'cortex-desktop-' + key
        marker = AGE / key
        if marker.is_symlink():
            continue
        volume = name in volumes
        image = tag in images
        if not volume and not image:
            marker.unlink(missing_ok=True)
            continue
        if volume and docker('volume','inspect','--format','{{.Driver}} {{.Options}}',name) != 'local map[]':
            continue
        # Give replacements a fresh grace period even after manual recreation.
        created = docker('volume','inspect','--format','{{.CreatedAt}}',name) if volume else ''
        ident = docker('image','inspect','--format','{{.Id}}',tag) if image else ''
        fingerprint = created + ' ' + ident
        if (not marker.exists() or marker.read_text() != fingerprint
                or (volume and docker('ps','-aq','--filter','volume='+name))
                or (image and docker('ps','-aq','--filter','ancestor='+tag))):
            marker.write_text(fingerprint)
            continue
        if now - marker.stat().st_mtime < DAYS * 86400:
            continue
        if volume:
            docker('volume','rm',name)
        if image and docker('image','inspect','--format','{{.Id}}',tag) == ident:
            docker('image','rm','--no-prune',tag)
        marker.unlink(missing_ok=True)


def install():
    target = ROOT / 'bin/desktop_cache.py'
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    shutil.copyfile(__file__, target)
    plist = Path.home() / 'Library/LaunchAgents' / (LABEL + '.plist')
    plist.parent.mkdir(exist_ok=True)
    plist.write_bytes(plistlib.dumps(dict(
        Label=LABEL, ProgramArguments=[sys.executable, '-I', str(target)],
        StartInterval=86400, RunAtLoad=True, ProcessType='Background',
        EnvironmentVariables={'PATH':'/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin'})))
    domain = 'gui/' + str(os.getuid())
    subprocess.run(['launchctl','bootout',domain+'/'+LABEL], stderr=subprocess.DEVNULL)
    subprocess.run(['launchctl','bootstrap',domain,plist],check=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--install', action='store_true')
    args = parser.parse_args()
    os.umask(0o077)
    if sys.platform != 'darwin':
        sys.exit('Mac only')
    if args.install:
        install()
    elif (Path.home()/'.docker/run/docker.sock').is_socket() and not os.getenv('DOCKER_HOST'):
        rotate(time.time())
