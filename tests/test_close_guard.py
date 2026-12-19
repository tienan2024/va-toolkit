"""Closing the toolbox asks before it discards circled NG work or an unexported packing list."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from toolbox import ToolboxWindow


class CloseGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_close_asks_only_while_work_is_unsaved(self):
        w = ToolboxWindow(); w.show(); self.app.processEvents(); d = w.defect
        try:
            self.assertEqual(w.unsaved_work(), [])  # A fresh window has nothing to lose.
            with tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                donor = np.full((100, 100), 185, dtype=np.uint8); donor[28:72, 30:70] = 45
                ng = root / 'TEST_ONLY_ng.bmp'; Image.fromarray(donor).save(ng)
                d.load_ng(str(ng)); self.assertEqual(w.unsaved_work(), [])  # An uncircled NG is not work yet.
                d.set_asset([(25, 25), (75, 25), (75, 75), (25, 75)])
                self.assertEqual([page for page, _ in w.unsaved_work()], [1])
                asked = []
                with (patch('toolbox.unattended', return_value=False),
                      patch.object(w, 'ask_close', side_effect=lambda text: asked.append(text) or False)):
                    w.select_page(0); w.close(); self.app.processEvents()
                self.assertTrue(w.isVisible()); self.assertIn('缺陷合成', asked[0]); self.assertEqual(w.pages.currentIndex(), 1)
                d.save_recipe_to(root / 'recipe.json'); self.assertEqual(w.unsaved_work(), [])
                d.scale_max.setValue(d.scale_max.value() + .1)  # Parameters belong to the recipe too.
                self.assertEqual([page for page, _ in w.unsaved_work()], [1])
                d.apply_recipe(str(root / 'recipe.json')); self.assertEqual(w.unsaved_work(), [])
                w.shipping.project_name.setText('TEST_ONLY')
                self.assertEqual([page for page, _ in w.unsaved_work()], [4])
                with (patch('toolbox.unattended', return_value=False),
                      patch.object(w, 'ask_close', return_value=True) as ask):
                    w.close(); self.app.processEvents()
                ask.assert_called_once(); self.assertFalse(w.isVisible())
        finally:
            w.close(); self.app.processEvents()


if __name__ == '__main__':
    unittest.main(verbosity=2)
