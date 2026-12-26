"""Signed station resources. A running drawing always uses one coherent directory."""
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path, PureWindowsPath
from resource_paths import RESOURCE_ROOT
import re
import shutil
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import uuid4
from zipfile import ZipFile

from update_service import (LEGACY_MIRROR, MANIFEST_FILE, SIGNATURE_FILE, UpdateError,
                            _get, _read, update_root, verify_signature, version_name, version_tuple)

BASE = LEGACY_MIRROR + '/models'
BUNDLED = RESOURCE_ROOT / 'assets' / 'station-cad'
FILES = ('cv1.vtmodels.gz', 'cv1-parts.zip', 'installation-a4.slddrt', 'catalog.zip')
SCHEMA = 'va-station-library/1'
LIMIT = 512 * 1024**2


@dataclass(frozen=True)
class LibraryRelease:
    version: str
    minimum: str
    count: int
    key_id: str
    files: dict
    raw: bytes
    signature: bytes

    @property
    def size(self):
        return sum(row['size'] + 16 for row in self.files.values())


def parse_release(raw, signature):
    verify_signature(raw, signature, station_library=True)
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get('schema') != SCHEMA:
        raise UpdateError('模型库清单格式错误。')
    version = version_name(data.get('version'))
    minimum = version_name(data.get('minimum'))
    files, count = data.get('files'), data.get('models')
    if (type(count) is not int or not 0 < count <= 5000
            or not isinstance(files, dict) or set(files) != set(FILES)):
        raise UpdateError('模型库文件列表不完整。')
    key_id = data.get('key_id')
    if not isinstance(key_id, str) or not re.fullmatch('[a-f0-9]{64}', key_id):
        raise UpdateError('模型库下载码标识无效。')
    for item in files.values():
        if (not isinstance(item, dict) or type(item.get('size')) is not int
                or not 0 < item['size'] <= LIMIT
                or not re.fullmatch('[a-f0-9]{24}', str(item.get('nonce', '')))
                or not re.fullmatch('[a-f0-9]{64}', str(item.get('sha256', '')))):
            raise UpdateError('模型库大小或摘要错误。')
    release = LibraryRelease(version, minimum, count, key_id, files, raw, signature)
    if release.size > LIMIT:
        raise UpdateError('模型库超过本版容量限制。')
    return release


def latest():
    raw = _read(f'{BASE}/{MANIFEST_FILE}', 65536, BASE)
    # The only unsigned field used for routing is a normalized numeric version.
    version = version_name(json.loads(raw)['version'])
    return parse_release(raw, _read(f'{BASE}/{version}/{SIGNATURE_FILE}', 64, BASE))


def file_matches(path, item):
    if not path.is_file() or path.stat().st_size != item['size']:
        return False
    digest = sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024**2), b''):
            digest.update(block)
    return digest.hexdigest() == item['sha256']


def validate_library(folder):
    """Check the meshes, native part IDs and their entire reference graph before activation."""
    from station_cad import load_library, load_stock
    base = load_library(folder / FILES[0])
    stock = load_stock(folder / FILES[3])
    for name, models in ((FILES[1], base.models), (FILES[3], stock)):
        with ZipFile(folder / name) as archive:
            spec = json.loads(archive.read('parts.json'))
            references = spec['references']
            if (set(spec['models']) != set(models) or not models
                    or any(row['file'] not in references for row in spec['models'].values())):
                raise UpdateError('显示模型与原生零件编号不一致。')
            for part, deps in references.items():
                path = PureWindowsPath(part)
                if (path.anchor or '..' in path.parts or ':' in part
                        or path.suffix.lower() not in ('.sldprt', '.sldasm')
                        or not archive.getinfo(path.as_posix()).file_size
                        or any(dep not in references for dep in deps)):
                    raise UpdateError('原生零件路径或装配依赖无效。')
    if not (folder / FILES[2]).stat().st_size:
        raise UpdateError('安装工程图图框为空。')
    return len(base.models) + len(stock)


def storage():
    return update_root().parent / 'station-models'


@dataclass(frozen=True)
class Source:
    folder: Path
    version: str = ''
    damaged: bool = False


