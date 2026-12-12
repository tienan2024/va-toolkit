"""Install verified GitHub release ZIPs alongside the running portable version."""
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
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import ZipFile

REPOSITORY = 'tienan2024/vt-studio-toolbox'
RELEASES = f'https://github.com/{REPOSITORY}/releases'
LATEST = f'https://api.github.com/repos/{REPOSITORY}/releases/latest'
EXE = 'VTStudioToolbox.exe'
MAX_DOWNLOAD = 750 * 1024**2
MAX_UNPACKED = 2 * 1024**3
PACKAGE_ROOT = 'VTStudioToolbox'
MIRROR_CONFIG = 'update-mirror.txt'
MIRROR_SCHEMA = 'vt-studio-update/1'


class UpdateError(RuntimeError):
    pass


@dataclass(frozen=True)
class Release:
    version: str
    url: str
    size: int
    digest: str
    checksums_url: str = ''
    mirror: str = ''


def version_tuple(text):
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
    parts = urlsplit(url)
    if (parts.scheme != 'https' or not parts.hostname or parts.username is not None
            or parts.password is not None or parts.query or parts.fragment or parts.port not in (None, 443)
            or not re.fullmatch(r'(?:/[A-Za-z0-9_-]+)*', parts.path)):
        raise UpdateError('OTA 镜像地址须为 HTTPS 站点或目录。')
    return url


def configured_mirror():
    setting = os.environ.get('VTSTUDIO_UPDATE_MIRROR', '')
    if not setting and getattr(sys, 'frozen', False):
        path = Path(sys.executable).parent / MIRROR_CONFIG
        if path.is_file():
            if path.stat().st_size > 1024:
                raise UpdateError('OTA 镜像配置超过大小限制。')
            setting = path.read_text(encoding='utf-8-sig')
    return mirror_base(setting) if setting.strip() else ''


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
        Request(url, headers={'User-Agent': 'VTStudioToolbox-Updater'}), timeout=8)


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


def _mirror_release(base, current):
    manifest = json.loads(_read(f'{base}/latest.json', 65536, base))
    if not isinstance(manifest, dict) or manifest.get('schema') != MIRROR_SCHEMA:
        raise UpdateError('国内更新源的发布清单无效。')
    version = version_name(manifest.get('version', ''))
    filename = f'VTStudioToolbox-{version}-windows-x64.zip'
    size = manifest.get('size')
    digest = manifest.get('sha256')
    if (manifest.get('filename') != filename or type(size) is not int or not 0 < size <= MAX_DOWNLOAD
            or not isinstance(digest, str) or not re.fullmatch(r'[a-fA-F0-9]{64}', digest)):
        raise UpdateError('国内更新源的安装包信息无效。')
    if version_tuple(version) <= version_tuple(current):
        return None
    return Release(version, f'{base}/{version}/{filename}', size, digest.lower(), mirror=base)


def check_release(current):
    try:
        mirror = configured_mirror()
        if mirror:
            return _mirror_release(mirror, current)
    except (OSError, URLError, ValueError, TypeError, UpdateError):
        # Continue to the original GitHub source if the domestic feed is unavailable.
        pass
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
    package = assets.get(f'VTStudioToolbox-{version}-windows-x64.zip')
    if package is None:
        raise UpdateError(f'发现 {version}，该发布未附带 Windows x64 更新包。')
    size = package.get('size', 0)
    if type(size) is not int or not 0 < size <= MAX_DOWNLOAD:
        raise UpdateError('发布包大小无效。')
    digest = package.get('digest') or ''
    if re.fullmatch(r'sha256:[a-fA-F0-9]{64}', digest):
        return Release(version, _asset_url(package), size, digest[7:].lower())
    checksums = assets.get('SHA256SUMS.txt')
    if checksums:
        return Release(version, _asset_url(package), size, '', _asset_url(checksums))
    raise UpdateError(f'{version} 缺少可验证的 SHA-256，在线升级已跳过。')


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
    if not (tree / EXE).is_file() or not (tree / '_internal').is_dir():
        raise UpdateError('更新包缺少工具箱程序或运行目录。')
    return tree


def install_release(release, current_dir, progress=lambda text: None, root=None):
    root = update_root() if root is None else root
    root.mkdir(parents=True, exist_ok=True)
    target = root / version_name(release.version)
    if target.exists():
        raise UpdateError(f'{release.version} 的升级目录已存在。重新打开工具箱可加载已安装版本。')
    expected = release.digest
    if not expected:
        filename = f'VTStudioToolbox-{release.version}-windows-x64.zip'
        sums = _read(release.checksums_url, 65536).decode('utf-8-sig')
        matches = re.findall(rf'^([a-fA-F0-9]{{64}})[ \t]+\*?{re.escape(filename)}\r?$', sums, re.M)
        if len(matches) != 1:
            raise UpdateError('校验文件没有唯一匹配当前更新包。')
        expected = matches[0].lower()
    with TemporaryDirectory(prefix='staging-', dir=root) as working:
        working = Path(working)
        zip_path = working / 'package.zip'
        count, reported = 0, -10
        digest = sha256()
        source = _get(release.url, release.mirror) if release.mirror else _get(release.url)
        with source as response, zip_path.open('xb') as stream:
            while chunk := response.read(1024**2):
                count += len(chunk)
                if count > release.size:
                    raise UpdateError('下载大小与发布记录不一致。')
                digest.update(chunk)
                stream.write(chunk)
                percent = count * 100 // release.size
                if percent >= reported + 10:
                    progress(f'正在下载 {release.version} · {percent}%')
                    reported = percent
        if count != release.size or not hmac.compare_digest(digest.hexdigest(), expected):
            raise UpdateError('更新包大小或 SHA-256 校验失败，现有版本仍可使用。')
        progress('校验通过，正在安装…')
        tree = _unpack(zip_path, working)
        # Public builds can omit the locally supplied native CV1 library.
        relative = Path('_internal/assets/station-cad')
        for name in ('cv1.vtmodels.gz', 'cv1-parts.zip', 'installation-a4.slddrt'):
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
    return target / EXE


def preferred_executable(current, root=None):
    root = update_root() if root is None else root
    try:
        version = (root / 'active').read_text(encoding='ascii').strip()
        if version_name(version) == version and version_tuple(version) > version_tuple(current):
            path = root / version / EXE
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
