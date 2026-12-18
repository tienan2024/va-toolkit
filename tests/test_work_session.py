from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication
from test_sol_reader import fixture
from sol_reader import read_sol
from toolbox import ToolboxWindow
from work_session import Workspace


class WorkspaceTests(unittest.TestCase):
    def window(self):
        app = QApplication.instance() or QApplication([])
        window = ToolboxWindow()
        window.workspace = Workspace(self.root)
        self.addCleanup(window.close)
        return window

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_close_open_and_failure(self):
        a = self.window()
        a.script.product.setText('新产品')
        a.shipping.project_name.setText('发货 1')
        a.station.title.setText('工位一')
        with patch('toolbox.unattended', return_value=False), patch.object(a, 'ask_close', return_value='save'):
            self.assertTrue(a.confirm_close())
        b = self.window()
        b.workspace.restore(b)
        self.assertEqual(b.script.product.text(), '新产品')
        self.assertEqual(b.shipping.project_name.text(), '发货 1')
        self.assertEqual(b.station.title.text(), '工位一')
        self.assertFalse(b.unsaved_work())
        b.script.product.setText('未保存')
        with patch('work_session.save_diagram', side_effect=OSError('test')):
            with self.assertRaises(OSError):
                b.workspace.save(b, [2, 6])
        c = self.window()
        c.workspace.restore(c)
        self.assertEqual(c.script.product.text(), '新产品')

    def test_area_before_extraction_restores_only_as_a_draft(self):
        from PIL import Image
        from pool import load_pool_recipe
        from engine import SynthesisError
        ng = self.root/'before.bmp'
        Image.new('L', (120, 80), 184).save(ng)
        a = self.window()
        a.defect.load_ng(str(ng))
        a.defect._set_roi_from_points([(12, 8), (84, 56)], (120, 80), 'NG')
        self.assertTrue(a.defect.has_unsaved_work())
        a.workspace.save(a, [1])
        with self.assertRaises(SynthesisError):
            load_pool_recipe(self.root/a.workspace.files[1])
        b = self.window()
        b.workspace.restore(b)
        self.assertEqual(b.defect.rois, a.defect.rois)
        self.assertFalse(b.defect.ready_entries())
        self.assertFalse(b.unsaved_work())

    def test_staged_sol(self):
        sol = self.root / 'test.sol'
        fixture(sol)
        a = self.window()
        a.script.variables.set_metadata(read_sol(sol))
        a.script.variables.remember_password(str(sol), 'not-persisted')
        a.script.product.setText('测试机')
        a.script.stage_module()
        self.assertTrue(a.script.staged)
        a.script.product.setText('草稿')
        a.workspace.save(a, [2])
        b = self.window()
        b.workspace.restore(b)
        self.assertFalse(b.script.variables.session_password())
        self.assertEqual(b.script.product.text(), '草稿')
        self.assertFalse(b.script.staged)
        b.script.variables.set_metadata(read_sol(sol))
        self.assertTrue(b.script.staged)
        self.assertFalse(b.unsaved_work())
        self.assertEqual(b.script.product.text(), '草稿')
        sol.write_bytes(sol.read_bytes() + b' ')
        c = self.window()
        c.workspace.restore(c)
        c.script.variables.set_metadata(read_sol(sol))
        self.assertFalse(c.script.staged)
        self.assertNotEqual(c.script.product.text(), '草稿')
        self.assertIn('未关联', c.script.variables.status.text())
