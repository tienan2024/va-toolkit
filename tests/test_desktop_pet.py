"""Exercise the real floating windows without launching a second Codex session."""
import os
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from appearance import appearance_settings, save_preferences
from desktop_pet import clamped, panel_origin
from script_assistant import REVIEW, fingerprint
from toolbox import ToolboxWindow


class PetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for p in (patch.dict(os.environ, {'LOCALAPPDATA': temp.name}), patch('diagnostic_log._store')):
            p.start()
            self.addCleanup(p.stop)
        self.w = ToolboxWindow()
        self.w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.w.show()
        self.addCleanup(self.w.close)
        self.assertIsNone(self.w.pet)

    def test_position_visibility_and_drag(self):
        w = self.w
        save_preferences(petEnabled=False, petPosition=QPoint(-6000, 6000), motion=False)
        w.start_pet()
        self.assertIsNone(w.pet)
        w.open_pet()
        p = w.pet
        self.assertTrue(p.isWindow() and p.parent() is w and p.panel.isVisible())
        self.assertFalse(p.timer.isActive())
        self.assertTrue(p.art.hasAlphaChannel())
        self.assertEqual(p.art.toImage().pixelColor(0,0).alpha(), 0)
        self.assertTrue(p.screen_area().contains(p.geometry()))
        p.panel.hide()
        before = p.pos()
        center = p.rect().center()
        QTest.mousePress(p, Qt.MouseButton.LeftButton, pos=center)
        QTest.mouseMove(p, center-QPoint(42, 40))
        QTest.mouseRelease(p, Qt.MouseButton.LeftButton, pos=center)
        self.assertNotEqual(before, p.pos())
        self.assertEqual(p.pos(), appearance_settings().value('ui/petPosition'))
        self.assertFalse(p.panel.isVisible())
        w.set_pet_visible(False)
        w.start_pet()
        self.assertIs(w.pet, p)
        QTest.mouseClick(p, Qt.MouseButton.LeftButton, pos=center)
        self.assertTrue(p.panel.isVisible())
        w.set_pet_visible(False)
        self.assertFalse(p.isVisible() or p.panel.isVisible())

    def test_collapsing_does_not_cancel_and_review_restores_main_window(self):
        w = self.w
        w.start_pet()
        p = w.pet
        w.move(w.pos()+QPoint(50, 30))
        self.app.processEvents()
        self.assertTrue(p.screen_area().contains(p.geometry()))
        w.showMinimized()
        self.app.processEvents()
        self.assertFalse(p.isVisible())
        w.showNormal()
        self.app.processEvents()
        p.open_dialog()
        b, a = p.panel, w.script.assistant
        b.edit.setPlainText('将胶滴归到接头')
        self.assertEqual(a.prompt.toPlainText(), b.edit.toPlainText())
        original = w.script.form_state()
        gate = threading.Event()

        def propose(*_):
            gate.wait(4)
            return {'steps':[{'op':'alias_contains','key':'胶滴','value':'接头'}]}

        with patch('script_assistant.request_plan', side_effect=propose) as call:
            b.primary.click()
            b.collapse.click()
            try:
                self.assertTrue(not w.isMinimized() and p.isVisible() and not b.isVisible())
                self.assertTrue(a.job and not a.job.cancel.is_set())
                self.assertTrue(p.badge()[0])
                self.assertFalse(w.close())
            finally:
                gate.set()
                until = time.monotonic()+25
                while a.job and time.monotonic()<until:
                    QTest.qWait(10)
            call.assert_called_once()
        self.assertTrue(a.candidate, a.problem)
        self.assertEqual(original, w.script.form_state())
        p.open_dialog()
        self.assertEqual(p.badge()[0], '查看修改')
        b.primary.click()
        self.assertFalse(w.isMinimized() or b.isVisible())
        self.assertIs(w.pages.currentWidget(), w.script)
        self.assertEqual(w.script.tabs.indexOf(a), -1)
        self.assertTrue(a.isVisible())
        self.assertEqual(original, w.script.form_state())
        self.assertTrue(w.close())
        self.assertFalse(p.isVisible() or p.panel.isVisible())

    def test_offline_pet_rechecks_the_selected_config(self):
        w = self.w
        w.open_pet()
        a, b = w.script.assistant, w.pet.panel
        before = w.script.form_state()
        plan = {'steps':[{'op':'alias_contains','key':'胶滴','value':'接头'}]}
        path = Path(os.environ['LOCALAPPDATA'])/'review.json'
        with patch('desktop_pet.QFileDialog.getOpenFileName', return_value=(str(path),'')), \
                patch('script_assistant.request_plan', side_effect=AssertionError('offline only')):
            b.import_button.click()
            self.assertIn('无法读取修改单', a.problem)
            path.write_text(json.dumps({'schema':REVIEW,'base':fingerprint(w.script.read_config()),
                                        'plan':plan}), encoding='utf-8')
            b.import_button.click()
            end = time.monotonic()+25
            while a.job and time.monotonic() < end:
                QTest.qWait(20)
            self.assertTrue(a.candidate, a.problem)
            self.assertEqual(w.script.form_state(), before)
            self.assertFalse(b.import_button.isVisible())

    def test_stop_preserves_draft_and_never_applies(self):
        w = self.w
        w.open_pet()
        b, a = w.pet.panel, w.script.assistant
        before = w.script.form_state()
        a.prompt.setPlainText('把胶滴归到接头')
        self.assertEqual(a.prompt.toPlainText(), b.edit.toPlainText())
        with patch('script_assistant.request_plan', return_value={'steps':[]}):
            b.primary.click()
            b.stop.click()
            end = time.monotonic()+5
            while a.job and time.monotonic() < end:
                QTest.qWait(20)
        self.assertIsNone(a.job)
        self.assertIsNone(a.candidate)
        self.assertEqual(before, w.script.form_state())
        self.assertTrue(b.edit.isVisible())
        self.assertEqual(b.edit.toPlainText(), '把胶滴归到接头')


def test_panel_stays_on_selected_monitor():
    size = QSize(352, 280)
    for area in (QRect(-1366, -108, 1366, 728), QRect(0, 0, 1024, 740), QRect(0, 0, 640, 800)):
        for anchor in (area.topLeft(), area.center(), area.bottomRight(), area.topRight()):
            rect = QRect(clamped(anchor, QSize(124, 226), area), QSize(124, 226))
            panel = QRect(panel_origin(rect, size, area), size)
            assert area.contains(rect) and area.contains(panel)
            assert not rect.adjusted(6, 0, -6, 0).intersects(panel)
