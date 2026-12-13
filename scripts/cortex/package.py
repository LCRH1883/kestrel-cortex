"""Offline server update. Sign metadata including the SHA256 of an opaque Docker archive.

Only the build machine needs a private key. An installer trusts an independently
provisioned public key. An upload can never supply a replacement verification key.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import tarfile

MAGIC = b'CORTEX-CASE-1\n'
LIMIT = 6 * 1024**3
SHA = r'[a-f0-9]{40}'
DIGEST = r'sha256:[a-f0-9]{64}'
VERSION = r'(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}'
ROLES = ('server', 'web')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def version(text):
    require(isinstance(text, str) and re.fullmatch(VERSION, text), 'Invalid version.')
    return tuple(map(int, text.split('.')))


def validate(data):
    require(isinstance(data, dict) and set(data) == {
        'product', 'platform', 'version', 'revision', 'payload', 'bytes', *ROLES
    }, 'Unexpected package metadata.')
    require(data['product'] == 'cortex-case' and data['platform'] == 'linux/amd64',
            'Choose a Cortex Case server package for Linux AMD64.')
    version(data['version'])
    for key, pattern in [('revision', SHA), ('payload', DIGEST), ('server', DIGEST), ('web', DIGEST)]:
        require(isinstance(data[key], str) and re.fullmatch(pattern, data[key]), 'Invalid release identity.')
    require(type(data['bytes']) is int and 0 < data['bytes'] <= LIMIT, 'Invalid archive size.')


def keypair(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    private, public = directory/'signing.pem', directory/'publisher.pem'
    require(not private.exists() and not public.exists(), 'Keys already exist. Refusing to overwrite.')
    with private.open('xb') as key:
        os.fchmod(key.fileno(), 0o600)
        subprocess.run(['openssl', 'genrsa', '3072'], stdout=key, stderr=subprocess.DEVNULL, check=True)
    with public.open('xb') as key:
        subprocess.run(['openssl', 'rsa', '-pubout', '-in', private], stdout=key, check=True,
                       stderr=subprocess.DEVNULL)


def digest(stream):
    h = hashlib.sha256()
    for block in iter(lambda: stream.read(2**20), b''):
        h.update(block)
    return 'sha256:' + h.hexdigest()


def pack(archive, output, key, version_text, revision, server, web):
    with archive.open('rb') as stream:
        meta = dict(product='cortex-case', platform='linux/amd64', version=version_text,
                    revision=revision, server=server, web=web, bytes=archive.stat().st_size,
                    payload=digest(stream))
        validate(meta)
        body = json.dumps(meta, sort_keys=True, separators=(',', ':')).encode()
        signature = subprocess.check_output(['openssl', 'dgst', '-sha256', '-sign', key], input=body)
        stream.seek(0)
        with tempfile.NamedTemporaryFile(dir=output.parent) as tmp:
            tmp.write(MAGIC + len(signature).to_bytes(2,'big') + signature + body + b'\n')
            shutil.copyfileobj(stream, tmp, 2**20)
            tmp.flush()
            os.link(tmp.name, output)


def verify(stream, key):
    stream.seek(0)
    require(stream.read(len(MAGIC)) == MAGIC, 'Choose a signed .cortex server package.')
    size = int.from_bytes(stream.read(2), 'big')
    require(256 <= size <= 1024, 'Invalid signature size.')
    with tempfile.NamedTemporaryFile() as sig:
        sig.write(stream.read(size))
        sig.flush()
        body = stream.readline(4096)
        require(body.endswith(b'\n'), 'Invalid package header.')
        result = subprocess.run(['openssl', 'dgst', '-sha256', '-verify', key, '-signature', sig.name],
                                input=body[:-1], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    require(result.returncode == 0, 'Signature rejected. Use a package from your trusted publisher.')
    meta = json.loads(body)
    validate(meta)
    offset = stream.tell()
    require(digest(stream) == meta['payload'] and stream.tell()-offset == meta['bytes'],
            'Upload is incomplete or damaged. Please try again.')
    stream.seek(offset)
    return meta


def refs(sha):
    require(re.fullmatch(SHA, sha), 'Invalid release revision.')
    return ['cortex-case/' + role + ':' + sha[:12] for role in ROLES]


def image_ids(images, sha):
    ids = []
    with tarfile.open(images, 'r:gz') as tar:
        records = json.load(tar.extractfile('manifest.json'))
        require(len(records)==2, 'Expected exactly two images.')
        for name in refs(sha):
            record, = [r for r in records if name in [v.removeprefix('docker.io/') for v in r['RepoTags']]]
            with tar.extractfile(record['Config']) as config:
                ids.append(digest(config))
    return ids


def export_images(src, sha, engine):
    names = refs(sha)
    if engine == 'podman':
        names = ['docker.io/' + tag for tag in names]
    for name, suffix in zip(names, ('','.web')):
        recipe = src/('build/legal/Dockerfile'+suffix)
        if engine == 'podman':
            # Rootless Podman may have no unqualified search registries.
            dockerfile = recipe.read_text().replace('FROM --platform=$BUILDPLATFORM ', 'FROM ')
            recipe.write_text(re.sub(r'(?m)^FROM ([a-z0-9-]+:)',r'FROM docker.io/library/\g<1>',dockerfile))
        cmd = [engine,'build','--platform','linux/amd64'] if engine == 'podman' else [engine,'buildx','build','--load','--platform','linux/amd64']
        if engine == 'podman':
            cmd += ['--layers','--format','docker']
        subprocess.run([*cmd,'--build-arg','REQUIREMENTS=requirements.txt','--build-arg','GIT_COMMIT='+sha,
                        '--label','org.opencontainers.image.revision='+sha,
                        '-f', str(recipe), '-t', name, '.'], cwd=src, check=True)
    images = src/'images.tar.gz'
    save = [engine,'save'] + (['-m'] if engine=='podman' else ['--platform','linux/amd64'])
    with images.open('wb') as raw, subprocess.Popen([*save,*names], stdout=subprocess.PIPE) as proc:
        subprocess.run([shutil.which('pigz') or 'gzip','-1'], stdin=proc.stdout, stdout=raw, check=True)
        require(proc.wait()==0, 'Image export failed.')
    return images


def build(root, out, key, engine):
    require(not subprocess.check_output(['git','status','--porcelain','--untracked-files=no'], cwd=root),
            'Commit your changes before packaging.')
    sha = subprocess.check_output(['git','rev-parse','HEAD'], cwd=root, text=True).strip()
    ver = subprocess.check_output(['git', 'show', sha+':apps/legal/VERSION'], cwd=root, text=True).strip()
    version(ver)
    out.mkdir(parents=True, exist_ok=True)
    result = out/f'Cortex-Case-{ver}-linux-amd64.cortex'
    require(not result.exists(), 'Output already exists. Choose a new version or output directory.')
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp)
        # Never send a developer checkout, secrets or .git to a container builder.
        with subprocess.Popen(['git','archive',sha], cwd=root, stdout=subprocess.PIPE) as archive:
            subprocess.run(['tar','-xf','-'], stdin=archive.stdout, cwd=src, check=True)
            require(archive.wait()==0, 'Cannot export this revision.')
        images = export_images(src, sha, engine)
        ids = image_ids(images,sha)
        pack(images,result,key,ver,sha,*ids)
    print(result)


def loaded_id(name):
    # Docker Desktop's image ID may be the manifest digest. Compare the Linux
    # config digest, the same identity used by Docker on TrueNAS.
    with subprocess.Popen(['docker', 'save', '--platform', 'linux/amd64', name],
                          stdout=subprocess.PIPE) as export:
        raw = subprocess.check_output(['tar', '-xOf', '-', 'manifest.json'], stdin=export.stdout)
        require(export.wait() == 0, 'Cannot inspect the loaded image.')
    row, = json.loads(raw)
    match = re.search(r'(?:^|/)([0-9a-f]{64})(?:[.]json)?$', row['Config'])
    require(match, 'Missing image configuration digest.')
    return 'sha256:' + match[1]


if __name__ == '__main__':
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=['keygen','build','verify','images'])
    p.add_argument('path',type=Path)
    p.add_argument('--keys',type=Path,default=Path.home()/'.config/cortex-release')
    p.add_argument('--engine',choices=['docker','podman'],default='docker')
    args=p.parse_args()
    if args.action=='keygen':
        keypair(args.path)
    elif args.action=='build':
        build(Path(__file__).resolve().parents[2],args.path.resolve(),args.keys.resolve()/'signing.pem',args.engine)
    else:
        with args.path.open('rb') as f:
            manifest=verify(f,args.keys/'publisher.pem')
            print('Verified Cortex Case',manifest['version'])
            if args.action=='images':
                with subprocess.Popen(['docker','load','--quiet'],stdin=subprocess.PIPE) as proc:
                    with proc.stdin:
                        shutil.copyfileobj(f,proc.stdin,1024*1024)
                    require(proc.wait()==0,'Docker could not load these images.')
                for role,name in zip(ROLES,refs(manifest['revision'])):
                    require(loaded_id(name)==manifest[role],'Loaded image identity mismatch.')
                    print(role, name)
