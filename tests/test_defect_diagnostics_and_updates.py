from hashlib import sha256
from io import BytesIO
import json
from urllib.error import URLError
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from engine import Asset, Settings, SynthesisError, synthesize
from pool import PoolEntry, choose_sample
from update_service import (EXE, RELEASES, LATEST, MIRROR_SCHEMA, UpdateError, check_release,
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


class SignedReleaseTests(unittest.TestCase):
    def setUp(self):
        self.key = Ed25519PrivateKey.generate()
        public_key = self.key.public_key().public_bytes_raw()
        public_patch = patch('update_service.RELEASE_PUBLIC_KEY', public_key)
        public_patch.start()
        self.addCleanup(public_patch.stop)

    def manifest(self, version, payload, digest=None):
        return json.dumps({
            'schema': MIRROR_SCHEMA, 'version': version,
            'filename': f'VTStudioToolbox-{version}-windows-x64.zip',
            'sha256': digest or sha256(payload).hexdigest(), 'size': len(payload),
        }).encode()


class PortableUpdateTests(SignedReleaseTests):
    def test_download_reports_real_bytes_before_verification_and_install(self):
        payload = self.package()
        class SlowStream(BytesIO):
            def read1(self, size):
                return self.read(min(size, 71))

        updates = []
        with TemporaryDirectory() as folder, patch('update_service._get', return_value=SlowStream(payload)), \
                patch('update_service.monotonic', side_effect=[i / 4 for i in range(32)]):
            install_release(self.release(payload), Path(folder), updates.append, root=Path(folder),
                            on_download=lambda count, t: updates.append(count))
        self.assertEqual(updates[:-2], list(range(71, len(payload), 71)) + [len(payload)])
        self.assertEqual(updates[-2:], ['正在校验下载包…', '校验通过，正在安装…'])

    def test_ota_retains_local_stock_catalog(self):
        payload = self.package()
        with TemporaryDirectory() as folder, patch('update_service._get', return_value=BytesIO(payload)):
            relative = Path('_internal/assets/station-cad/catalog.zip')
            source = Path(folder) / relative
            source.parent.mkdir(parents=True)
            source.write_bytes(b'local catalog')
            exe = install_release(self.release(payload), Path(folder), lambda _: None, root=Path(folder))
            self.assertEqual((exe.parent / relative).read_bytes(), source.read_bytes())

    def test_speed_drops_when_stalled_and_recovers(self):
        from update_ui import DownloadStats, format_bytes
        with patch('update_ui.monotonic', return_value=0):
            stats = DownloadStats(10_000_000)
        stats.observe(2_000_000, 1)
        self.assertEqual(format_bytes(stats.speed), '2.00 MB')
        self.assertEqual(stats.remaining(), '剩余 00:04')
        stats.observe(2_000_000, 3.2)
        self.assertEqual(stats.speed, 0)
        self.assertEqual(stats.remaining(), '剩余 --:--')
        stats.observe(2_200_000, 3.5)
        self.assertGreater(stats.speed, 0)

    def package(self, extra=None):
        raw = BytesIO()
        with ZipFile(raw, 'w') as archive:
            archive.writestr('VTStudioToolbox/' + EXE, b'test exe')
            archive.writestr('VTStudioToolbox/_internal/module', b'test module')
            if extra:
                archive.writestr(extra, 'invalid')
        return raw.getvalue()

    def release(self, payload, digest=None):
        version = '7.22.11'
        manifest = self.manifest(version, payload, digest)
        base = f'{RELEASES}/download/v{version}'
        assets = [{'name': name, 'browser_download_url': f'{base}/{name}', 'size': length}
                  for name, length in (('latest.json', len(manifest)), ('latest.json.sig', 64),
                                       (f'VTStudioToolbox-{version}-windows-x64.zip', len(payload)))]
        with patch('update_service._read', side_effect=[manifest, self.key.sign(manifest)]):
            return select_release({'tag_name': f'v{version}', 'assets': assets}, '7.22.10')

    def test_single_va_zip_uses_signed_alias_only_for_identical_payloads(self):
        from update_service import _verify_manifest
        payload = self.package()
        data = json.loads(self.manifest('8.4.0', payload))
        name = 'VAToolkit-8.4.0-windows-x64.zip'
        data['portable'] = dict(filename=name, size=len(payload), sha256=data['sha256'])
        raw = json.dumps(data).encode()
        assets = [dict(name=f, size=n, browser_download_url=f'{RELEASES}/download/v8.4.0/{f}')
                  for f, n in [('latest.json', len(raw)), ('latest.json.sig', 64), (name, len(payload))]]
        with patch('update_service._read', side_effect=[raw, self.key.sign(raw)]):
            result = select_release({'tag_name': 'v8.4.0', 'assets': assets}, '8.3.0')
        self.assertTrue(result.url.endswith('/' + name))
        data['portable']['sha256'] = '0' * 64
        old = json.dumps(data).encode()
        self.assertEqual(_verify_manifest(old, self.key.sign(old))[1], data['filename'])

    def test_github_refuses_unsigned_update(self):
        with self.assertRaisesRegex(UpdateError, '签名'):
            select_release({'tag_name': 'v7.22.15', 'assets': []}, '7.22.10')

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



class MirrorChecks(SignedReleaseTests):
    BASE = 'https://updates.example.com:8443/vt-studio'

    def test_mirror_checks_version_and_detached_signature(self):
        raw = self.manifest('7.22.13', b'test ZIP')
        with patch.dict('os.environ', {'VTSTUDIO_UPDATE_MIRROR': self.BASE}), patch(
                'update_service._get', side_effect=[BytesIO(raw), BytesIO(self.key.sign(raw))]) as fetch:
            result = check_release('7.22.12')
            self.assertEqual([call.args for call in fetch.call_args_list],
                             [(f'{self.BASE}/latest.json', self.BASE),
                              (f'{self.BASE}/7.22.13/latest.json.sig', self.BASE)])
        self.assertEqual(result.url, f'{self.BASE}/7.22.13/VTStudioToolbox-7.22.13-windows-x64.zip')
        self.assertEqual(result.digest, sha256(b'test ZIP').hexdigest())

    def test_mirror_rejects_manifest_modified_after_signing(self):
        raw = self.manifest('7.22.13', b'test ZIP')
        tampered = raw.replace(b'7.22.13', b'7.22.15')
        with patch.dict('os.environ', {'VTSTUDIO_UPDATE_MIRROR': self.BASE}), patch(
                'update_service._get', side_effect=[BytesIO(tampered), BytesIO(self.key.sign(raw))]), patch(
                'update_service._check_github') as github:
            with self.assertRaisesRegex(UpdateError, '签名验证失败'):
                check_release('7.22.12')
            github.assert_not_called()

    def test_github_fallback_does_not_claim_up_to_date_when_mirror_unavailable(self):
        metadata = BytesIO(b'{"tag_name":"v7.22.11","assets":[]}')
        with patch.dict('os.environ', {'VTSTUDIO_UPDATE_MIRROR': self.BASE}), patch(
                'update_service._get', side_effect=[URLError('offline'), metadata]) as fetch:
            with self.assertRaisesRegex(UpdateError, 'HTTPS 镜像无法访问'):
                check_release('7.22.11')
            self.assertEqual(fetch.call_args_list[-1].args, (LATEST,))
