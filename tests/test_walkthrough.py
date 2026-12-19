import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest, QSignalSpy
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from appearance import AppearanceDialog
from guide_steps import TOURS
from toolbox import ToolboxWindow


class WalkthroughTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        local = patch.dict(os.environ, {'LOCALAPPDATA': directory.name})
        local.start()
        self.addCleanup(local.stop)
        # Keep the process-wide rotating log from holding the temporary directory open.
        log = patch('diagnostic_log._store')
        log.start()
        self.addCleanup(log.stop)
        self.w = ToolboxWindow()
        self.w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.w.resize(1180, 720)
        self.w.tools.motion = False
        self.w.show()
        self.guide = self.w.guide
        QTest.qWait(45)

    def tearDown(self):
        if self.guide.isVisible():
            self.guide.dismiss()
        self.w.close()
        self.app.processEvents()

    def test_first_visit_skip_and_replay_after_sort(self):
        w, guide = self.w, self.guide
        w.tools.set_order(list(reversed(w.tools.order)))
        w.select_page(2)
        opened = QSignalSpy(w.pages.currentWidget().variables.open_button.clicked)
        guide.enable()
        QTest.qWait(40)
        self.assertTrue(guide.isVisible())
        QTest.mouseClick(guide, Qt.MouseButton.LeftButton, pos=guide.target_rect.center())
        self.assertEqual(guide.index, 1)
        self.assertEqual(opened.count(), 0)
        QTest.keyClick(guide, Qt.Key.Key_Escape)
        guide.start(2)
        self.assertFalse(guide.isVisible())
        w.select_page(4)
        QTest.qWait(40)
        self.assertTrue(guide.isVisible())
        guide.skip.click()
        dialog = AppearanceDialog('classic', w)
        choices = dialog.guide_page
        self.assertEqual(choices.currentData(), 4)
        self.assertEqual([TOURS[choices.itemData(i)][0] for i in range(choices.count())], w.tools.order)
        guide.replay(choices.itemData(choices.findData(5)))
        QTest.qWait(40)
        self.assertTrue(guide.isVisible())
        self.assertFalse(w.annotation.started_once)
        self.assertTrue(w.annotation.auto_start)
        dialog.deleteLater()

    def test_area_camera_and_scaled_shipping_canvas(self):
        w, guide = self.w, self.guide
        w.camera.camera_type.setCurrentIndex(4)
        w.camera.form_tabs.setCurrentIndex(2)
        w.camera.result_tabs.setCurrentIndex(3)
        for page in (3, 4):
            w.select_page(page)
            QTest.qWait(40)
            if page == 4:
                w.shipping.canvas.set_zoom(1.3)
                w.shipping.canvas.centerOn(w.shipping.plc)
            guide.replay(page)
            targets = [target for target, _, _ in guide.steps]
            if page == 3:
                self.assertNotIn(w.camera.line_trigger_source, targets)
                self.assertNotIn(w.camera.controls['encoder_resolution'], targets)
            else:
                self.assertIn(w.shipping.stations[0].host_choice, targets)
            for target in targets:
                QTest.qWait(30)
                self.assertTrue(guide.panel.isVisible())
                self.assertFalse(guide.target_rect.isEmpty(), target)
                guide.forward.click()
            QTest.qWait(40)
            self.assertFalse(guide.isVisible())
            for tabs, index in guide.original_tabs.items():
                self.assertEqual(tabs.currentIndex(), index)
            for bar, value in guide.original_scroll.items():
                self.assertEqual(bar.value(), value)


if __name__ == '__main__':
    unittest.main()
