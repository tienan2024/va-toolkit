"""Actual Qt RGB workflow with synthetic, clearly labelled fixtures."""
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

import numpy as np
from PIL import Image, ImageDraw
from PySide6.QtWidgets import QApplication, QFileDialog, QPushButton

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT / 'src'))
from toolbox import ToolboxWindow
from engine import load_image, save_recipe
from vt_xml import ROOT_TYPE


class RGBDesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        cls.app.setStyle('Fusion')

    def wait(self,target):
        until=time.monotonic()+30
        while target.is_busy() and time.monotonic()<until:
            self.app.processEvents();time.sleep(.01)
        self.app.processEvents()
        self.assertFalse(target.is_busy())

    def test_convert_selected_images_and_resume_recipe(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            copies = root / 'copies'
            copies.mkdir()
            ok = root / 'ok.bmp'
            Image.new('L', (120, 100), 190).save(ok)
            ng = root / 'ng.bmp'
            original = Image.new('RGB', (100, 100), (220, 180, 130))
            ImageDraw.Draw(original).rectangle((30, 30, 65, 65), fill=(45, 55, 65))
            original.save(ng)
            untouched = ng.read_bytes()
            menu = root / 'FlawFileMenu.txt'
            menu.write_bytes(b'ng.bmp;87\r\n')
            ng_xml = ng.with_suffix('.xml')
            xml_bytes = (f'<{ROOT_TYPE}><_ImagePath>{ng}</_ImagePath>'
                         f'<_ItemsData /><testPoint>12</testPoint></{ROOT_TYPE}>').encode()
            ng_xml.write_bytes(xml_bytes)
            window = ToolboxWindow()
            window.show()
            window.select_page(1)
            defect = window.defect
            try:
                defect.add_ok([str(ok)])
                defect.add_ng([str(ng)])
                defect.set_asset([(25,25), (75,25), (75,75), (25,75)])
                defect.set_roi([(10,10), (100,10), (100,85), (10,85)])
                mask = defect.asset.mask.tobytes()
                roi = defect.roi_regions()
                menus = [button.menu() for button in defect.controls.findChildren(QPushButton)
                         if button.text() == '转换颜色格式']
                ok_menu, ng_menu = menus
                with patch.object(QFileDialog, 'getExistingDirectory', return_value=str(copies)):
                    ng_menu.actions()[0].trigger()
                self.wait(defect)
                self.assertEqual(defect.asset.pixels.mode, 'L', defect.message.text())
                self.assertEqual(defect.asset.mask.tobytes(), mask)
                self.assertEqual(defect.roi_regions(), roi)
                self.assertEqual(ng.read_bytes(), untouched)
                converted_ng = Path(defect.ng_path)
                self.assertEqual((converted_ng.parent / menu.name).read_bytes(),
                                 f'{converted_ng.name};87\r\n'.encode())
                xml = ET.parse(converted_ng.with_suffix('.xml'))
                self.assertEqual(xml.findtext('_ImagePath'), str(converted_ng))
                self.assertEqual(xml.findtext('testPoint'), '12')
                self.assertEqual(ng_xml.read_bytes(), xml_bytes)
                self.assertEqual(menu.read_bytes(), b'ng.bmp;87\r\n')
                self.assertEqual(defect.asset.provenance['original_source_ng'], str(ng))
                self.assertEqual(load_image(defect.ng_path).tobytes(), original.convert('L').tobytes())
                defect.preview()
                self.wait(defect)
                self.assertEqual(defect.preview_result[0].mode, 'L')
                recipe = root / 'pool.json'
                defect.save_recipe_to(recipe)
                defect.apply_recipe(str(recipe))
                self.assertEqual(defect.ng_image.mode, 'L')
                self.assertTrue(defect._has_full_ng())
                with patch.object(QFileDialog, 'getExistingDirectory', return_value=str(copies)):
                    ok_menu.actions()[-1].trigger()
                    self.wait(defect)
                    ng_menu.actions()[0].trigger()
                    self.wait(defect)
                self.assertEqual(defect.ok_canvas.image.mode, 'RGB')
                self.assertEqual(defect.asset.pixels.mode, 'RGB')
                self.assertEqual(len(set(defect.asset.pixels.getpixel((20, 20)))), 1)
                self.assertEqual(defect.asset.reference_rgb, (defect.asset.reference_gray,) * 3)
                self.assertEqual(defect.asset.mask.tobytes(), mask)
                defect.preview()
                self.wait(defect)
                self.assertEqual(defect.preview_result[0].mode, 'RGB')
            finally:
                window.close()
                self.app.processEvents()

    def test_rgb_conversion_handoff_preview_export_and_recipe(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder); inputs=root/'input'; inputs.mkdir()
            base=Image.new('RGB',(400,320),(180,150,115))
            ok=inputs/'TEST_ONLY_RGB_OK.bmp';base.save(ok)
            ng=Image.new('RGB',(150,150),(220,190,160))
            ImageDraw.Draw(ng).ellipse((55,50,95,95),fill=(35,65,100))
            ng_path=root/'TEST_ONLY_RGB_NG.bmp';ng.save(ng_path)
            w=ToolboxWindow();w.show()
            try:
                c=w.converter;c.set_input(str(inputs));self.wait(c)
                c.width.setValue(420);c.height.setValue(340)
                c.output_root.setText(str(root/'converted'));c.start();self.wait(c)
                self.assertEqual(len(c.results),1)
                c.send()
                d=w.defect
                self.assertEqual(d.ok_canvas.image.mode,'RGB')
                self.assertIn('24 位 RGB',d.ok_info.text())
                d.load_ng(str(ng_path))
                d.set_asset([(40,35),(110,35),(110,110),(40,110)])
                self.assertEqual(d.asset.pixels.mode,'RGB')
                self.assertIn('RGB',d.ng_info.text())
                # Thumbnail must retain distinct R/G/B values.
                thumb=d.asset_thumb.pixmap().toImage()
                color=thumb.pixelColor(thumb.width()//2,thumb.height()//2)
                self.assertNotEqual(color.red(),color.blue())
                d.samples.setValue(2);d.preview();self.wait(d)
                self.assertIsNotNone(d.preview_result,d.message.text())
                self.assertEqual(d.preview_result[0].mode,'RGB')
                d.output_path.setText(str(root/'generated'));d.export();self.wait(d)
                self.assertIsNotNone(d.last_run,d.message.text())
                run=Path(d.last_run)
                self.assertEqual(json.loads((run/'summary.json').read_text(encoding='utf-8'))['completed'],2)
                with Image.open(c.results[0]) as source:
                    source_pixels=np.asarray(source)
                for output in (run/'images').glob('*.bmp'):
                    with Image.open(output) as im, Image.open(run/'masks'/f'{output.stem}.png') as mask:
                        self.assertEqual(im.mode,'RGB')
                        self.assertEqual(im.size,(420,340))
                        np.testing.assert_array_equal(np.any(np.asarray(im)!=source_pixels,axis=2),np.asarray(mask)>0)
                recipe=root/'rgb-recipe.json'
                save_recipe(recipe,d.asset,d.settings(),d.ok_paths)
                d.apply_recipe(str(recipe))
                self.assertEqual(d.asset.pixels.mode,'RGB')
                self.assertEqual(d.ng_canvas.image.mode,'RGB')
                d.preview();self.wait(d)
                self.assertEqual(d.preview_result[0].mode,'RGB')
                w.page_title.setText('缺陷合成 · RGB 人工测试数据')
                w.resize(1440,900);self.app.processEvents()
                (ROOT/'verification').mkdir(exist_ok=True)
                self.assertTrue(w.grab().save(str(ROOT/'verification/toolbox_rgb.png')))
            finally:
                w.close();self.app.processEvents()


if __name__=='__main__':
    unittest.main(verbosity=2)
