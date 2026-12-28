"""Install signed releases alongside the running portable version."""
from dataclasses import dataclass
from hashlib import sha256
import hmac
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import ZipFile

REPOSITORY = 'tienan2024/va-toolkit'
RELEASES = f'https://github.com/{REPOSITORY}/releases'
LATEST = f'https://api.github.com/repos/{REPOSITORY}/releases/latest'
EXE = 'VAToolkit.exe'
LEGACY_EXE = 'VTStudioToolbox.exe'
MAX_DOWNLOAD = 750 * 1024**2
MAX_UNPACKED = 2 * 1024**3
# 7.x checks the ZIP filename and root literally. Keep its settings and signed OTA layout.
PACKAGE_ROOT = 'VTStudioToolbox'
MIRROR_CONFIG = 'update-mirror.txt'
MIRROR_SCHEMA = 'vt-studio-update/2'
LEGACY_MIRROR = 'https://8.136.193.85:8443/updates/va-toolkit'
# Keep the previous public key scoped to the existing, separately signed station library.
DEFAULT_MIRROR = LEGACY_MIRROR + '/stable'
RELEASE_PUBLIC_KEY = bytes.fromhex('219f40876849984ec47b5c5d930701dd4c1efae4421a2ec23a9f65e35c66756a')
LEGACY_LIBRARY_KEY = bytes.fromhex('f39b8552841d2b38ec41f3a022a2ed0a25facdc0813a17598e935abd0bacfb6d')
MANIFEST_FILE = 'latest.json'
SIGNATURE_FILE = 'latest.json.sig'


class UpdateError(RuntimeError):
    pass


@dataclass(frozen=True)
class Release:
    version: str
    url: str
    size: int
    digest: str
    manifest: bytes
    signature: bytes
    mirror: str = ''


def version_tuple(text):
    if not isinstance(text, str):
        raise UpdateError('发布版本号格式无效。')
    match = re.fullmatch(r'v?(\d{1,6})\.(\d{1,6})\.(\d{1,6})', text)
    if not match:
        raise UpdateError('发布版本号格式无效。')
    return tuple(map(int, match.groups()))


def version_name(text):
    return '.'.join(map(str, version_tuple(text)))


def _trusted(url):
    parts = urlsplit(url)
    host = parts.hostname or ''
    return (parts.scheme == 'https' and not parts.username and not parts.password and
            parts.port in (None, 443) and
            host in ('api.github.com', 'github.com', 'release-assets.githubusercontent.com',
                     'objects.githubusercontent.com', 'github-releases.githubusercontent.com'))


def mirror_base(url):
    url = url.strip().rstrip('/')
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise UpdateError('OTA 镜像地址无效。') from exc
    if (parts.scheme != 'https' or not parts.hostname or parts.username is not None
            or parts.password is not None or parts.query or parts.fragment
            or (port is not None and not 1 <= port <= 65535)
            or not re.fullmatch(r'(?:/[A-Za-z0-9_-]+)*', parts.path)):
        raise UpdateError('OTA 镜像地址须为 HTTPS 站点或目录。')
    return url


def configured_mirror():
    setting = os.environ.get('VTSTUDIO_UPDATE_MIRROR')
    if setting is None and getattr(sys, 'frozen', False):
        path = Path(sys.executable).parent / MIRROR_CONFIG
        if path.is_file():
            if path.stat().st_size > 1024:
                raise UpdateError('OTA 镜像配置超过大小限制。')
            setting = path.read_text(encoding='utf-8-sig')
    if setting is None:
        setting = DEFAULT_MIRROR
    base = mirror_base(setting) if setting.strip() else ''
    if base in (LEGACY_MIRROR, LEGACY_MIRROR.replace('/va-toolkit', '/vt-studio-toolbox')):
        return DEFAULT_MIRROR
    return base


class _UpdateRedirects(HTTPRedirectHandler):
    def __init__(self, trusted):
        self.trusted = trusted

    def redirect_request(self, request, fp, code, msg, headers, newurl):
        if not self.trusted(newurl):
            raise UpdateError('更新服务返回了未知下载地址。')
        return super().redirect_request(request, fp, code, msg, headers, newurl)


def _get(url, mirror=''):
    # A configured mirror is trusted only within its own HTTPS download directory.
    # Reject redirect chains from the mirror to a different host or URL.
    trusted = (lambda candidate: candidate == url and candidate.startswith(mirror + '/')) if mirror else _trusted
    if not trusted(url):
        raise UpdateError('更新地址无效。')
    return build_opener(_UpdateRedirects(trusted)).open(
        Request(url, headers={'User-Agent': 'VAToolkit-Updater'}), timeout=8)


def _read(url, limit, mirror=''):
    opener = _get(url, mirror) if mirror else _get(url)
    with opener as response:
        payload = response.read(limit + 1)
    if len(payload) > limit:
        raise UpdateError('发布信息超出大小限制。')
    return payload


