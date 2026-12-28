"""Create one portable, OTA-compatible VA Toolkit ZIP from one verified build."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from engine import VERSION
from update_service import MIRROR_SCHEMA, MANIFEST_FILE, SIGNATURE_FILE, PACKAGE_ROOT, EXE


def metadata(path):
    digest = sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return dict(filename=path.name, size=path.stat().st_size, sha256=digest.hexdigest())


def package(folder):
    source = folder / 'VAToolkit'
    files = sorted(p for p in source.rglob('*') if p.is_file())
    if (folder / SIGNATURE_FILE).exists():
        raise SystemExit('Refusing to replace a signed build')
    with TemporaryDirectory(dir=folder) as temporary:
        stage = Path(temporary)
        portable = stage / f'VAToolkit-{VERSION}-windows-x64.zip'
        # 8.3.0 会校验顶层目录及下载路径，但已原生支持 VA 入口。
        # 保留协议中的名称，手动下载、OTA 和 GitHub 共享一份实际文件。
        if not (source / EXE).is_file() or not (source / 'VAToolkitCLI.exe').is_file():
            raise ValueError('Missing VA Toolkit executable')
        with ZipFile(portable, 'x', ZIP_DEFLATED) as download:
            for path in files:
                relative = path.relative_to(source)
                if relative.as_posix().casefold() in ('vtstudiotoolbox.exe', 'vtstudiocli.exe'):
                    raise ValueError('Legacy executable found in the build')
                download.write(path, PACKAGE_ROOT / relative)
        manual = metadata(portable)
        alias = f'{PACKAGE_ROOT}-{VERSION}-windows-x64.zip'
        manifest = dict(manual, filename=alias, schema=MIRROR_SCHEMA, version=VERSION, portable=manual)
        sums = f"{manual['sha256']}  {manual['filename']}\n"
        (stage / 'SHA256SUMS.txt').write_text(sums, 'ascii')
        (stage / MANIFEST_FILE).write_text(json.dumps(manifest, separators=(',', ':')), 'ascii')
        for path in (portable, stage / 'SHA256SUMS.txt', stage / MANIFEST_FILE):
            path.replace(folder / path.name)


if __name__ == '__main__':
    package(Path(sys.argv[1]).resolve())
