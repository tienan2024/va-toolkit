"""Resolve and restore the Android Debug Bridge shipped with the toolbox."""
import hashlib
import io
import os
from pathlib import Path
import tempfile
from urllib.request import urlopen
from zipfile import BadZipFile, ZipFile


VERSION = '37.0.3'
ARCHIVE = f'platform-tools_r{VERSION}-win.zip'
ARCHIVE_SHA256 = '89d108360a3bf2924d3bea837239edaccc22fd6ff5befd3787c4348a9fe4f09d'
DOWNLOADS = (
    'https://mirrors.cloud.tencent.com/AndroidSDK/' + ARCHIVE,
    'https://dl.google.com/android/repository/' + ARCHIVE,
)
FILE_HASHES = {
    'adb.exe': 'bae5ce98846b19caa74a34900850caa8b21d01976932b2ad83baeb5de5651aee',
    'AdbWinApi.dll': 'ed20abfb8b423029a2278d3947c1a1235774afd1b0e0e08405591e6f1d237a49',
    'AdbWinUsbApi.dll': 'ac658211ac7991ce581f4f2efff86358abdca8eb1bc0f38d7686cbf4215f7c1f',
    'NOTICE.txt': '50ba5419a9e1f9e1236dec2aabb18c0a179d225e29155567c9b0baf2fc94a302',
}
MAX_DOWNLOAD = 24 * 1024 * 1024


def managed_directory():
    local = Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData/Local')
    return local / 'VTStudioToolbox/adb' / VERSION


def verified_adb(folder):
    try:
        for name, expected in FILE_HASHES.items():
            if hashlib.sha256((folder / name).read_bytes()).hexdigest() != expected:
                return None
    except OSError:
        return None
    return folder / 'adb.exe'


def extract_adb(archive, target):
    if hashlib.sha256(archive).hexdigest() != ARCHIVE_SHA256:
        raise ValueError('ADB 安装包的 SHA-256 校验失败。')
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='adb-', dir=target.parent) as staging:
        temporary = Path(staging)
        with ZipFile(io.BytesIO(archive)) as bundle:
            for name in FILE_HASHES:
                info = bundle.getinfo('platform-tools/' + name)
                if info.file_size > MAX_DOWNLOAD:
                    raise ValueError('ADB 安装包包含超出限制的文件。')
                (temporary / name).write_bytes(bundle.read(info))
        if verified_adb(temporary) is None:
            raise ValueError('ADB 文件校验失败。')
        if verified_adb(target) is None:
            target.mkdir(exist_ok=True)
            for name in FILE_HASHES:
                os.replace(temporary / name, target / name)
    return target / 'adb.exe'


def prepare_adb():
    target = managed_directory()
    if verified_adb(target) is not None:
        return target / 'adb.exe'
    for url in DOWNLOADS:
        try:
            with urlopen(url, timeout=12) as response:
                archive = response.read(MAX_DOWNLOAD + 1)
            if len(archive) > MAX_DOWNLOAD:
                raise ValueError('ADB 安装包超出下载限制。')
            return extract_adb(archive, target)
        except (OSError, ValueError, BadZipFile, KeyError) as exc:
            failure = exc
    raise RuntimeError(f'ADB 自动准备失败。请检查网络并重试。{failure}') from failure
