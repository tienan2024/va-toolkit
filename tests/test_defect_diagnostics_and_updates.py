from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image

from engine import Asset, Settings, SynthesisError, synthesize
from pool import PoolEntry, choose_sample
from update_service import (EXE, RELEASES, UpdateError,
                            install_release, preferred_executable, select_release)


class TinyDefectDiagnostics(unittest.TestCase):
    def test_7_by_5_defect_names_feather_and_can_be_retried(self):
        base = Image.new('L', (100, 90), 180)
        donor = Asset(Image.new('L', (7, 5), 20), Image.new('L', (7, 5), 255), 180, {})
        settings = Settings(scale_min=1, scale_max=1, rotation=0, feather=5)
        with self.assertRaisesRegex(SynthesisError, r'背面.bmp: .*7 × 5 px.*羽化抹掉了掩膜'):
            choose_sample(base, [PoolEntry('back', '背面.bmp', donor)], settings, 2)
        settings.feather = 0
        _, _, report = synthesize(base, donor, settings, 2)
        self.assertEqual(report['changed_pixel_count'], 35)


class PortableUpdateTests(unittest.TestCase):
    def package(self, extra=None):
        raw = BytesIO()
        with ZipFile(raw, 'w') as archive:
            archive.writestr('VTStudioToolbox/' + EXE, b'test exe')
            archive.writestr('VTStudioToolbox/_internal/module', b'test module')
            if extra:
                archive.writestr(extra, 'invalid')
        return raw.getvalue()

    def release(self, payload, digest=None):
        filename = 'VTStudioToolbox-7.22.11-windows-x64.zip'
        return select_release({
            'tag_name': 'v7.22.11', 'assets': [{
                'name': filename, 'size': len(payload), 'digest': 'sha256:' + (digest or sha256(payload).hexdigest()),
                'browser_download_url': f'{RELEASES}/download/v7.22.11/{filename}',
            }]
        }, '7.22.10')

    def test_install_and_next_launch_keep_original(self):
        package = self.package()
        with TemporaryDirectory() as folder, patch('update_service._get', return_value=BytesIO(package)):
            root = Path(folder) / 'updates'
            current = Path(folder) / 'old'
            current.mkdir()
            (current / EXE).write_bytes(b'old')
            executable = install_release(self.release(package), current, root=root)
            self.assertEqual(executable.read_bytes(), b'test exe')
            self.assertEqual((current / EXE).read_bytes(), b'old')
            self.assertEqual(preferred_executable('7.22.10', root), executable)
            self.assertIsNone(preferred_executable('7.22.11', root))

    def test_checksum_and_archive_path_fail_without_promoting_version(self):
        for extra, corrupt in ((None, True), ('VTStudioToolbox/../unsafe.txt', False)):
            payload = self.package(extra)
            with self.subTest(extra=extra), TemporaryDirectory() as folder, patch(
                    'update_service._get', return_value=BytesIO(payload)):
                root = Path(folder)
                release = self.release(payload, '0' * 64 if corrupt else None)
                with self.assertRaises(UpdateError):
                    install_release(release, root, root=root)
                self.assertFalse((root / 'active').exists())
                self.assertFalse((root / '7.22.11').exists())
                self.assertFalse((root / 'unsafe.txt').exists())



class MirrorChecks(unittest.TestCase):
    BASE = 'https://updates.example.com/vt-studio'
    MANIFEST = b'{"schema":"vt-studio-update/1","version":"7.22.12","filename":"VTStudioToolbox-7.22.12-windows-x64.zip","size":100,"sha256":"' + b'a' * 64 + b'"}'

    def test_mirror_check_and_download_work_with_github_unavailable(self):
        from update_service import check_release
        with patch.dict('os.environ', {'VTSTUDIO_UPDATE_MIRROR': self.BASE}), patch(
                'update_service._get', return_value=BytesIO(self.MANIFEST)) as fetch:
            result = check_release('7.22.11')
            fetch.assert_called_once_with(f'{self.BASE}/latest.json', self.BASE)
        self.assertEqual(result.url, f'{self.BASE}/7.22.12/VTStudioToolbox-7.22.12-windows-x64.zip')
        self.assertEqual(result.mirror, self.BASE)
        self.assertEqual(result.digest, 'a' * 64)

    def test_github_fallback_when_mirror_unavailable(self):
        from urllib.error import URLError
        from update_service import check_release, LATEST
        metadata = BytesIO(b'{"tag_name":"v7.22.11","assets":[]}')
        with patch.dict('os.environ', {'VTSTUDIO_UPDATE_MIRROR': self.BASE}), patch(
                'update_service._get', side_effect=[URLError('offline'), metadata]) as fetch:
            self.assertIsNone(check_release('7.22.11'))
            self.assertEqual(fetch.call_args_list[-1].args, (LATEST,))
