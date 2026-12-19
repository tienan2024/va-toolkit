"""Create a clean portable ZIP plus a compatible OTA ZIP from one verified build."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from engine import VERSION
from update_service import MIRROR_SCHEMA, MANIFEST_FILE, SIGNATURE_FILE, PACKAGE_ROOT, EXE, LEGACY_EXE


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
        ota = stage / f'{PACKAGE_ROOT}-{VERSION}-windows-x64.zip'
        with ZipFile(portable, 'x', ZIP_DEFLATED) as download, ZipFile(ota, 'x', ZIP_DEFLATED) as update:
            for path in files:
                relative = path.relative_to(source)
                download.write(path, source.name / relative)
                update.write(path, PACKAGE_ROOT / relative)
            # Older launchers open the legacy executable literally after installation.
            update.write(source / EXE, f'{PACKAGE_ROOT}/{LEGACY_EXE}')
            update.write(source / 'VAToolkitCLI.exe', f'{PACKAGE_ROOT}/VTStudioCLI.exe')
        manual = metadata(portable)
        manifest = dict(schema=MIRROR_SCHEMA, version=VERSION, **metadata(ota), portable=manual)
        sums = ''.join(f"{entry['sha256']}  {entry['filename']}\n" for entry in (manual,manifest))
        (stage / 'SHA256SUMS.txt').write_text(sums, 'ascii')
        (stage / MANIFEST_FILE).write_text(json.dumps(manifest, separators=(',', ':')), 'ascii')
        for path in (portable, ota, stage / 'SHA256SUMS.txt', stage / MANIFEST_FILE):
            path.replace(folder / path.name)


if __name__ == '__main__':
    package(Path(sys.argv[1]).resolve())
