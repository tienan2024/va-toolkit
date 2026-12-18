"""Model delivery is independent of the app manifest and uses no private test data."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

import model_library as models
from update_service import UpdateError


class ModelDeliveryTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.signer = Ed25519PrivateKey.generate()
        self.key = AESGCM.generate_key(bit_length=128)
        self.files = {}
        self.blobs = {}
        for name in models.FILES:
            data = name.encode()
            nonce = os.urandom(12)
            self.blobs[name + '.bin'] = AESGCM(self.key).encrypt(nonce, data, name.encode())
            self.files[name] = dict(size=len(data), sha256=sha256(data).hexdigest(), nonce=nonce.hex())
        for mocked in (patch('update_service.RELEASE_PUBLIC_KEY', self.signer.public_key().public_bytes_raw()),
                       patch('model_library._get', side_effect=self.open_blob),
                       patch('model_library.validate_library', return_value=51)):
            mocked.start()
            self.addCleanup(mocked.stop)

    def open_blob(self, url, base):
        self.assertEqual(base, models.BASE)
        self.assertTrue(url.startswith(base + '/'))
        return BytesIO(self.blobs[url.rsplit('/', 1)[-1]])

    def release(self, version):
        raw = json.dumps(dict(schema=models.SCHEMA, version=version, minimum='8.2.1', files=self.files,
                              models=51, key_id=sha256(self.key).hexdigest())).encode()
        return models.parse_release(raw, self.signer.sign(raw))

    def install(self, release, cancel=False):
        return models.install(release, self.key, '8.2.1', self.root, lambda *_: None,
                              lambda: None, lambda: cancel)

    def test_signed_update_offline_fallback_and_repair(self):
        first = self.install(self.release('1.0.0'))
        second = self.install(self.release('1.0.1'))
        self.assertEqual(models.current_source(self.root, '8.2.1'), second)
        self.assertTrue(first.folder.exists())  # Another running instance may still use it.
        with self.assertRaises(UpdateError):
            self.install(self.release('1.0.0'))
        (second.folder / 'catalog.zip').write_bytes(b'bad')
        self.assertTrue(models.current_source(self.root, '8.2.1').damaged)
        repaired = self.install(self.release('1.0.1'))
        self.assertNotEqual(repaired.folder, second.folder)
        self.assertEqual(models.current_source(self.root, '8.2.1'), repaired)

    def test_bad_code_signature_ciphertext_and_cancellation_keep_previous(self):
        first = self.install(self.release('1.0.0'))
        next_release = self.release('1.0.1')
        with self.assertRaises(UpdateError):
            models.decode_code('wrong', next_release)
        with self.assertRaises(UpdateError):
            models.parse_release(next_release.raw + b' ', next_release.signature)
        with self.assertRaises(InterruptedError):
            self.install(next_release, cancel=True)
        damaged = self.blobs['catalog.zip.bin']
        self.blobs['catalog.zip.bin'] = bytes([damaged[0] ^ 1]) + damaged[1:]
        with self.assertRaises(UpdateError):
            self.install(next_release)
        self.assertEqual(models.current_source(self.root, '8.2.1'), first)
        self.assertFalse(list(self.root.glob('staging-*')))

    def test_reject_signed_unknown_file_and_incompatible_client(self):
        release = self.release('1.0.0')
        with self.assertRaises(UpdateError):
            models.install(release, self.key, '8.2.0', self.root, None, None, None)
        self.files['../other.txt'] = self.files.pop('catalog.zip')
        with self.assertRaises(UpdateError):
            self.release('1.0.0')