def current_source(root, app_version):
    # No network access here. Recheck the signed local receipt once per process.
    try:
        marker = root / 'current'
        if not marker.exists():
            return Source(BUNDLED)
        if marker.stat().st_size != 32:
            raise ValueError('Invalid marker')
        name = marker.read_text('ascii')
        if not re.fullmatch(r'[0-9a-f]{32}', name):
            raise ValueError('Invalid directory')
        folder = root / name
        if (folder / MANIFEST_FILE).stat().st_size > 65536 or (folder / SIGNATURE_FILE).stat().st_size != 64:
            raise ValueError('Invalid receipt')
        release = parse_release((folder / MANIFEST_FILE).read_bytes(), (folder / SIGNATURE_FILE).read_bytes())
        if version_tuple(app_version) < version_tuple(release.minimum):
            return Source(BUNDLED)
        if not all(file_matches(folder / f, release.files[f]) for f in FILES):
            raise ValueError('Invalid file')
        return Source(folder, release.version)
    except (UpdateError, OSError, ValueError, TypeError, KeyError):
        return Source(BUNDLED, damaged=True)


def decode_code(code, release):
    try:
        key = bytes.fromhex(code.strip().replace('-', ''))
    except ValueError:
        key = b''
    if len(key) != 16 or sha256(key).hexdigest() != release.key_id:
        raise UpdateError('下载码不正确，请重新复制完整下载码。')
    return key


def saved_code(root):
    try:
        import win32crypt
        return win32crypt.CryptUnprotectData((root / 'access.dat').read_bytes(), None, None, None, 1)[1]
    except Exception:
        return b''


def remember_code(root, key):
    import win32crypt
    protected = win32crypt.CryptProtectData(key, 'VA station library', None, None, None, 1)
    _atomic_write(root / 'access.dat', protected)


def _atomic_write(path, data):
    tmp = path.with_name(uuid4().hex + '.tmp')
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def decrypt(release, name, key, payload):
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    item = release.files[name]
    try:
        data = AESGCM(key).decrypt(bytes.fromhex(item['nonce']), payload, name.encode())
    except InvalidTag as exc:
        raise UpdateError('模型文件校验失败，请重试下载。') from exc
    if len(data) != item['size'] or sha256(data).hexdigest() != item['sha256']:
        raise UpdateError('模型文件与签名不符。')
    return data


def fetch_file(release, name, key, progress):
    expected = release.files[name]['size'] + 16
    buf = bytearray()
    with _get(f'{BASE}/{release.version}/{name}.bin', BASE) as response:
        while block := response.read1(128 * 1024):
            buf.extend(block)
            if len(buf) > expected:
                raise UpdateError('下载大小超出模型清单。')
            progress(len(buf))
    if len(buf) != expected:
        raise UpdateError('下载中断，请重试。')
    return decrypt(release, name, key, bytes(buf))


def install(release, key, app_version, root, progress, verifying, cancelled):
    """Validate privately, then atomically change just the pointer. Other instances keep their files."""
    from PySide6.QtCore import QLockFile
    release = parse_release(release.raw, release.signature)
    if version_tuple(app_version) < version_tuple(release.minimum):
        raise UpdateError(f'请先将工具箱升级到 {release.minimum} 或更高版本。')
    if sha256(key).hexdigest() != release.key_id:
        raise UpdateError('需要重新输入下载码。')
    root.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(root / 'install.lock'))
    lock.setStaleLockTime(0)  # A slow connection can legitimately take more than 30 seconds.
    if not lock.tryLock(0):
        raise UpdateError('另一个工具箱正在更新模型库。')
    try:
        current = current_source(root, app_version)
        if current.version and version_tuple(current.version) > version_tuple(release.version):
            raise UpdateError('已安装更高版本的模型库，请重新检查。')
        if current.version == release.version:
            if (current.folder / MANIFEST_FILE).read_bytes() != release.raw:
                raise UpdateError('相同模型库版本的发布内容不一致。')
            return current
        if shutil.disk_usage(root).free < release.size + 1024**2:
            raise UpdateError('本地空间不足，请清理后重试。')
        received = 0
        last = 0.

        def report(n):
            nonlocal last
            if cancelled():
                raise InterruptedError()
            now = monotonic()
            if now - last >= .1 or received + n == release.size:
                progress(received + n, now)
                last = now

        with TemporaryDirectory(dir=root, prefix='staging-') as tmp:
            stage = Path(tmp)
            for name in FILES:
                report(0)
                payload = fetch_file(release, name, key, report)
                (stage / name).write_bytes(payload)
                received += len(payload) + 16
                del payload
            report(0)
            verifying()
            if validate_library(stage) != release.count:
                raise UpdateError('模型数量与发布记录不符。')
            (stage / MANIFEST_FILE).write_bytes(release.raw)
            (stage / SIGNATURE_FILE).write_bytes(release.signature)
            if cancelled():
                raise InterruptedError()
            target = root / uuid4().hex
            stage.rename(target)
            _atomic_write(root / 'current', target.name.encode('ascii'))
            return Source(target, release.version)
    finally:
        lock.unlock()
