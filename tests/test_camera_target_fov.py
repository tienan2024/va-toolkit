import math,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'src'))
from camera_model import workflow_settings,calculate,config_dict,settings_from_dict,CameraError


class TargetFovTests(unittest.TestCase):
    def test_material_pixels_exclude_margins_and_distance_is_reversible(self):
        settings=workflow_settings();m=calculate(settings)['metrics']
        self.assertEqual((m['material_width_px'],m['material_height_px']),(1862,3724))
        self.assertEqual(m['material_pixel_count'],1862*3724)
        for method in ('quick','thin_lens'):
            settings.optics_method=method;settings.framing_source='material';m=calculate(settings)['metrics']
            settings.framing_source='distance';settings.working_distance_mm=m['working_distance_mm']
            inverse=calculate(settings)['metrics']
            self.assertAlmostEqual(inverse['fov_width_mm'],220)
            self.assertAlmostEqual(inverse['horizontal_margin_percent_actual'],10)
            self.assertEqual(inverse['material_pixel_count'],1862*3724)

    def test_line_width_margin_changes_distance_and_product_pixel_height(self):
        settings = workflow_settings()
        first = calculate(settings)['metrics']
        settings.horizontal_margin_percent = 20
        second = calculate(settings)['metrics']
        self.assertGreater(second['working_distance_mm'], first['working_distance_mm'])
        self.assertEqual((first['height'], second['height']), (3723, 3413))

    def test_area_uses_both_target_dimensions_without_distorting_pixels(self):
        settings=workflow_settings();settings.kind='area';settings.sensor_width=2448;settings.sensor_height=2048
        settings.pixel_pitch_um=3.45;settings.focal_length_mm=6;settings.frame_selector='FrameStart'
        plan=calculate(settings);m=plan['metrics']
        self.assertFalse(plan['blocking'])
        self.assertEqual(m['x_mm_per_px'],m['y_mm_per_px'])
        self.assertGreaterEqual(m['coverage_width_mm'],m['target_fov_width_mm'])
        self.assertGreaterEqual(m['coverage_height_mm'],m['target_fov_height_mm'])
        self.assertLessEqual(m['height'],2048)

    def test_cs050_frame_roi_respects_physical_coverage_and_its_io(self):
        settings=workflow_settings()
        settings.kind='area';settings.sensor_width=2448;settings.sensor_height=2048
        settings.camera_model_id='MV-CS050-60GC V5'
        settings.pixel_pitch_um=3.45;settings.focal_length_mm=6
        settings.framing_source='distance';settings.working_distance_mm=200
        settings.target_length_mm=100;settings.frame_selector='FrameStart';settings.frame_line='Line0'
        settings.output0_enabled=False;settings.output4_enabled=False
        full=calculate(settings)
        self.assertEqual((full['metrics']['width'],full['metrics']['height']),(2448,2048))
        self.assertFalse(full['blocking'])
        keys={node['key'] for node in full['nodes']}
        self.assertFalse(keys&{'LineFormat','LineDebouncerTimeNs','EncoderSourceA','Multiplier','AcquisitionBurstFrameCount'})
        settings.width_override=2000;settings.height_override=1200;settings.offset_y=50
        crop=calculate(settings)
        self.assertFalse(crop['blocking'])
        self.assertEqual((crop['metrics']['width'],crop['metrics']['height'],crop['metrics']['offset_y']),(2000,1200,50))
        settings.height_override=500;settings.frame_line='Line3'
        errors=calculate(settings)['blocking']
        self.assertTrue(any('ROI 不足' in error for error in errors))
        self.assertTrue(any('FrameStart' in error for error in errors))

    def test_area_distance_fixes_both_full_frame_dimensions(self):
        settings=workflow_settings()
        settings.kind='area';settings.sensor_width=2448;settings.sensor_height=2048
        settings.pixel_pitch_um=3.45;settings.focal_length_mm=6
        settings.framing_source='distance';settings.working_distance_mm=200
        settings.target_width_mm=190;settings.target_length_mm=100
        original=calculate(settings)['metrics']
        self.assertAlmostEqual(original['target_fov_width_mm'],281.52)
        self.assertAlmostEqual(original['target_fov_height_mm'],235.52)
        settings.target_width_mm=220;settings.target_length_mm=160
        settings.horizontal_margin_percent=settings.vertical_margin_percent=100
        settings.width_override=2000;settings.height_override=1500
        cropped=calculate(settings)['metrics']
        for key in ('target_fov_width_mm','target_fov_height_mm','working_distance_mm'):
            self.assertAlmostEqual(original[key],cropped[key])
        self.assertAlmostEqual(cropped['coverage_height_mm'],172.5)
        self.assertAlmostEqual(cropped['vertical_margin_percent_actual'],47.2)
        settings.target_length_mm=175
        self.assertTrue(any('ROI 不足' in error for error in calculate(settings)['blocking']))


if __name__=='__main__':unittest.main()
