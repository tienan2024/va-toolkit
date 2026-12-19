"""Selecting physical hardware must not leave a different model in the calculation."""
import copy,sys,tempfile,unittest
from dataclasses import replace
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'src'))
from PySide6.QtWidgets import QApplication
from camera_ui import CameraPage
from camera_model import CameraSettings,config_dict,import_mfs_text,reference_settings
from camera_options import PRESETS,model_preset
from camera_presets import CameraPresetStore
from camera_transaction import compare
from test_camera import FakeCamera


class CameraDeviceMatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])

    @staticmethod
    def device(model,uid='test:mono'):
        return {'model':model,'uid':uid,'serial':'TEST','transport':'GigE','virtual':True}

    def scan(self,page,*devices):
        page.finished_result('scan',{'sdk_version':'TEST','devices':list(devices)})

    def test_enumeration_and_switch_follow_device_keep_inputs_and_selected_uid(self):
        p=CameraPage()
        try:
            p.controls['target_width_mm'].setValue(210);p.controls['target_length_mm'].setValue(330)
            p.controls['gain'].setValue(2.9079);p.recalculate();p.toggle_value_lock('target_width_mm',True)
            mono=self.device('MV-CL024-91GM');area=self.device('MV-CS050-60GC V5','test:area')
            self.scan(p,mono,area)
            self.assertEqual(p.camera_type.currentData(),'line2k');self.assertFalse(p.camera_type.isEnabled())
            self.assertEqual(p.settings(False).sensor_height,2)
            self.assertEqual(p.controls['target_width_mm'].value(),210);self.assertIn('target_width_mm',p.fixed_values)
            self.assertEqual(p.controls['target_length_mm'].value(),330);self.assertEqual(p.controls['gain'].value(),2.9079)
            p.device.setCurrentIndex(1)
            self.assertEqual(p.camera_type.currentData(),'area5mp_color');self.assertFalse(p.form_tabs.isTabVisible(1))
            self.assertEqual(p.settings(False).frame_selector,'FrameStart');self.assertEqual(p.settings(False).focal_length_mm,6)
            self.assertEqual(p.settings(False).frame_line,'Line0')
            self.assertEqual(p.settings(False).exposure_us,45)
            self.assertEqual(p.settings(False).input_format,'')
            self.assertFalse(p.settings(False).output4_enabled)
            self.assertEqual(p.controls['frame_line'].count(),2)
            self.assertFalse(p.area_roi_height.isHidden())
            p.area_roi_height.setValue(1600)
            self.assertEqual(p.settings(False).height_override,1600)
            self.scan(p,area,mono)
            self.assertEqual(p.selected_uid(),area['uid']);self.assertEqual(p.camera_type.currentData(),'area5mp_color')
            self.assertIsNone(p.preview);self.assertFalse(p.write_button.isEnabled())
            self.scan(p)
            self.assertIsNone(p.selected_uid());self.assertTrue(p.camera_type.isEnabled())
        finally:p.close()

    def test_presets_and_configs_cannot_replace_selected_hardware(self):
        with tempfile.TemporaryDirectory() as folder:
            p=CameraPage();p.preset_store=CameraPresetStore(Path(folder)/'presets.json')
            try:
                self.scan(p,self.device('MV-CL024-91GM'))
                saved=copy.deepcopy(p.preset_store.data);p.apply_page_preset('material')
                self.assertEqual(p.camera_type.currentData(),'line2k');self.assertEqual(p.preset_store.data,saved)
                p.load_settings(replace(p.settings(False),camera_model_id='MV-CL042-91GM',sensor_width=4096,focal_length_mm=25,target_length_mm=450))
                self.assertEqual(p.camera_type.currentData(),'line2k');self.assertEqual(p.settings(False).sensor_width,2048)
                self.assertEqual(p.settings(False).focal_length_mm,12);self.assertEqual(p.settings(False).target_length_mm,450)
            finally:p.close()

    def test_readback_uses_sensor_geometry_not_roi_and_preserves_draft(self):
        p=CameraPage()
        try:
            p.controls['pixel_format'].setCurrentText('Mono8');p.controls['gain'].setValue(2.9079)
            self.scan(p,self.device('MV-CL024-91GM'))
            data={'device':self.device('MV-CL024-91GM'),'sensor_width':2048,'sensor_height':65535,
                  'scan_type':'Linescan','limits':{},'pixel_format':{'value':'Mono8','choices':['Mono8']},
                  'snapshot':None,'trigger_io_choices':{},'output_source_choices':{}}
            p.finished_result('inspect',data)
            self.assertEqual(p.camera_type.currentData(),'line2k');self.assertEqual(p.settings(False).sensor_height,2)
            self.assertEqual(p.controls['gain'].value(),2.9079);self.assertEqual(p.controls['pixel_format'].currentData(),'Mono8')
            self.assertEqual(p.result_tabs.currentIndex(),1);self.assertFalse(p.write_button.isEnabled())
            self.assertEqual(p.geometry['sensor_width'],2048)
        finally:p.close()

    def test_unknown_device_never_inherits_previous_lens_or_version_guess(self):
        p=CameraPage()
        try:
            self.assertIsNone(model_preset('MV-CS050-60GM V4'))
            for preset in PRESETS.values():self.assertIs(model_preset(' '+preset['model'].lower()+' '),preset)
            unknown=self.device('Unknown Model V6');self.scan(p,unknown)
            self.assertEqual(p.camera_type.currentData(),'custom');self.assertIn('Unknown Model V6',p.camera_type.currentText())
            self.assertEqual(p.settings(False).camera_model_id,'Unknown Model V6')
            self.assertEqual(p.settings(False).pixel_pitch_um,0);self.assertEqual(p.settings(False).focal_length_mm,0)
            p.controls['pixel_pitch_um'].setValue(5);p.controls['focal_length_mm'].setValue(16)
            self.scan(p,unknown)
            self.assertEqual(p.settings(False).pixel_pitch_um,5);self.assertEqual(p.settings(False).focal_length_mm,16)
        finally:p.close()

    def test_cs050_without_v5_restores_area_settings_even_from_old_custom_config(self):
        p=CameraPage()
        try:
            p.load_settings(replace(reference_settings(), camera_model_id='MV-CS050-60GM',
                                    working_distance_mm=200, framing_source='distance', height_override=3800))
            self.scan(p,self.device('MV-CS050-60GM'))
            settings=p.settings(False)
            self.assertEqual(p.camera_type.currentData(),'area5mp_standard')
            self.assertEqual((settings.kind,settings.sensor_width,settings.sensor_height),('area',2448,2048))
            self.assertEqual((settings.pixel_pitch_um,settings.focal_length_mm),(3.45,6))
            self.assertEqual((settings.frame_selector,settings.frame_line,settings.height_override),('FrameBurstStart','Line0',0))
            self.assertFalse(p.form_tabs.isTabVisible(1))
            self.assertIsNotNone(p.plan)
            self.assertNotIn('PreDivider',{node['key'] for node in p.plan['nodes']})
            self.assertTrue(any('281.5 × 235.5 mm' in error for error in p.plan['blocking']))
            self.assertEqual(model_preset(settings.camera_model_id)['reference_fps'],23)
            self.assertEqual(model_preset('MV-CS050-60GM V5')['reference_fps'],24.4)
        finally:p.close()

    def test_mono_area_mfs_trigger_mode_survives_import_until_field_preset_is_applied(self):
        p=CameraPage()
        try:
            self.scan(p,self.device('MV-CS050-60GM'))
            s,_=import_mfs_text('TriggerSelector FrameBurstStart\nTriggerMode Off\nExposureTime 5000',p.settings())
            p.load_settings(s)
            self.assertFalse(p.controls['frame_trigger_enabled'].isChecked())
            self.assertEqual(p.settings().exposure_us,5000)
            self.assertFalse(p.controls['frame_line'].isEnabled())
            trigger=[node for node in p.plan['nodes'] if node['key'].startswith('Trigger')]
            self.assertEqual(trigger,[{'key':'TriggerMode','kind':'enum','value':'Off','selectors':{'TriggerSelector':'FrameBurstStart'}}])
            p.controls['frame_trigger_enabled'].setChecked(True)
            p.recalculate()
            self.assertIn('TriggerSource',{node['key'] for node in p.plan['nodes']})
            with tempfile.TemporaryDirectory() as folder:
                p.preset_store=CameraPresetStore(Path(folder)/'presets.json')
                p.apply_page_preset('trigger')
                p.apply_page_preset('imaging')
                self.assertTrue(p.settings().frame_trigger_enabled)
                self.assertEqual(p.settings().frame_line,'Software')
                self.assertEqual((p.settings().exposure_us,p.settings().pixel_format),(1000,'Mono8'))
        finally:p.close()

    def test_switching_between_field_camera_variants_changes_only_model_and_pixel_format(self):
        p=CameraPage()
        try:
            gc=self.device('MV-CS050-60GC','test:color')
            gm=self.device('MV-CS050-60GM','test:mono')
            self.scan(p,gc,gm)
            p.load_cs050_field_reference()
            color=p.settings()
            p.device.setCurrentIndex(1)
            mono=p.settings()
            self.assertEqual(mono,replace(color,camera_model_id=gm['model'],pixel_format='Mono8'))
            self.assertEqual(mono.frame_line,'Software')
            pixel=p.controls['pixel_format']
            self.assertEqual([pixel.itemData(i) for i in range(pixel.count())],['','Mono8'])
            p.load_settings(replace(mono,pixel_format='BayerGR8'))
            self.assertFalse(pixel.model().item(pixel.currentIndex()).isEnabled())
            self.assertTrue(any('黑白像素格式' in reason for reason in p.plan['blocking']))
        finally:p.close()

    def test_write_plan_rejects_different_model_even_at_same_resolution(self):
        camera=FakeCamera();camera.device['model']='MV-CL024-91GM'
        result=compare(camera,replace(CameraSettings(),camera_model_id='MV-CL024-91GC'))
        self.assertFalse(result['ready']);self.assertTrue(any('配置机型' in e for e in result['errors']))
        self.assertFalse(camera.commands)


if __name__=='__main__':unittest.main()
