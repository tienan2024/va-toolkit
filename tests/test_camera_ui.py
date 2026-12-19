import sys
from pathlib import Path
import time
import unittest
from dataclasses import fields
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT / 'src'));sys.path.insert(0,str(ROOT/'tests'))
from PySide6.QtWidgets import QApplication,QStyle,QStyleOptionSpinBox
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from camera_model import CameraSettings,workflow_settings
from camera_transaction import compare,apply_comparison,UserSetBackupError
from test_camera import FakeCamera
from toolbox import ToolboxWindow


class CameraDesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])

    def wait(self,page):
        end=time.monotonic()+10
        while page.is_busy() and time.monotonic()<end:self.app.processEvents();time.sleep(.01)
        self.app.processEvents();self.assertFalse(page.is_busy(),page.message.text())

    def test_area_working_distance_remains_primary_after_material_edit(self):
        w=ToolboxWindow();p=w.camera
        try:
            p.camera_type.setCurrentIndex(p.camera_type.findData('area5mp'))
            p.controls['working_distance_mm'].setValue(200)
            p.recalculate()
            before=[field.text() for field in p.target_fov_fields.values()]
            self.assertEqual(before,['281.520','235.520'])
            self.assertTrue(all(field.isReadOnly() for field in p.target_fov_fields.values()))
            self.assertTrue(p.controls['vertical_margin_percent'].isHidden())
            p.controls['target_width_mm'].setValue(220)
            p.controls['target_length_mm'].setValue(160)
            p.recalculate()
            self.assertEqual(p.settings().framing_source,'distance')
            self.assertEqual(p.settings().working_distance_mm,200)
            self.assertEqual([field.text() for field in p.target_fov_fields.values()],before)
        finally:w.close();self.app.processEvents()

    def test_fourth_page_offline_calculation_and_area_fields(self):
        w=ToolboxWindow();p=w.camera
        try:
            w.select_page(3);self.assertTrue(w.camera_nav.isChecked());self.assertEqual(w.pages.count(),7)
            self.assertEqual(p.controls['measured_product_width_px'].value(),0)
            self.assertTrue(p.controls['auto_frequency'].isChecked())
            self.assertEqual(p.settings().camera_model_id,'MV-CL024-91GM')
            self.assertEqual(p.settings().line_inverters,{'Line0':True,'Line4':True})
            self.assertEqual((p.plan['metrics']['width'],p.plan['metrics']['height']),(2048,3000))
            self.assertEqual(p.line_results['product_aspect_ratio'][1].text(),'1.5')
            self.assertEqual(p.line_results['height'][1].text(),'3000')
            width=p.controls['measured_product_width_px']
            self.assertIn('2000',width.cleanText())
            width.setValue(1800.9)
            p.recalculate()
            self.assertEqual(p.line_results['height'][1].text(),'2701')
            width.setValue(0)
            p.recalculate()
            self.assertEqual(p.line_results['height'][1].text(),'3000')
            p.load_settings(workflow_settings())
            self.assertFalse(p.plan['blocking']);self.assertEqual(p.plan['metrics']['lines_per_product'],4000)
            self.assertFalse(p.write_button.isEnabled())
            s=CameraSettings(kind='area',target_length_mm=120,frame_selector='FrameStart');p.load_settings(s)
            self.assertFalse(p.controls['multiplier'].isEnabled());self.assertTrue(p.controls['sensor_height'].isEnabled())
            self.assertIsNone(p.plan['metrics']['lines_per_product']);self.assertFalse(p.plan['blocking'])
        finally:w.close();self.app.processEvents()

    def test_simple_default_and_reveal_settings_details_and_camera_actions(self):
        w=ToolboxWindow();w.show();w.select_page(3);p=w.camera;self.app.processEvents()
        try:
            self.assertEqual(p.metrics.rowCount(),9);self.assertFalse(p.form_tabs.isTabVisible(p.basic_tab_count))
            self.assertGreaterEqual(p.metrics.viewport().height(),sum(p.metrics.rowHeight(i) for i in range(p.metrics.rowCount())))
            # Qt frame borders may share up to two logical pixels at fractional DPI.
            self.assertLessEqual(p.metrics.geometry().bottom(),p.optics_summary.geometry().top()+2)
            self.assertFalse(p.devices_bar.isHidden());self.assertFalse(p.device_actions.isHidden());self.assertTrue(p.tabs.isHidden())
            self.assertFalse(p.result_tabs.isHidden());self.assertEqual(p.result_tabs.count(),4)
            self.assertFalse(p.controls['target_width_mm'].isHidden());self.assertTrue(p.controls['focal_length_mm'].isHidden())
            p.advanced_button.click();self.assertTrue(p.form_tabs.isTabVisible(p.basic_tab_count));self.assertEqual(p.form_tabs.currentIndex(),4)
            p.advanced_button.click();self.assertEqual(p.form_tabs.currentIndex(),0)
            p.details_button.click();self.assertFalse(p.tabs.isHidden());self.assertTrue(p.frame_preview.isHidden())
            p.connection_button.click();self.assertTrue(p.devices_bar.isHidden());self.assertFalse(p.device_actions.isHidden())
            self.assertNotIn('product_pitch_mm',p.controls);self.assertNotIn('allow_overheight',p.controls)
            s=CameraSettings(target_length_mm=280,image_vertical_margin_mm=10)
            p.load_settings(s);self.assertEqual(p.plan['metrics']['height'],2867)
            self.assertEqual(p.metrics.item(2,1).text(),'0.875')
            p.controls['precision_source'].setCurrentIndex(p.controls['precision_source'].findData('optics'));p.recalculate()
            self.assertIsNone(p.plan);self.assertEqual(p.metrics.rowCount(),0)
            self.assertFalse(p.controls['focal_length_mm'].isHidden());self.assertTrue(p.controls['fov_width_mm'].isHidden())
            p.controls['focal_length_mm'].setValue(25);p.controls['pixel_pitch_um'].setValue(7);p.recalculate()
            self.assertIsNotNone(p.plan);self.assertAlmostEqual(p.plan['metrics']['x_mm_per_px'],.112)
        finally:w.close();self.app.processEvents()

    def test_styled_controls_keep_popup_selection_and_distinct_plus_minus_hit_targets(self):
        w=ToolboxWindow();w.show();w.select_page(3);p=w.camera;self.app.processEvents()
        try:
            combo=p.controls['optics_method'];combo.showPopup();self.app.processEvents()
            self.assertTrue(combo.view().isVisible());self.assertGreaterEqual(combo.view().sizeHintForRow(0),32)
            QTest.keyClick(combo,Qt.Key.Key_Down);QTest.keyClick(combo,Qt.Key.Key_Return);self.app.processEvents()
            self.assertEqual(combo.currentData(),'thin_lens');p.recalculate()
            p.form_tabs.setCurrentIndex(1)
            p.controls['auto_frequency'].setChecked(False);p.recalculate();self.app.processEvents()
            spin=p.controls['multiplier'];option=QStyleOptionSpinBox();spin.initStyleOption(option)
            up=spin.style().subControlRect(QStyle.ComplexControl.CC_SpinBox,option,QStyle.SubControl.SC_SpinBoxUp,spin)
            down=spin.style().subControlRect(QStyle.ComplexControl.CC_SpinBox,option,QStyle.SubControl.SC_SpinBoxDown,spin)
            self.assertFalse(up.intersects(down));self.assertTrue(spin.rect().contains(up));self.assertTrue(spin.rect().contains(down))
            before=spin.value();QTest.mouseClick(spin,Qt.MouseButton.LeftButton,pos=up.center())
            self.assertEqual(spin.value(),before+spin.singleStep())
            QTest.mouseClick(spin,Qt.MouseButton.LeftButton,pos=down.center());self.assertEqual(spin.value(),before)
            self.assertGreaterEqual(spin.height(),28);self.assertEqual(p.camera_type.height(),36)
        finally:w.close();self.app.processEvents()

    def test_legacy_height_and_pitch_are_replaced_by_current_product_ratio(self):
        from camera_model import settings_from_dict
        w=ToolboxWindow();w.show();w.select_page(3);p=w.camera
        try:
            old = settings_from_dict({'schema':'vt-camera-config/1','product_pitch_mm':300,'height_override':2200})
            p.load_settings(old)
            self.assertEqual(p.plan['metrics']['height'], 3072)
            self.assertTrue(p.controls['height_override'].isHidden())
            self.assertNotIn('line_y_source', p.controls)
            self.assertFalse(p.plan['blocking'])
        finally:w.close();self.app.processEvents()

    def test_mvs_tabs_presets_inverse_optics_and_bilingual_device_options(self):
        w=ToolboxWindow();w.select_page(3);p=w.camera
        try:
            self.assertEqual([p.form_tabs.tabText(i) for i in range(3)],['材料与视野','倍分频','采集触发'])
            self.assertIn('horizontal_margin_percent',p.controls)
            p.camera_type.setCurrentIndex(p.camera_type.findData('line2k'));p.recalculate()
            self.assertEqual(p.settings().sensor_width,2048);self.assertEqual(p.settings().pixel_pitch_um,7)
            self.assertEqual(p.settings().focal_length_mm,12);self.assertFalse(p.controls['focal_length_mm'].isEnabled())
            self.assertEqual((p.settings().frame_line,p.settings().encoder_line),('Line3','Line1'))
            p.camera_type.setCurrentIndex(p.camera_type.findData('area5mp'));p.recalculate()
            p.controls['target_length_mm'].setValue(300);p.recalculate()
            self.assertTrue(p.line_trigger_group.isHidden());self.assertEqual(p.settings().frame_selector,'FrameStart')
            self.assertFalse(any(n['key']=='EncoderSourceA' for n in p.plan['nodes']))
            p.optical_mode.setCurrentIndex(p.optical_mode.findData('precision_to_wd'));p.controls['x_mm_per_px'].setValue(.15);p.recalculate()
            self.assertTrue(p.controls['x_mm_per_px'].isEnabled());self.assertFalse(p.controls['working_distance_mm'].isEnabled())
            self.assertAlmostEqual(p.controls['working_distance_mm'].value(),.15*6/.00345,places=3)
            self.assertFalse(p.plan['blocking'])
            p.advanced_button.click();self.assertFalse(p.form_tabs.isTabVisible(1))
            p.camera_type.setCurrentIndex(p.camera_type.findData('line4k'));p.recalculate()
            self.assertFalse(p.line_trigger_group.isHidden());self.assertTrue(p.form_tabs.isTabVisible(1))
            p.output_caps={'Line0':{'status':'readable','choices':['ExposureStartActive','CounterActive']}}
            p.refresh_output_choices();source=p.controls['output0_source']
            self.assertFalse(source.isEditable());source.setCurrentIndex(source.findData('CounterActive'));p.recalculate()
            raw=p.settings().output0_source;self.assertEqual(source.currentText(),'计数器有效')
            p.language_box.setCurrentIndex(p.language_box.findData('en'))
            self.assertEqual(source.currentText(),'CounterActive');self.assertEqual(p.settings().output0_source,raw)
            self.assertEqual(p.form_tabs.tabText(3),'Digital IO')
            p.optical_mode.setCurrentIndex(p.optical_mode.findData('fov'));p.recalculate()
            self.assertAlmostEqual(p.controls['x_mm_per_px'].value(),p.plan['metrics']['x_mm_per_px'],places=6)
            form=p.field_forms['working_distance_mm']
            self.assertTrue(form.isRowHidden(p.controls['working_distance_mm']))
        finally:w.close();self.app.processEvents()

    def test_compare_invalidation_background_write_and_close_protection(self):
        w=ToolboxWindow();w.show();w.select_page(3);p=w.camera;camera=FakeCamera()
        p.load_settings(CameraSettings())
        try:
            p.device.addItem('SIMULATED CAMERA',camera.device['uid']);p.device.setCurrentIndex(1)
            with patch('camera_ui.preview_camera',side_effect=lambda uid,s,sdk:compare(camera,s)):
                p.start_job('compare');self.wait(p)
            self.assertTrue(p.write_button.isEnabled());self.assertEqual(p.compare_table.rowCount(),len(p.plan['nodes']))
            p.controls['gain'].setValue(1.2);self.assertFalse(p.write_button.isEnabled());p.recalculate()
            with patch('camera_ui.preview_camera',side_effect=lambda uid,s,sdk:compare(camera,s)):
                p.start_job('compare');self.wait(p)
            with patch.object(p,'confirm_write',return_value=False) as confirm,patch.object(p,'launch') as launch:
                p.start_write();launch.assert_not_called();self.assertTrue(p.write_button.isEnabled())
            self.assertEqual(confirm.call_args.args[0]['device']['serial'],camera.device['serial'])
            with (patch.object(p,'confirm_write',return_value=True),
                  patch('camera_ui.write_camera',side_effect=lambda report,sdk,progress:apply_comparison(camera,report,progress))):
                p.start_write();self.assertTrue(p.is_busy());self.assertFalse(p.files_button.isEnabled());self.assertFalse(p.connection_button.isEnabled())
                w.close();self.assertTrue(w.isVisible());self.wait(p)
            self.assertEqual(p.last_report['status'],'passed');self.assertFalse(p.write_button.isEnabled())
            self.assertFalse(p.output_caps);self.assertEqual(p.compare_table.rowCount(),0)
            self.assertIn('UserSet1',p.message.text());self.assertTrue(p.form_panel.isEnabled())
            self.assertTrue(p.files_button.isEnabled());self.assertTrue(p.connection_button.isEnabled())
        finally:w.close();self.app.processEvents()

    def test_confirmation_names_the_user_set_change_and_a_failed_backup_offers_an_unbacked_write(self):
        w=ToolboxWindow();w.show();w.select_page(3);p=w.camera;camera=FakeCamera()
        p.load_settings(CameraSettings())
        try:
            p.device.addItem('SIMULATED CAMERA',camera.device['uid']);p.device.setCurrentIndex(1)
            with patch('camera_ui.preview_camera',side_effect=lambda uid,s,sdk:compare(camera,s)):
                p.start_job('compare');self.wait(p)
            asked=[]
            with patch.object(p,'ask',side_effect=lambda title,text,accept:asked.append(text) or False):
                p.start_write()
            self.assertIn('由 Default 改为 UserSet1',asked[0]);self.assertIn(camera.device['serial'],asked[0])
            self.assertIn('备份',asked[0]);self.assertFalse(p.is_busy());self.assertIn('已取消写入',p.message.text())
            def write(report,sdk,progress,backup=True):
                if backup:raise UserSetBackupError('写入前未能备份 UserSet1，相机未做任何修改。原因：TEST_ONLY',{'status':'backup_failed'})
                return apply_comparison(camera,report,progress)
            offered=[]
            with (patch.object(p,'confirm_write',return_value=True),patch('camera_ui.write_camera',side_effect=write),
                  patch.object(p,'ask',side_effect=lambda title,text,accept:offered.append(text) or True)):
                p.start_write()
                end=time.monotonic()+20
                while (not offered or p.is_busy()) and time.monotonic()<end:self.app.processEvents();time.sleep(.01)
                self.wait(p)
            self.assertEqual(len(offered),1);self.assertIn('TEST_ONLY',offered[0])
            self.assertEqual(p.last_report['status'],'passed');self.assertIn('未备份',p.message.text())
        finally:w.close();self.app.processEvents()


if __name__=='__main__':unittest.main()