def _asset_url(asset):
    url = asset.get('browser_download_url', '')
    if not url.startswith(f'{RELEASES}/download/') or not _trusted(url):
        raise UpdateError('更新附件不属于工具箱发布仓库。')
    return url


def verify_signature(raw, signature, *, station_library=False):
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    if len(signature) != 64:
        raise UpdateError('发布签名格式无效，已停止安装。')
    keys = (RELEASE_PUBLIC_KEY, LEGACY_LIBRARY_KEY) if station_library else (RELEASE_PUBLIC_KEY,)
    for public_key in keys:
        try:
            Ed25519PublicKey.from_public_bytes(public_key).verify(signature, raw)
            return
        except InvalidSignature:
            continue
    raise UpdateError('发布签名验证失败，已停止安装。')


def _verify_manifest(raw, signature):
    verify_signature(raw, signature)
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get('schema') != MIRROR_SCHEMA:
        raise UpdateError('签名后的版本清单格式无效。')
    version = version_name(data.get('version'))
    filename = f'VTStudioToolbox-{version}-windows-x64.zip'
    size, digest = data.get('size'), data.get('sha256')
    if (data.get('filename') != filename or type(size) is not int or not 0 < size <= MAX_DOWNLOAD
            or not isinstance(digest, str) or not re.fullmatch(r'[a-f0-9]{64}', digest)):
        raise UpdateError('签名后的安装包信息无效。')
    # 8.3.0 只接受旧文件名。新版本优先取签名内与其内容完全相同的 VA 包。
    # 之前的双包清单里两份 ZIP 摘要不同，仍按原有 OTA 路径处理。
    portable = data.get('portable')
    va_name = f'VAToolkit-{version}-windows-x64.zip'
    if portable == dict(filename=va_name, size=size, sha256=digest):
        filename = va_name
    return version, filename, size, digest


def _mirror_release(base, current):
    raw = _read(f'{base}/{MANIFEST_FILE}', 65536, base)
    # Read only the normalized version number before verification to locate the detached signature.
    hint = json.loads(raw)
    if not isinstance(hint, dict):
        raise UpdateError('镜像版本清单格式无效。')
    version = version_name(hint.get('version'))
    signature = _read(f'{base}/{version}/{SIGNATURE_FILE}', 64, base)
    version, filename, size, digest = _verify_manifest(raw, signature)
    if version_tuple(version) <= version_tuple(current):
        return None
    return Release(version, f'{base}/{version}/{filename}', size, digest, raw, signature, mirror=base)


def check_release(current):
    mirror = configured_mirror()
    if mirror:
        try:
            return _mirror_release(mirror, current)
        except (OSError, URLError) as exc:
            try:
                result = _check_github(current)
            except (OSError, URLError, UpdateError) as fallback:
                raise UpdateError(f'HTTPS 镜像无法访问，GitHub 检查也未成功。{fallback}') from exc
            if result is None:
                raise UpdateError(f'HTTPS 镜像无法访问，GitHub 上没有可用的新版本。{exc}') from exc
            return result
    return _check_github(current)


def _check_github(current):
    try:
        metadata = json.loads(_read(LATEST, 1024**2))
    except HTTPError as exc:
        if exc.code in (403, 429):
            raise UpdateError('GitHub 暂时限制查询次数，请稍后再检查。') from exc
        if exc.code == 404:
            raise UpdateError('暂未找到可访问的正式发布。') from exc
        raise
    return select_release(metadata, current)


def select_release(metadata, current):
    if metadata.get('draft') or metadata.get('prerelease'):
        return None
    version = version_name(metadata.get('tag_name', ''))
    if version_tuple(version) <= version_tuple(current):
        return None
    assets = {asset['name']: asset for asset in metadata.get('assets', [])}
    if MANIFEST_FILE not in assets or SIGNATURE_FILE not in assets:
        raise UpdateError(f'GitHub 版本 {version} 缺少发布清单或签名，已停止安装。')
    raw = _read(_asset_url(assets[MANIFEST_FILE]), 65536)
    signature = _read(_asset_url(assets[SIGNATURE_FILE]), 64)
    signed_version, filename, size, digest = _verify_manifest(raw, signature)
    package = assets.get(filename)
    if signed_version != version or package is None or package.get('size') != size:
        raise UpdateError('GitHub 附件与签名后的版本清单不一致。')
    return Release(version, _asset_url(package), size, digest, raw, signature)


def update_root():
    return Path(os.environ.get('LOCALAPPDATA') or Path.home()) / PACKAGE_ROOT / 'updates'


