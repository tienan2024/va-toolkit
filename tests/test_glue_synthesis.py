"""Non-production test fixtures for the local glue workflow and release boundary."""
from dataclasses import replace
import os
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from engine import Asset, Settings, synthesize, with_retries
import glue_synthesis
import update_service as ota


class GlueTests(unittest.TestCase):
    def setUp(self):
        self.s = Settings(mode='transmission', scale_min=1, scale_max=1, rotation=0,
                          strength_min=1, strength_max=1, feather=1, class_name="胶滴")
        self.asset = Asset(Image.new("L", (40, 30), 77), Image.new("L", (40, 30), 255), 135, {})
        self.ok = Image.new("L", (100, 100), 180)

    def test_uses_only_outline_and_matches_final_changed_pixels(self):
        out, mask, info = synthesize(self.ok, self.asset, self.s, 809)
        self.assertEqual(out.getextrema(), (141, 180))
        changed = np.asarray(out) != np.asarray(self.ok)
        np.testing.assert_array_equal(np.asarray(mask) == 255, changed)
        self.assertEqual(info['glue_profile'], 'transmission-v1')
        self.asset.pixels.paste(235, (0, 0, 40, 30))
        other = replace(self.s, reference_gray=12)
        self.assertEqual(out.tobytes(), synthesize(self.ok, self.asset, other, 809)[0].tobytes())

    def test_rgb_and_lora_gray_only(self):
        ok = Image.new('RGB', self.ok.size, (180, 90, 45))
        a = replace(self.asset, pixels=self.asset.pixels.convert("RGB"))
        out, _, _ = synthesize(ok, a, self.s, 2)
        self.assertEqual(out.mode, 'RGB')
        self.assertEqual(out.getextrema(), ((141, 180), (70, 90), (35, 45)))
        with self.assertRaisesRegex(RuntimeError, '灰度'):
            synthesize(ok, a, replace(self.s, mode='glue_lora'), 2)

    def test_no_implicit_python_execution_from_recipe(self):
        with patch.dict(os.environ, {"VA_GLUE_HOME":""}), patch('glue_synthesis.subprocess.run') as run:
            with self.assertRaisesRegex(RuntimeError, '本机胶滴模型目录'):
                with_retries(lambda seed: synthesize(self.ok, self.asset, replace(self.s, mode='glue_lora'), seed), 2)
            run.assert_not_called()

    def test_mask_limits_even_a_full_repaint(self):
        self.asset.mask.paste(0, (3, 4, 12, 15))
        def all_black(base, rect, mask, initial, seed):
            return np.zeros_like(initial), {"adapter_sha256": "test"}
        with patch.object(glue_synthesis, 'refine', side_effect=all_black):
            out, mask, record = synthesize(self.ok, self.asset, replace(self.s, mode='glue_lora'), 809)
        x, y = record['placement_xyxy'][:2]
        self.assertEqual(out.getpixel((x + 7, y + 9)), 180)
        self.assertEqual(mask.getpixel((x + 7, y + 9)), 0)
        self.assertEqual(record["glue_lora"]["adapter_sha256"], "test")

    def test_library_signature_is_never_an_app_update(self):
        key = Ed25519PrivateKey.generate()
        sig = key.sign(b'sample')
        with patch.object(ota, 'LEGACY_LIBRARY_KEY', key.public_key().public_bytes_raw()):
            ota.verify_signature(b'sample', sig, station_library=True)
            with self.assertRaises(ota.UpdateError):
                ota.verify_signature(b'sample', sig)
