import unittest
from dataclasses import replace

from camera_model import calculate, config_dict, reference_settings, settings_from_dict, workflow_settings


class LineTemplateTests(unittest.TestCase):
    def test_cl024_template_uses_mfs_io_factors_and_computed_height(self):
        settings = reference_settings()
        plan = calculate(settings)
        self.assertFalse(plan['blocking'])
        metrics = plan['metrics']
        self.assertEqual((metrics['theoretical_image_height'], metrics['height_reserve_lines']), (3000, 0))
        self.assertEqual((metrics['product_image_width_px'], metrics['line_triggers_per_cycle']), (2000, 3000))
        nodes = {(n['key'], tuple(n['selectors'].values())): n['value'] for n in plan['nodes']}
        expected = {
            ('Height', ()): 3000, ('PreDivider', ()): 2, ('Multiplier', ()): 3, ('PostDivider', ()): 1,
            ('TriggerSource', ('FrameBurstStart',)): 'Line3', ('TriggerActivation', ('FrameBurstStart',)): 'RisingEdge',
            ('TriggerSource', ('LineStart',)): 'FrequencyConverter', ('TriggerActivation', ('LineStart',)): 'FallingEdge',
            ('EncoderSourceA', ()): 'Line1', ('SignalAlignment', ()): 'FallingEdge',
            ('LineDebouncerTimeNs', ('Line1',)): 200, ('LineDebouncerTimeNs', ('Line3',)): 400,
            ('LineSource', ('Line0',)): 'SoftTriggerActive', ('LineSource', ('Line4',)): 'SoftTriggerActive',
            ('LineInverter', ('Line0',)): True, ('LineInverter', ('Line4',)): True,
        }
        for key, value in expected.items():
            self.assertEqual(nodes[key], value, key)

    def test_template_recalculates_with_different_product_sizes_and_sensor(self):
        settings = reference_settings()
        self.assertEqual(calculate(replace(settings, target_width_mm=100, target_length_mm=150))['metrics']['height'], 3000)
        for changed in (replace(settings, target_length_mm=400), replace(settings, sensor_width=4096)):
            metrics = calculate(changed)['metrics']
            self.assertIsNone(metrics['reference_image_height'])
            self.assertEqual(metrics['height'], metrics['theoretical_image_height'])

    def test_old_line_config_fields_remain_readable_and_do_not_reach_new_plan(self):
        old = config_dict(workflow_settings())
        old.pop('encoder_counts_per_cycle')
        old.update(cycle_travel_mm=250, auto_frequency=True, height_override=2200, frame_height_mode='full_cycle',
                   measured_product_width_px=1800, measured_product_rows=2000, vertical_margin_percent=30,
                   ppr=900, edge_factor=2, encoder_revs=1)
        plan = calculate(settings_from_dict(old))
        self.assertFalse(plan['blocking'])
        self.assertEqual(plan['metrics']['height'], 3600)
        self.assertEqual(plan['metrics']['input_counts_per_cycle'], 1800)
        self.assertEqual((plan['settings']['encoder_resolution'], plan['settings']['encoder_input_multiplier']), (900, 2))
        self.assertNotIn('cycle_travel_mm', plan['settings'])
        self.assertNotIn('height_override', plan['settings'])
