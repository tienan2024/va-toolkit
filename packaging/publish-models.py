"""Publish only encrypted model files. The download code and signing key stay local."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.error import HTTPError
from urllib.parse import urlsplit
from uuid import uuid4

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.serialization import load_pem_private_key

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import model_library as library
from update_service import MANIFEST_FILE, SIGNATURE_FILE, _read, version_name, version_tuple

HOST = 'root@' + urlsplit(library.BASE).hostname
REMOTE = '/srv/vt-studio-ota/models'
CODE = ROOT / 'secrets' / 'station-model-code.txt'


def prepare(version, minimum, signing_key):
    count = library.validate_library(library.BUNDLED)
    directory = ROOT / 'release' / 'models' / version
    directory.mkdir(parents=True, exist_ok=True)
    manifest = directory / MANIFEST_FILE
    if not CODE.is_file():
        raise SystemExit('Shared code file missing. Verify publisher secrets before continuing.')
    key = bytes.fromhex(CODE.read_text('ascii').strip().replace('-', ''))
    if len(key) != 16:
        raise SystemExit('Expected a random 128-bit code')
    if not manifest.exists():
        files = {}
        for name in library.FILES:
            data = (library.BUNDLED / name).read_bytes()
            nonce = os.urandom(12)
            ciphertext = AESGCM(key).encrypt(nonce, data, name.encode())
            (directory / (name + '.bin')).write_bytes(ciphertext)
            files[name] = dict(size=len(data), sha256=sha256(data).hexdigest(), nonce=nonce.hex())
        raw = json.dumps(dict(schema=library.SCHEMA, version=version, minimum=minimum, models=count,
                              key_id=sha256(key).hexdigest(), files=files), indent=2).encode()
        signature = load_pem_private_key(signing_key.read_bytes(), password=None).sign(raw)
        library.parse_release(raw, signature)
        (directory / SIGNATURE_FILE).write_bytes(signature)
        manifest.write_bytes(raw)
    info = library.parse_release(manifest.read_bytes(), (directory / SIGNATURE_FILE).read_bytes())
    if info.version != version or info.minimum != minimum or info.key_id != sha256(key).hexdigest():
        raise SystemExit('Model release already exists with different settings')
    for name in library.FILES:
        data = library.decrypt(info, name, key, (directory / (name + '.bin')).read_bytes())
        if data != (library.BUNDLED / name).read_bytes():
            raise SystemExit('Model file changed. Bump the model version before publishing.')
    return directory, info, key


def publish(args):
    version = version_name(args.version)
    previous = None
    try:
        previous = library.latest()
    except HTTPError as exc:
        if exc.code != 404 or not exc.url.endswith('/' + MANIFEST_FILE):
            raise
    directory, info, key = prepare(version, version_name(args.minimum), args.key)
    if previous and (version_tuple(previous.version) > version_tuple(version)
                     or previous.version == version and previous.raw != info.raw):
        raise SystemExit('Refusing downgrade or replacement of a published model version')
    options = ['-o', 'BatchMode=yes', '-o', 'IdentitiesOnly=yes', '-o', 'StrictHostKeyChecking=yes',
               '-o', f'UserKnownHostsFile="{args.known_hosts.resolve().as_posix()}"', '-i', args.identity]

    def ssh(command):
        return subprocess.check_output(['ssh', *options, HOST, 'set -eu; ' + command]).decode().strip()

    stage = '/srv/.va-models-' + uuid4().hex
    target = f'{REMOTE}/{version}'
    current = f'{REMOTE}/{MANIFEST_FILE}'
    blobs = [name + '.bin' for name in library.FILES] + [SIGNATURE_FILE]
    ssh(f'mkdir -p {REMOTE}; mkdir -m 700 {stage}; mkdir {stage}/files')
    try:
        if ssh(f'if test -d {target}; then echo exists; fi') != 'exists':
            print('Uploading encrypted models', version, info.size, flush=True)
            subprocess.run(['scp', *options, *blobs, HOST + ':' + stage + '/files/'], cwd=directory, check=True)
            checks = ''.join(f'echo "{sha256((directory / f).read_bytes()).hexdigest()}  {f}" | sha256sum -c -; '
                             for f in blobs)
            ssh(f'cd {stage}/files; chmod 644 {" ".join(blobs)}; {checks} mv -Tn {stage}/files {target}')
        sig = _read(f'{library.BASE}/{version}/{SIGNATURE_FILE}', 64, library.BASE)
        if sig != info.signature:
            raise SystemExit('Wrong online signature')
        for name in library.FILES:
            library.fetch_file(info, name, key, lambda _: None)
            print('HTTPS verified', name, flush=True)
        if not previous or previous.version != version:
            subprocess.run(['scp', *options, MANIFEST_FILE, HOST + ':' + stage + '/'], cwd=directory, check=True)
            check = (f'echo "{sha256(previous.raw).hexdigest()}  {current}" | sha256sum -c -'
                     if previous else f'test ! -e {current}')
            ssh(f'exec 9>{REMOTE}.lock; flock -x 9; {check}; '
                f'echo "{sha256(info.raw).hexdigest()}  {stage}/{MANIFEST_FILE}" | sha256sum -c -; '
                f'chmod 644 {stage}/{MANIFEST_FILE}; mv -T {stage}/{MANIFEST_FILE} {current}')
        if library.latest().raw != info.raw:
            raise SystemExit('Check the online model manifest')
        print('Verified model library', version, info.count, library.BASE)
    finally:
        paths = ' '.join(stage + '/files/' + name for name in blobs)
        ssh(f'rm -f {stage}/{MANIFEST_FILE} {paths}; '
            f'if test -d {stage}/files; then rmdir {stage}/files; fi; rmdir {stage}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('version')
    parser.add_argument('--minimum', default='8.2.1')
    for name in ('key', 'identity', 'known-hosts'):
        parser.add_argument('--' + name, type=Path, required=True)
    publish(parser.parse_args())
