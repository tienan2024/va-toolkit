"""Focused regressions for annotation deletion, tall images and preview focus."""
import sys
import tempfile
import time
import unittest
from pathlib import Path

from PIL import Image, ImageDraw
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu, QPushButton, QScrollArea

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import CanvasArea
from toolbox import ToolboxWindow


class CanvasEditingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        ok, ng = root/'OK.bmp', root/'NG.bmp'
        Image.new('L', (400, 900), 190).save(ok)
        image = Image.new('L', (400, 900), 190)
        ImageDraw.Draw(image).ellipse((80, 100, 110, 130), fill=30)
        image.save(ng)
        self.window = ToolboxWindow()
        self.window.resize(1280, 800)
        self.window.show()
        self.window.select_page(1)
        self.d = self.window.defect
        self.d.add_ok([str(ok)])
        self.d.load_ng(str(ng))
        self.d.set_asset([(70, 90), (120, 90), (120, 140), (70, 140)])
        for _ in range(8):
            self.app.processEvents()

    def tearDown(self):
        self.window.close()
        self.app.processEvents()
        self.temp.cleanup()

    def delete_at(self, canvas, point, text):
        point = canvas.mapFromScene(QPointF(*point))
        QTest.mouseClick(canvas.viewport(), Qt.MouseButton.RightButton, pos=point)
        self.app.processEvents()
        menu = QApplication.activePopupWidget()
        self.assertIsInstance(menu, QMenu)
        action = next(a for a in menu.actions() if a.text() == text)
        QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
        self.app.processEvents()

    def test_delete_individual_overlapping_annotations_and_persist_recipe(self):
        d = self.d
        d._set_roi_from_points([(20, 40), (180, 40), (180, 240), (20, 240)], (400, 900), 'NG 框选')
        d._set_roi_from_points([(50, 60), (220, 60), (220, 260), (50, 260)], (400, 900), 'NG 框选')
        d.tabs.setCurrentIndex(0)
        for _ in range(10):self.app.processEvents()
        asset = d.asset
        self.delete_at(d.ok_canvas, (100, 110), '删除生成范围 1')
        self.assertEqual(len(d.roi_regions()), 1)
        self.assertIs(d.asset, asset)
        recipe = Path(self.temp.name)/'recipe.json'
        d.save_recipe_to(recipe)
        d.apply_recipe(str(recipe))
        self.assertEqual(len(d.roi_regions()), 1)
        d.tabs.setCurrentIndex(1)
        d.ng_mode_picker.setCurrentIndex(d.ng_mode_picker.findData('roi'))
        self.app.processEvents()
        self.delete_at(d.ng_canvas, (100, 110), '删除缺陷轮廓')
        self.assertIsNone(d.asset)
        self.assertEqual(len(d.roi_regions()), 1)
        self.assertIsNone(d.ng_documents[d.current_ng_index].asset)
        self.assertEqual(d.ng_documents[d.current_ng_index].rois, tuple(d.rois))
        self.delete_at(d.ng_canvas, (60, 70), '删除生成范围 1')
        self.assertEqual(d.roi_regions(), [])
        self.assertEqual(d.roi, (0., 0., 1., 1.))
        self.assertFalse(any(b.text() == '撤销上一框' for b in d.findChildren(QPushButton)))

    def test_full_image_layout_and_right_drag_polygon_finish(self):
        d = self.d
        canvas = d.ng_canvas
        area = next(a for a in d.findChildren(CanvasArea) if a.canvas == canvas)
        self.assertNotIsInstance(area, QScrollArea)
        self.assertEqual(canvas.height(), area.height())
        self.assertEqual(canvas.verticalScrollBar().maximum(), 0)
        self.assertGreater(d.workspace_area.verticalScrollBar().maximum(), 0)
        self.assertEqual(area.height(), d.workspace_area.viewport().height() * 2 // 3)
        self.assertEqual(canvas.image.size, (400, 900))
        scrollbar = d.workspace_area.verticalScrollBar()
        scrollbar.setValue(80)
        before_drag = scrollbar.value()
        canvas.set_mode('polygon')
        canvas.draft = [(50, 50), (100, 50), (90, 80)]
        start = canvas.mapFromScene(QPointF(60, 60))
        QTest.mousePress(canvas.viewport(), Qt.MouseButton.RightButton, pos=start)
        QTest.mouseMove(canvas.viewport(), start + QPointF(45, 45).toPoint(), 20)
        QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.RightButton, pos=start + QPointF(45, 45).toPoint())
        self.assertEqual(len(canvas.draft), 3)
        self.assertLess(scrollbar.value(), before_drag)
        self.assertTrue(canvas.auto_fit)
        self.assertIsNone(QApplication.activePopupWidget())
        QTest.mouseClick(canvas.viewport(), Qt.MouseButton.RightButton, pos=start)
        self.assertEqual(canvas.draft, [])
        self.assertIsNone(QApplication.activePopupWidget())
        self.window.resize(1180,760)
        for _ in range(10):self.app.processEvents()
        self.assertEqual(canvas.verticalScrollBar().maximum(),0)
        self.assertEqual(canvas.horizontalScrollBar().maximum(),0)
        canvas.set_empty('导入图像')
        for _ in range(5):self.app.processEvents()
        self.assertEqual(area.height(), 180)

    def test_all_three_images_fit_available_width_and_bounded_height(self):
        d=self.d;heights=[]
        for canvas,size in ((d.ok_canvas,(200,1600)),(d.ng_canvas,(1600,200)),(d.preview_canvas,(400,700))):
            canvas.set_image(Image.new('L',size,180))
        for index,canvas in enumerate((d.ok_canvas,d.ng_canvas,d.preview_canvas)):
            d.tabs.setCurrentIndex(index)
            for _ in range(15):self.app.processEvents()
            area=next(a for a in d.findChildren(CanvasArea) if a.canvas is canvas)
            content=d.workspace_area.widget()
            bottom=canvas.mapTo(content,QPoint(0,canvas.height())).y()
            self.assertLess(d.preview_btn.mapToGlobal(d.preview_btn.rect().bottomLeft()).y(),
                            d.workspace_area.mapToGlobal(QPoint()).y())
            self.assertGreater(d.export_btn.mapTo(content,QPoint()).y(),bottom)
            self.assertEqual(canvas.verticalScrollBar().maximum(),0)
            self.assertEqual(canvas.horizontalScrollBar().maximum(),0)
            self.assertLessEqual(canvas.width(),d.workspace_area.viewport().width())
            top=canvas.mapFromScene(QPointF(0,0))
            end=canvas.mapFromScene(QPointF(*canvas.image.size))
            self.assertGreaterEqual(top.x(),0);self.assertGreaterEqual(top.y(),0)
            self.assertLessEqual(end.x(),canvas.viewport().width())
            self.assertLessEqual(end.y(),canvas.viewport().height())
            self.assertTrue(end.x()-top.x() >= canvas.viewport().width()-16 or
                            end.y()-top.y() >= canvas.viewport().height()-16)
            self.assertEqual(canvas.image.size,((200,1600),(1600,200),(400,700))[index])
            heights.append(area.height())
        self.assertEqual(heights[0], heights[2])
        self.assertLessEqual(heights[0], CanvasArea.MAX_HEIGHT)
        self.assertLess(heights[1], heights[0])

    def test_wide_image_repeated_preview_preserves_button_and_scroll_position(self):
        d = self.d
        self.window.resize(1180, 720)
        ok = Path(self.temp.name) / 'landscape.bmp'
        Image.new('L', (2047, 1151), 190).save(ok)
        d.add_ok([str(ok)])
        d.tabs.setCurrentIndex(0)
        QTest.qWait(50)
        scroll = d.workspace_area.verticalScrollBar()
        scroll.setValue(min(50, scroll.maximum()))
        position = scroll.value()
        self.assertGreater(position, 0)
        preview_button_top = d.preview_btn.mapToGlobal(QPoint()).y()
        for button in (d.preview_btn, d.next_btn):
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
            deadline = time.monotonic() + 20
            while d.is_busy() and time.monotonic() < deadline:
                QTest.qWait(10)
            QTest.qWait(30)
            self.assertFalse(d.is_busy())
            self.assertIsNotNone(d.preview_result, d.message.text())
            self.assertEqual(d.preview_result[0].size, (2047, 1151))
            self.assertEqual(d.tabs.currentIndex(), 2)
            self.assertTrue(button.hasFocus())
            self.assertEqual(scroll.value(), position)
            self.assertEqual(d.preview_btn.mapToGlobal(QPoint()).y(), preview_button_top)
            self.assertLessEqual(d.preview_canvas.height(), d.workspace_area.viewport().height() * 2 // 3)


if __name__ == '__main__':
    unittest.main()
