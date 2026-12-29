"""Publish one verified public build to the existing Hangzhou OTA mirror and website."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import time
from http.client import IncompleteRead
from urllib.request import Request, build_opener
import sys
from urllib.error import HTTPError
from urllib.parse import urlsplit
from uuid import uuid4
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from engine import VERSION
from first_launch import INTRO_URL
from update_service import (_UpdateRedirects, DEFAULT_MIRROR, LEGACY_MIRROR, MANIFEST_FILE, SIGNATURE_FILE, _get, _read,
                            _mirror_release, _verify_manifest, version_tuple)

BASE = DEFAULT_MIRROR
HOST = 'root@' + urlsplit(BASE).hostname
REMOTE = '/srv/vt-studio-ota/stable'
SLUG = urlsplit(INTRO_URL).path.rstrip('/').split('/')[-1]
SITE = ROOT / 'website' / 'vt-studio'


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def verify_stream(stream, size, digest):
    checksum = sha256()
    count = 0
    for block in iter(lambda: stream.read(1024 * 1024), b''):
        count += len(block)
        require(count <= size, 'Unexpected package size')
        checksum.update(block)
    require(count == size and checksum.hexdigest() == digest, 'ZIP size or hash mismatch')


def public_build(key):
    folder = ROOT / 'release' / f'{VERSION}-public-ota'
    smoke = ROOT / 'verification' / folder.name / 'portable_smoke.json'
    report = json.loads(smoke.read_bytes())
    require(report['tool_version'] == VERSION and report['status'] == 'passed'
            and report['frozen'] and report['station_cad_library'] is False, 'Public build not verified')
    require(report.get('product_name') == 'VA Toolkit', 'Unexpected product')
    alias = f'VTStudioToolbox-{VERSION}-windows-x64.zip'
    portable = folder / f'VAToolkit-{VERSION}-windows-x64.zip'
    with zipfile.ZipFile(portable) as z:
        for name in z.namelist():
            path = '/' + name.replace(chr(92), '/').lower()
            require(not any(part in path for part in ('/station-cad/', '/secrets/', '/verification/',
                '/diagnostics/', '/.git/', '/outputs/', '/.env', '/training/', '/va-glue-', '/va-defects-')) and not path.endswith(
                ('.sol', '.pem', '.key', '.mfs', '.mfa', '.pfx', '.sldprt', '.sldasm', '.slddrw',
                 '.jks', '.keystore', '.vtmodels.gz', '.slddrt', '.log', '.safetensors', '.ckpt', '.pt', '.pth')),
                f'Private asset in public archive: {name}')
    manifest, sig = folder / MANIFEST_FILE, folder / SIGNATURE_FILE
    raw = manifest.read_bytes()
    meta = json.loads(raw)
    download = meta['portable']
    require(meta['filename'] == alias and meta['sha256'] == download['sha256']
            and meta['size'] == download['size'], 'Expected a single VA Toolkit archive')
    require(download['filename'] == portable.name, 'Wrong portable archive')
    with portable.open('rb') as f:
        verify_stream(f, download['size'], download['sha256'])
    if not sig.exists():
        subprocess.run([sys.executable, ROOT / 'packaging/sign-update.py', manifest, '--key', key], check=True)
    require(raw == manifest.read_bytes(), 'Manifest changed during signing')
    version, filename, size, digest = _verify_manifest(raw, sig.read_bytes())
    require(version == VERSION and filename == portable.name, 'Wrong signed build')
    return alias, manifest, sig, size, digest, portable, download


def site_command(exe, *args):
    result = subprocess.run([exe, *args, '--json'], stdout=subprocess.PIPE)
    reply = json.loads(result.stdout)
    require(result.returncode == 0 and reply['ok'], str(reply.get('error')))
    return reply['data']


def website(exe, download):
    sites = site_command(exe, 'list', '--status', 'live')['sites']
    require(any(s['slug'] == SLUG and urlsplit(s['url']).hostname == urlsplit(BASE).hostname
                for s in sites), 'Original site not found on the configured server')
    index = SITE / 'index.html'
    html = index.read_text('utf-8')
    old = re.search(r'class="version">(\d+\.\d+\.\d+) ', html).group(1)
    require(version_tuple(old) <= version_tuple(VERSION), 'Website already ahead')
    if old != VERSION:
        html = html.replace(f'v={old}"', f'v={VERSION}"').replace(f'{old} 便携版', f'{VERSION} 便携版')
        html = html.replace(f'{LEGACY_MIRROR}/{old}/VAToolkit-', f'{BASE}/{old}/VAToolkit-')
        html = html.replace(f'{BASE}/{old}/VAToolkit-{old}-', f'{BASE}/{VERSION}/VAToolkit-{VERSION}-')
    require(html.count(f'href="{download}"') == 2, 'Review both website download links')
    index.write_text(html, 'utf-8')

    def published():
        with _get(INTRO_URL, INTRO_URL.rstrip('/')) as response:
            return response.read(2_000_000).decode('utf-8').replace('\r\n', '\n') == html

    if not published():
        site_command(exe, 'update', '--site', SLUG, '--source', SITE)
        require(published(), 'Check published page before retrying')


def publish(args):
    alias, manifest, sig, size, digest, portable, download = public_build(args.key)
    try:
        previous = _mirror_release(BASE, '0.0.0')
        require(previous and version_tuple(previous.version) <= version_tuple(VERSION), 'Mirror is ahead')
    except HTTPError as exc:
        # Bootstrap only a genuinely absent channel. Never replace a broken manifest or signature.
        if not args.initialize or exc.code != 404 or exc.url != f'{BASE}/{MANIFEST_FILE}':
            raise
        previous = None
    raw = manifest.read_bytes()
    if previous and previous.version == VERSION:
        require(previous.manifest == raw, 'Version already published with different contents')
    options = ['-o', 'BatchMode=yes', '-o', 'IdentitiesOnly=yes', '-o', 'StrictHostKeyChecking=yes',
               '-o', f'UserKnownHostsFile="{args.known_hosts.resolve().as_posix()}"', '-i', args.identity]

    def ssh(command):
        return subprocess.check_output(['ssh', *options, HOST, 'set -eu; ' + command]).decode().strip()

    # Use a private directory on the same filesystem, never a partial public ZIP.
    stage = '/srv/.vt-release-' + uuid4().hex
    target = f'{REMOTE}/{VERSION}'
    current = f'{REMOTE}/{MANIFEST_FILE}'
    if not previous:
        ssh(f'mkdir -p {REMOTE}; test ! -e {current}')
    if not previous or previous.version != VERSION:
        ssh(f'mkdir -m 700 {stage}; mkdir {stage}/files')
        try:
            if ssh(f'if test -d {target}; then echo exists; fi') != 'exists':
                print('Uploading', portable.name, size, flush=True)
                subprocess.run(['scp', *options, portable.name, sig.name, HOST + ':' + stage + '/files/'],
                               cwd=portable.parent, check=True)
                ssh(f'cd {stage}/files; ln {portable.name} {alias}; chmod 644 {portable.name} {sig.name}; '
                    f'echo "{digest}  {alias}" | sha256sum -c -; '
                    f'echo "{download["sha256"]}  {portable.name}" | sha256sum -c -; '
                    f'echo "{sha256(sig.read_bytes()).hexdigest()}  {sig.name}" | sha256sum -c -; '
                    f'mv -Tn {stage}/files {target}')
            subprocess.run(['scp', *options, manifest.name, HOST + ':' + stage + '/'], cwd=portable.parent, check=True)
            verify_public(alias, sig, size, digest, download)
            # Compare and swap under a shared release lock. A concurrent publisher wins.
            guard = (f'echo "{sha256(previous.manifest).hexdigest()}  {current}" | sha256sum -c -'
                     if previous else f'test ! -e {current}')
            ssh(f'exec 9>{REMOTE}.lock; flock -x 9; {guard}; '
                f'echo "{sha256(raw).hexdigest()}  {stage}/{manifest.name}" | sha256sum -c -; '
                f'chmod 644 {stage}/{manifest.name}; mv -T {stage}/{manifest.name} {current}')
        finally:
            ssh(f'rm -f {stage}/{manifest.name} {stage}/files/{alias} {stage}/files/{portable.name} {stage}/files/{sig.name}; '
                f'if test -d {stage}/files; then rmdir {stage}/files; fi; rmdir {stage}')
    else:
        verify_public(alias, sig, size, digest, download)
    live = _mirror_release(BASE, '0.0.0')
    require(live and live.manifest == raw, 'Check live manifest')
    print('Verified OTA', live.url, live.size, live.digest, flush=True)
    manual_url = f'{BASE}/{VERSION}/{portable.name}'
    print('Verified portable', manual_url, download['size'], download['sha256'], flush=True)
    website(args.site_manager, manual_url)
    print('Verified website', INTRO_URL)


def verify_public_zip(url, size, digest):
    """Check every byte in order, retrying only incomplete HTTPS ranges on slow links."""
    require(url.startswith(BASE + '/') and url.startswith('https://'), 'Unexpected public URL')
    block_size = 4 * 1024 * 1024

    def read_block(first):
        last = min(size, first + block_size) - 1
        length = last - first + 1
        request = Request(url, headers={'User-Agent': 'VAToolkit-Updater',
                                        'Range': f'bytes={first}-{last}', 'Accept-Encoding': 'identity'})
        for attempt in range(4):
            try:
                client = build_opener(_UpdateRedirects(lambda target: target == url))
                with client.open(request, timeout=45) as response:
                    require(response.status == 206 and
                            response.headers.get('Content-Range') == f'bytes {first}-{last}/{size}' and
                            response.headers.get('Content-Length') == str(length), 'Unexpected HTTPS range')
                    data = response.read(length + 1)
                    if len(data) != length:
                        raise OSError('Truncated ZIP range')
                    return data
            except HTTPError as exc:
                if exc.code not in (408, 429, 500, 502, 503, 504) or attempt == 3:
                    raise
            except (OSError, IncompleteRead):
                if attempt == 3:
                    raise
            time.sleep(2 ** attempt)
        raise RuntimeError('No response from the mirror')

    # map yields in request order. Bound outstanding buffers, including slow first blocks.
    checksum = sha256()
    count = 0
    with ThreadPoolExecutor(max_workers=3) as pool:
        while count < size:
            offsets = range(count, min(size, count + 6 * block_size), block_size)
            for data in pool.map(read_block, offsets):
                checksum.update(data)
                count += len(data)
            print(url.rsplit('/', 1)[1], count, '/', size, flush=True)
    require(count == size and checksum.hexdigest() == digest, 'Public ZIP size or hash mismatch')


def verify_public(filename, sig, size, digest, download):
    prefix = f'{BASE}/{VERSION}/'
    require(_read(prefix + sig.name, 64, BASE) == sig.read_bytes(), 'Public signature mismatch')
    print('Verifying full HTTPS download', flush=True)
    # Both URLs must work over HTTPS before changing latest.json.
    def check(name):
        print('Checking', name, flush=True)
        verify_public_zip(prefix + name, size, digest)
        print('Verified', name, flush=True)

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(check, (filename, download['filename'])))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('key', 'identity', 'known-hosts', 'site-manager'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--initialize', action='store_true', help='Allow creation of the empty stable channel')
    publish(parser.parse_args())
