"""Retain the two newest complete local Cortex Case releases and the installed version."""
import argparse
from dataclasses import dataclass
import os
from pathlib import Path
import plistlib
import re
import subprocess
import sys

import package

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / 'dist/cortex'
INSTALLED = Path('/Applications/Cortex Case.app/Contents/Info.plist')
FOLDER = re.compile(rf'({package.VERSION})-([a-f0-9]{{8,40}})')
SERVER = re.compile(rf'Cortex-Case-({package.VERSION})-linux-amd64\.cortex')
KIT = ('installer.py', 'server_agent.py', 'enable_settings.py', 'nas_connection.py',
       'package.py', 'installer.html', 'nas.sh', 'publisher.pem')


@dataclass
class Release:
    version: str
    revision: str
    folder: Path
    files: list

    def remove(self):
        for path in self.files:
            path.unlink()
        if self.folder != OUTPUT:
            (self.folder / 'Server Updater').rmdir()
            self.folder.rmdir()


def regular(path):
    return not path.is_symlink() and path.is_file() and path.stat().st_size > 0


def matches_archive(update, archive, sig):
    """Check the complete wrapper written by desktop-package.sh before counting a pair."""
    size = sig.stat().st_size
    if size > 4096 or update.stat().st_size != archive.stat().st_size + size + 4:
        return False
    with update.open('rb') as packed, archive.open('rb') as source:
        for chunk in iter(lambda: source.read(1024**2), b''):
            if packed.read(len(chunk)) != chunk:
                return False
        return packed.read(size + 5) == sig.read_bytes() + size.to_bytes(4, 'big')


def complete(folder, ver, key):
    """Recognize only files produced by release server and desktop-install."""
    server = folder / f'Cortex-Case-{ver}-linux-amd64.cortex'
    archive = folder / f'CORTEX-CASE-{ver}.app.tar.gz'
    sig = archive.with_suffix('.gz.sig')
    update = folder / f'CORTEX-CASE-{ver}.cortexmac'
    dmg = folder / f'Cortex-Case-{ver}-arm64.dmg'
    files = [server, archive, sig, update, dmg]
    if not all(map(regular, files)):
        return None
    if not matches_archive(update, archive, sig):
        return None
    if folder != OUTPUT:
        # A version directory is disposable only when its entire contents match.
        kit = folder / 'Server Updater'
        launcher = folder / 'Open Server Updater.command'
        if kit.is_symlink() or not kit.is_dir() or set(folder.iterdir()) != {*files, kit, launcher}:
            return None
        kit_files = [kit / name for name in KIT]
        if set(kit.iterdir()) != set(kit_files) or not all(map(regular, [launcher, *kit_files])):
            return None
        if (kit / 'publisher.pem').read_bytes() != key.read_bytes():
            return None
        files.extend([launcher, *kit_files])
    with server.open('rb') as stream:
        meta = package.verify(stream, key)
    if meta['version'] != ver or (folder != OUTPUT and not meta['revision'].startswith(folder.name.split('-')[1])):
        raise ValueError(f'Package identity does not match {server}')
    return Release(ver, meta['revision'], folder, files)


def releases(key):
    for path in OUTPUT.iterdir():
        if path.is_symlink():
            continue
        match = FOLDER.fullmatch(path.name)
        if match and path.is_dir():
            release = complete(path, match[1], key)
        elif (match := SERVER.fullmatch(path.name)) and path.is_file():
            release = complete(OUTPUT, match[1], key)
        else:
            continue
        if release:
            yield release


def command(*args):
    return subprocess.check_output(args, cwd=ROOT, text=True, timeout=30).strip()


def docker_desktop():
    # Never follow a remote Docker context or environment override.
    if sys.platform != 'darwin' or os.getenv('DOCKER_HOST') or os.getenv('CORTEX_ENGINE', 'docker') != 'docker':
        return None
    socket = Path.home() / '.docker/run/docker.sock'
    if not socket.is_socket() or command('docker', 'context', 'show') != 'desktop-linux':
        return None
    host = f'unix://{socket}'
    if command('docker', 'context', 'inspect', 'desktop-linux', '--format', '{{.Endpoints.docker.Host}}') != host:
        return None
    return ('docker', '--host', host)


def old_images(docker, previous, installed):
    tags = command(*docker, 'image', 'ls', '--format', '{{.Repository}}:{{.Tag}}')
    for tag in sorted(set(tags.splitlines())):
        if not re.fullmatch(r'cortex-case/(server|web):[0-9a-f]{12}', tag):
            continue
        revision = command(*docker, 'image', 'inspect', tag, '--format',
                           '{{index .Config.Labels "org.opencontainers.image.revision"}}')
        if not re.fullmatch(package.SHA, revision) or tag not in package.refs(revision):
            continue
        # Only older builds from the same history, including ones predating dist/cortex.
        if subprocess.run(['git', 'merge-base', '--is-ancestor', revision, previous.revision],
                          cwd=ROOT, stderr=subprocess.DEVNULL).returncode:
            continue
        ver = command('git', 'show', revision + ':apps/legal/VERSION')
        if ver == installed or package.version(ver) >= package.version(previous.version):
            continue
        if not command(*docker, 'ps', '-aq', '--filter', 'ancestor=' + tag):
            yield tag


def cleanup(key, apply=False, after_build=None):
    if OUTPUT.parent.is_symlink() or OUTPUT.is_symlink() or not OUTPUT.is_dir():
        return
    if after_build is not None:
        after_build = after_build.absolute()
        if after_build != OUTPUT and (after_build.parent != OUTPUT or not FOLDER.fullmatch(after_build.name)):
            return
        if after_build.is_symlink():
            return
    builds = list(releases(key))
    builds.sort(key=lambda item: package.version(item.version), reverse=True)
    versions = [item.version for item in builds]
    if len(versions) < 2:
        return
    if len(set(versions)) != len(builds):
        print('Skipping cleanup because there are duplicate release versions.')
        return
    if after_build is not None and (builds[0].folder != after_build or
                                    builds[0].revision != command('git', 'rev-parse', 'HEAD')):
        return
    installed = None
    if INSTALLED.exists():
        with INSTALLED.open('rb') as stream:
            installed = plistlib.load(stream)['CFBundleShortVersionString']
        package.version(installed)
    print('Keeping releases', ', '.join(versions[:2]), 'and any installed Mac version.')
    for item in builds[2:]:
        if item.version == installed:
            continue
        size = sum(path.stat().st_size for path in item.files)
        print('Removing' if apply else 'Would remove', item.version, f'({size:,} bytes)', item.folder)
        if apply:
            item.remove()
    docker = docker_desktop()
    if docker:
        for tag in old_images(docker, builds[1], installed):
            print('Removing' if apply else 'Would remove', tag)
            if apply:
                command(*docker, 'image', 'rm', '--no-prune', tag)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--keys', type=Path, required=True)
    parser.add_argument('--apply', action='store_true', help='perform the listed deletions')
    parser.add_argument('--after-build', type=Path)
    args = parser.parse_args()
    cleanup(args.keys / 'publisher.pem', args.apply, args.after_build)
