import unittest
from dataclasses import replace

from camera_model import CameraSettings, calculate, workflow_settings
from camera_frequency import solve_cycle_output


class AspectHeightTests(unittest.TestCase):
    def test_height_is_floored_and_aligned_to_device(self):
        settings = replace(workflow_settings(), target_width_mm=180, target_length_mm=210)
        regular = calculate(settings)['metrics']
        self.assertAlmostEqual(regular['product_aspect_ratio'], 210 / 180)
        self.assertEqual(regular['theoretical_image_height'], 2172)
        self.assertEqual(regular['height'], 2172)
        aligned = calculate(settings, {'Height': {'min': 2, 'inc': 8, 'max': 6000}})['metrics']
        self.assertEqual(aligned['height'], 2170)
        self.assertEqual(aligned['height_reserve_lines'], 2)

    def test_product_width_uses_optics_or_measured_original_pixels(self):
        settings = replace(workflow_settings(), target_width_mm=180, target_length_mm=210)
        self.assertEqual(calculate(replace(settings, width_override=1888))['metrics']['height'], 2002)
        self.assertEqual(calculate(replace(settings, sensor_width=4096))['metrics']['height'], 4344)
        measured = calculate(replace(settings, measured_product_width_px=1800.9))['metrics']
        self.assertEqual((measured['product_image_width_source'], measured['height']), ('measured', 2101))

    def test_integer_frequency_priority_matches_reference(self):
        for target, tier, output in ((3000, 0, 3000), (2100, 1, 2500), (11000, 2, 10000)):
            result = solve_cycle_output(2000, target)
            self.assertEqual((result['tier'], result['output_count']), (tier, output))
        limited = solve_cycle_output(1001, 1499, {'PostDivider': {'min': 2, 'max': 2}, 'Multiplier': {'min': 3, 'max': 3}})
        self.assertEqual((limited['pre_divider'], limited['output_count']), (1, 1500))
        short = calculate(replace(workflow_settings(), encoder_counts_per_cycle=10))
        self.assertTrue(any('低于取图高度' in reason for reason in short['blocking']))

    def test_no_supported_positive_height_omits_height_node(self):
        plan = calculate(CameraSettings(sensor_width=2048, target_width_mm=200, target_length_mm=1),
                         {'Height': {'min': 8, 'max': 6000, 'inc': 4}})
        self.assertTrue(plan['blocking'])
        self.assertIsNone(plan['metrics']['height'])
        self.assertNotIn('Height', {node['key'] for node in plan['nodes']})

    def test_distance_reverse_framing_and_thin_lens(self):
        settings = workflow_settings()
        distance = calculate(settings)['metrics']['working_distance_mm']
        reverse = calculate(replace(settings, framing_source='distance', working_distance_mm=distance))
        self.assertAlmostEqual(reverse['metrics']['fov_width_mm'], 220)
        self.assertEqual(reverse['metrics']['height'], 3723)
        professional = calculate(replace(settings, optics_method='thin_lens'))
        self.assertAlmostEqual(professional['metrics']['working_distance_mm'], distance + 12)
        self.assertTrue(calculate(replace(settings, framing_source='distance', working_distance_mm=50))['blocking'])