def _unpack(zip_path, directory):
    with ZipFile(zip_path) as archive:
        total = 0
        names = set()
        for item in archive.infolist():
            raw = item.filename.rstrip('/')
            parts = PurePosixPath(raw).parts
            if (not parts or parts[0] != PACKAGE_ROOT or any(
                    not part or part in ('.', '..') or part != part.rstrip(' .') or
                    re.search(r'[<>:"\\|?*\x00-\x1f]', part) or
                    re.fullmatch(r'(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\..*)?', part, re.I)
                    for part in raw.split('/')) or stat.S_ISLNK(item.external_attr >> 16)):
                raise UpdateError('更新包内有不安全的路径。')
            normalized = raw.casefold()
            if normalized in names:
                raise UpdateError('更新包内有重复文件。')
            names.add(normalized)
            total += item.file_size
            if total > MAX_UNPACKED:
                raise UpdateError('更新解压大小超出限制。')
            target = directory.joinpath(*parts)
            if item.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(item) as source, target.open('xb') as stream:
                    shutil.copyfileobj(source, stream, 1024**2)
    tree = directory / PACKAGE_ROOT
    if not any((tree / name).is_file() for name in (EXE, LEGACY_EXE)) or not (tree / '_internal').is_dir():
        raise UpdateError('更新包缺少工具箱程序或运行目录。')
    return tree


def install_release(release, current_dir, progress=lambda text: None, root=None, *, on_download=None):
    """Keep the text progress API. GUI consumers can also observe actual bytes written."""
    root = update_root() if root is None else root
    root.mkdir(parents=True, exist_ok=True)
    target = root / version_name(release.version)
    if target.exists():
        raise UpdateError(f'{release.version} 的升级目录已存在。重新打开工具箱可加载已安装版本。')
    version, _, size, expected = _verify_manifest(release.manifest, release.signature)
    if (version, size, expected) != (release.version, release.size, release.digest):
        raise UpdateError('安装参数与签名后的版本清单不一致。')
    with TemporaryDirectory(prefix='staging-', dir=root) as working:
        working = Path(working)
        zip_path = working / 'package.zip'
        count, reported = 0, -10
        last_report = monotonic()
        digest = sha256()
        source = _get(release.url, release.mirror) if release.mirror else _get(release.url)
        with source as response, zip_path.open('xb') as stream:
            # read1 returns available bytes without waiting for an entire block on slow links.
            read = getattr(response, 'read1', response.read)
            while chunk := read(128 * 1024):
                count += len(chunk)
                if count > release.size:
                    raise UpdateError('下载大小与发布记录不一致。')
                digest.update(chunk)
                stream.write(chunk)
                if on_download is not None:
                    now = monotonic()
                    if now - last_report >= .1 or count == size:
                        on_download(count, now)
                        last_report = now
                else:
                    percent = count * 100 // size
                    if percent >= reported + 10:
                        progress(f'正在下载 {release.version} · {percent}%')
                        reported = percent
        progress('正在校验下载包…')
        if count != release.size or not hmac.compare_digest(digest.hexdigest(), expected):
            raise UpdateError('更新包大小或 SHA-256 校验失败，现有版本仍可使用。')
        progress('校验通过，正在安装…')
        tree = _unpack(zip_path, working)
        # Public builds can omit the locally supplied native CV1 library.
        relative = Path('_internal/assets/station-cad')
        for name in ('cv1.vtmodels.gz', 'cv1-parts.zip', 'installation-a4.slddrt', 'catalog.zip', 'mounted-lights.zip'):
            local = current_dir / relative / name
            packaged = tree / relative / name
            if local.is_file() and not packaged.exists():
                packaged.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(local, packaged)
        mirror_config = current_dir / MIRROR_CONFIG
        if mirror_config.is_file() and mirror_config.stat().st_size <= 1024:
            shutil.copyfile(mirror_config, tree / MIRROR_CONFIG)
        # Publish only after the complete tree is ready. The old executable remains usable.
        tree.rename(target)
        marker = working / 'active'
        marker.write_text(release.version, encoding='ascii')
        marker.replace(root / 'active')
    return target / EXE if (target / EXE).is_file() else target / LEGACY_EXE


def preferred_executable(current, root=None, *, current_path=None):
    root = update_root() if root is None else root
    try:
        version = (root / 'active').read_text(encoding='ascii').strip()
        if version_name(version) != version:
            return None
        installed, running = version_tuple(version), version_tuple(current)
        if installed > running:
            names = (EXE, LEGACY_EXE)
        elif (installed == running and current_path is not None
              and Path(current_path).resolve() == (root / version / LEGACY_EXE).resolve()):
            # A 7.x launcher can start the compatibility alias; normalize to VA once.
            names = (EXE,)
        else:
            return None
        for name in names:
            path = root / version / name
            if path.is_file() and (path.parent / '_internal').is_dir():
                return path
    except (OSError, UnicodeError, UpdateError):
        pass
    return None


def start_executable(path, args=()):
    import ctypes
    import subprocess
    import sys
    # A nested PyInstaller process must bootstrap from its own files.
    # Clear the old frozen application's DLL directory while creating the child.
    kernel = ctypes.windll.kernel32
    kernel.SetDllDirectoryW(None)
    try:
        subprocess.Popen([str(path), *args], cwd=path.parent,
                         env={**os.environ, 'PYINSTALLER_RESET_ENVIRONMENT': '1'})
    finally:
        kernel.SetDllDirectoryW(getattr(sys, '_MEIPASS', None))
