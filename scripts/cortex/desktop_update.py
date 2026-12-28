"""Sign a built Windows or Linux desktop package as one update file for Settings > Updates.

The result is the installer or package, then the Tauri signature and its length, like the Mac's .cortexmac file.
The app trusts the file name inside the signature, so product, version, system and processor are all signed.
Build the package first, with the publisher's public key in TAURI_UPDATER_PUBKEY. Run on macOS or Linux.
"""
import argparse
import base64
import io
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile

from package import require, version

ROOT = Path(__file__).resolve().parents[2]
TAURI = ROOT / 'apps/legal/desktop/node_modules/.bin/tauri'
LIMIT = 1024**3  # The app reads the whole file and refuses a larger one.
ENDINGS = {'exe': 'cortexwin', 'AppImage': 'cortexlinux', 'deb': 'cortexlinux'}
PROCESSORS = {'x64': 'x86_64', 'amd64': 'x86_64', 'arm64': 'aarch64'}
ELF_MACHINES = {62: 'x86_64', 183: 'aarch64'}


def deb_control(path):
    """The fields of a .deb's control file. A .deb is an ar archive with a compressed tar inside."""
    with path.open('rb') as f:
        require(f.read(8) == b'!<arch>\n', 'This is not a .deb package.')
        while header := f.read(60):
            size = int(header[48:58])
            if header[:16].strip().rstrip(b'/').startswith(b'control.tar'):
                with tarfile.open(fileobj=io.BytesIO(f.read(size))) as tar:
                    member, = [m for m in tar.getmembers() if m.name.removeprefix('./') == 'control']
                    text = tar.extractfile(member).read().decode()
                return dict(re.findall(r'(?m)^([A-Za-z-]+): *(.*)$', text))
            f.seek(size + size % 2, 1)
    raise ValueError('This .deb has no control file.')


def holds_text(path, text):
    """Windows keeps version text as UTF-16. Read in blocks that overlap."""
    needle = text.encode('utf-16-le')
    tail = b''
    with path.open('rb') as f:
        while block := f.read(2**20):
            if needle in tail + block:
                return True
            tail = block[-len(needle):]
    return False


def describe(path, expected):
    """The system, processor and ending of a package that holds exactly this version of Cortex Case."""
    version(expected)
    require(path.is_file() and 0 < path.stat().st_size < LIMIT - 20000, 'The package is missing, empty or too large.')
    with path.open('rb') as f:
        head = f.read(64)
    if path.name.endswith('.deb'):
        control = deb_control(path)
        require(control.get('Package') == 'cortex-case', 'This .deb is not Cortex Case.')
        require(control.get('Version') == expected, 'This .deb holds another version.')
        system, processor, ending = 'linux', PROCESSORS.get(control.get('Architecture')), 'deb'
    elif path.name.endswith('.AppImage'):
        require(head[:4] == b'\x7fELF' and head[8:11] == b'AI\x02', 'This is not an AppImage.')
        require(f'_{expected}_' in path.name, 'The name of this AppImage has another version.')
        system, processor, ending = 'linux', ELF_MACHINES.get(int.from_bytes(head[18:20], 'little')), 'AppImage'
    elif match := re.fullmatch(r'.*_([^_]+)_([a-z0-9]+)-setup\.exe', path.name):
        # The installer itself is a small 32-bit program for every processor, so only its name says which.
        require(head[:2] == b'MZ', 'This is not a Windows installer.')
        require(match[1] == expected and holds_text(path, expected), 'This installer holds another version.')
        system, processor, ending = 'windows', PROCESSORS.get(match[2]), 'exe'
    else:
        raise ValueError('Choose a .deb, an .AppImage or a ...-setup.exe built for Cortex Case.')
    require(processor, 'This package is for a processor the updates do not support.')
    return system, processor, ending


def sign(path, key, version_text):
    """Tauri's own signing tool. Keys in the environment must not take the place of the given one."""
    env = {k: v for k, v in os.environ.items() if not k.startswith('TAURI_')}
    subprocess.run([TAURI, 'signer', 'sign', '-f', key, '--app-version', version_text, '--password', '', path],
                   env=env, stdout=subprocess.DEVNULL, check=True)
    signature = Path(f'{path}.sig').read_bytes().strip()
    comment = base64.b64decode(signature, validate=True).decode().splitlines()[2]
    require({f'file:{path.name}', f'version:{version_text}'} <= set(comment.split('\t')),
            'The signature does not name this package and version.')
    return signature


def pack(artifact, out, key, version_text):
    system, processor, ending = describe(artifact, version_text)
    require(key.is_file(), 'There is no desktop signing key in this folder.')
    out.mkdir(parents=True, exist_ok=True)
    signed_name = f'CORTEX-CASE-{version_text}-{system}-{processor}.{ending}'
    result = out / f'CORTEX-CASE-{version_text}-{system}-{processor}-{ending}.{ENDINGS[ending]}'
    require(not result.exists(), 'This update file already exists. Use an empty output folder.')
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        copy = Path(tmp) / signed_name
        shutil.copyfile(artifact, copy)
        signature = sign(copy, key, version_text)
        with copy.open('ab') as f:
            f.write(signature + len(signature).to_bytes(4, 'big'))
        copy.chmod(0o644)
        os.link(copy, result)  # Refuses to replace a file that appeared meanwhile.
    return result


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('artifact', type=Path)
    p.add_argument('out', type=Path)
    p.add_argument('--keys', type=Path, required=True)
    args = p.parse_args()
    current = (ROOT / 'apps/legal/VERSION').read_text().strip()
    try:
        print(pack(args.artifact.resolve(), args.out.resolve(), args.keys.resolve() / 'desktop.key', current))
    except ValueError as problem:
        raise SystemExit(str(problem))
